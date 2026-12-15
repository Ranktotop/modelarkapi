"""Alibaba Cloud Model Studio (HappyWan) video provider."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from ...config import Settings
from ...downloads import host_allowed, stream_remote
from ...errors import ApiError, openai_error
from ...outputs import OutputStore
from ...provider_jobs import TERMINAL_STATUSES, ProviderJobStore
from ...references import ReferenceResolver
from ...schemas import VideoObject
from ...unified import UnifiedRequest, normalize_request
from ...validation import ContractError, validate
from ..base import ProviderUnavailable, strip_model_namespace
from .client import AlibabaClient
from .models import MODELS, alibaba_capabilities, canonical_model

logger = logging.getLogger(__name__)

VIDEO_SYNTHESIS_PATH = "/api/v1/services/aigc/video-generation/video-synthesis"
ASYNC_HEADERS = {"X-DashScope-Async": "enable"}
RUNNING_STATUSES = {"PENDING", "RUNNING"}

# Unified task -> HappyWan `parameters.reference_task_type`.
TASK_TYPES = {
    "text_to_video": "auto",
    "image_to_video": "auto",
    "first_last_frame": "auto",
    "reference_to_video": "reference",
    "edit": "edit",
    "extend": "extend",
}

NATIVE_ALLOWED_PREFIXES = (
    "/api/v1/services/aigc/video-generation/video-synthesis",
    "/api/v1/tasks",
    "/api/v1/models",
)


class AlibabaProvider:
    name = "alibaba"

    def __init__(
        self,
        settings: Settings,
        client: AlibabaClient,
        jobs: ProviderJobStore,
        outputs: OutputStore,
        references: ReferenceResolver,
        download_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.client = client
        self.jobs = jobs
        self.outputs = outputs
        self.references = references
        self.download_transport = download_transport
        self.last_polled: dict[str, float] = {}

    def owns_video(self, video_id: str) -> bool:
        return video_id.startswith("vid-alibaba-")

    async def list_models(self) -> list[dict[str, Any]]:
        return [
            {
                "id": model.id,
                "object": "model",
                "owned_by": "alibaba",
                "name": model.label,
                "capabilities": alibaba_capabilities(model.id).to_dict(),
            }
            for model in MODELS.values()
        ]

    # --- media resolution ---------------------------------------------------

    async def _media_url(self, reference: dict[str, Any]) -> str:
        """Resolve a reference to an HTTPS URL or (for images) an inline data URI."""
        url = reference.get("url")
        if isinstance(url, str):
            if url.startswith("https://"):
                return url
            if url.startswith("data:") and reference.get("type") == "image":
                return url
        if self.settings.public_base_url:
            return await self.references.public_url(reference)
        if reference.get("type") == "image":
            resolved = await self.references.fetch(reference)
            if len(resolved.data) > self.settings.max_inline_reference_bytes:
                raise ContractError(
                    "Image reference exceeds the inline size limit; set PUBLIC_BASE_URL "
                    "to pass it by URL",
                    code="reference_limit",
                    param="references",
                )
            return f"data:{resolved.mime_type};base64,{resolved.base64}"
        raise ContractError(
            "PUBLIC_BASE_URL is required to hand video or audio references to "
            "Alibaba Cloud by URL",
            code="public_base_url_required",
            param="references",
        )

    @staticmethod
    def _media_role(reference: dict[str, Any]) -> str:
        role = reference.get("role")
        if role == "first_frame":
            return "first_frame"
        if role == "last_frame":
            return "last_frame"
        kind = reference.get("type")
        if kind == "image":
            return "reference_image"
        if kind == "video":
            return "reference_video"
        if kind == "audio":
            return "reference_audio"
        raise ContractError(
            f"Unsupported reference type '{kind}' for HappyWan",
            code="unsupported_parameter",
            param="references",
        )

    async def _build_body(self, request: UnifiedRequest) -> dict[str, Any]:
        params = request.params
        input_obj: dict[str, Any] = {}
        if request.prompt:
            input_obj["prompt"] = request.prompt
        if request.references:
            # Put `base_video` first so edit/extend prompts can refer to it as Video 1.
            ordered = sorted(
                request.references,
                key=lambda item: 0 if item.get("role") == "base_video" else 1,
            )
            input_obj["media"] = [
                {
                    "type": self._media_role(reference),
                    "url": await self._media_url(reference),
                }
                for reference in ordered
            ]

        resolution = str(params.get("resolution", "720p")).upper()
        ratio = str(params.get("aspect_ratio", "adaptive"))
        seconds = params.get("seconds", "auto")
        duration = -1 if seconds == "auto" else int(seconds)
        audio = bool(params.get("generate_audio", self.settings.default_generate_audio))
        watermark = bool(params.get("watermark", False))
        output_format = str(params.get("output_format", "mp4"))

        parameters: dict[str, Any] = {
            "reference_task_type": TASK_TYPES[request.task],
            "resolution": resolution,
            "ratio": ratio,
            "duration": duration,
            "audio": audio,
            "watermark": watermark,
            "output_format": output_format,
        }
        return {
            "model": request.model,
            "input": input_obj,
            "parameters": parameters,
        }

    # --- create -------------------------------------------------------------

    async def create_video(
        self, data: dict[str, Any], upload: UploadFile | None
    ) -> VideoObject:
        if upload is not None:
            raise ContractError(
                "Alibaba models do not accept input_reference uploads; use references",
                code="unsupported_parameter",
                param="input_reference",
            )
        model_id = canonical_model(strip_model_namespace(str(data.get("model", ""))))
        request = normalize_request(
            data, default_policy=self.settings.default_parameter_policy
        )
        if model_id is None:
            raise ProviderUnavailable(
                f"Model '{request.model}' is not available on this proxy"
            )
        request.model = model_id
        caps = alibaba_capabilities(model_id)
        options = request.provider_options.get("alibaba") or {}
        if options:
            unknown = sorted(set(options) - set(caps.provider_options))
            if unknown:
                raise ContractError(
                    f"Unsupported provider_options.alibaba fields: {', '.join(unknown)}",
                    code="unsupported_parameter",
                    param="provider_options",
                )
        request, adjustments = validate(caps, request)
        body = await self._build_body(request)
        created = await self.client.raw(
            "POST",
            VIDEO_SYNTHESIS_PATH,
            extra_headers=ASYNC_HEADERS,
            json=body,
        )
        output = created.get("output") if isinstance(created.get("output"), dict) else {}
        task_id = output.get("task_id")
        if not task_id:
            raise ApiError(
                "Alibaba Cloud did not return a task_id", 502, "upstream_error"
            )
        return self._register(
            model_id,
            request,
            upstream={
                "task_id": str(task_id),
                "output_format": body["parameters"]["output_format"],
            },
            adjustments=adjustments,
        )

    def _register(
        self,
        model_id: str,
        request: UnifiedRequest,
        upstream: dict[str, Any],
        adjustments: list[dict[str, Any]],
    ) -> VideoObject:
        job = self.jobs.create(
            "alibaba",
            model_id,
            request.task,
            {
                "prompt": request.prompt,
                "seconds": request.params.get("seconds"),
                "params": request.params,
            },
            upstream=upstream,
        )
        if adjustments:
            self.jobs.update(job["id"], adjustments=adjustments)
        return self.jobs.to_video(self.jobs.get(job["id"]) or job)

    # --- native passthrough -------------------------------------------------

    async def native(
        self,
        method: str,
        path: str,
        params: dict[str, Any],
        body: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Forward a documented Alibaba Model Studio route; register created tasks."""
        path = "/" + path.lstrip("/")
        if ".." in path or not path.startswith(NATIVE_ALLOWED_PREFIXES):
            raise ApiError(
                f"{path} is not an available Alibaba route", 404, "not_found"
            )
        extra_headers = (
            ASYNC_HEADERS
            if method == "POST" and path == VIDEO_SYNTHESIS_PATH
            else None
        )
        raw = await self.client.raw(
            method,
            path,
            extra_headers=extra_headers,
            params=params or None,
            json=body if method == "POST" and body is not None else None,
        )
        if method != "POST" or path != VIDEO_SYNTHESIS_PATH:
            return raw, None
        output = raw.get("output") if isinstance(raw.get("output"), dict) else {}
        task_id = output.get("task_id")
        if not task_id:
            return raw, None
        body = body or {}
        model = str(body.get("model") or "happywan")
        input_obj = body.get("input") if isinstance(body.get("input"), dict) else {}
        parameters = (
            body.get("parameters") if isinstance(body.get("parameters"), dict) else {}
        )
        job = self.jobs.create(
            "alibaba",
            canonical_model(model) or model,
            "native",
            {"prompt": str(input_obj.get("prompt") or "")},
            upstream={
                "task_id": str(task_id),
                "output_format": str(parameters.get("output_format") or "mp4"),
            },
        )
        return raw, job

    # --- status & download --------------------------------------------------

    def _job(self, video_id: str) -> dict[str, Any]:
        job = self.jobs.get(video_id)
        if job is None:
            raise ApiError(f"Video '{video_id}' not found", 404, "not_found")
        return job

    async def refresh(self, video_id: str) -> dict[str, Any]:
        job = self._job(video_id)
        if job["status"] in TERMINAL_STATUSES or job["upstream"] is None:
            return job
        now = time.monotonic()
        if (
            now - self.last_polled.get(video_id, float("-inf"))
            < self.settings.provider_status_min_interval_seconds
        ):
            return job
        self.last_polled[video_id] = now
        return await self._poll(job)

    async def _poll(self, job: dict[str, Any]) -> dict[str, Any]:
        video_id = job["id"]
        task_id = job["upstream"]["task_id"]
        response = await self.client.raw("GET", f"/api/v1/tasks/{task_id}")
        output = (
            response.get("output") if isinstance(response.get("output"), dict) else {}
        )
        status = str(output.get("task_status") or "UNKNOWN")
        if status in RUNNING_STATUSES:
            self.jobs.update(
                video_id,
                status="queued" if status == "PENDING" else "in_progress",
                provider_status=status,
            )
            return self._job(video_id)
        if status == "SUCCEEDED" and output.get("video_url"):
            await self._complete(
                job,
                str(output["video_url"]),
                response.get("usage")
                if isinstance(response.get("usage"), dict)
                else {},
            )
            return self._job(video_id)
        if status == "UNKNOWN":
            error_code = "task_expired"
            message = (
                "Alibaba Cloud task no longer exists or has expired (24h retention)"
            )
        elif status == "CANCELED":
            error_code = "task_canceled"
            message = str(output.get("message") or "Alibaba Cloud task was canceled")
        else:
            error_code = str(output.get("code") or "upstream_error")
            message = str(
                output.get("message")
                or f"Alibaba Cloud task ended with status {status}"
            )
        self.jobs.update(
            video_id,
            status="failed",
            provider_status=status,
            error={"code": error_code, "message": message},
        )
        return self._job(video_id)

    async def _store(
        self, video_id: str, url: str, mime_type: str
    ) -> bool:
        """Copy the result video before Alibaba's 24-hour URL expires."""
        if not host_allowed(url, self.settings.alibaba_download_host_suffixes):
            raise ApiError(
                f"Alibaba Cloud returned a result on an unexpected host: {url}",
                502,
                "upstream_error",
            )
        try:
            response = await stream_remote(
                url,
                headers={},
                allowed_host_suffixes=self.settings.alibaba_download_host_suffixes,
                transport=self.download_transport,
                timeout=self.settings.download_timeout_seconds,
                media_type=mime_type,
            )
            await self.outputs.save(
                video_id, 0, "video", response.body_iterator, mime_type
            )
        except (HTTPException, httpx.HTTPError) as exc:
            logger.info(
                "Alibaba result for %s is not downloadable yet: %s", video_id, exc
            )
            return False
        return True

    async def _complete(
        self, job: dict[str, Any], video_url: str, usage: dict[str, Any]
    ) -> None:
        video_id = job["id"]
        fmt = str(
            usage.get("output_format")
            or (job.get("upstream") or {}).get("output_format")
            or "mp4"
        ).lower()
        mime_type = "video/quicktime" if fmt == "mov" else "video/mp4"
        try:
            if not await self._store(video_id, video_url, mime_type):
                self.jobs.update(
                    video_id, status="in_progress", provider_status="finalizing"
                )
                return
        except ApiError as exc:
            self.jobs.update(video_id, status="failed", error=exc.to_error())
            return

        duration = usage.get("output_video_duration") or usage.get("duration")
        output_entry: dict[str, Any] = {
            "index": 0,
            "variants": ["video"],
            "mime_type": mime_type,
            "stored": True,
        }
        if duration is not None:
            output_entry["seconds"] = duration

        usage_record: dict[str, Any] = {"provider": "alibaba"}
        for key in (
            "duration",
            "input_video_duration",
            "output_video_duration",
            "fps",
            "SR",
            "ratio",
            "output_format",
            "video_count",
        ):
            if key in usage:
                usage_record[key] = usage[key]

        self.jobs.update(
            video_id,
            status="completed",
            provider_status="SUCCEEDED",
            progress=100,
            outputs=[output_entry],
            usage=usage_record,
        )

    async def get_video(self, video_id: str) -> VideoObject:
        return self.jobs.to_video(await self.refresh(video_id))

    async def delete_video(self, video_id: str) -> VideoObject:
        job = self._job(video_id)
        upstream = job.get("upstream") or {}
        if job["status"] not in TERMINAL_STATUSES and upstream.get("task_id"):
            try:
                await self.client.raw(
                    "POST", f"/api/v1/tasks/{upstream['task_id']}/cancel"
                )
            except (ApiError, httpx.HTTPError) as exc:
                # Tasks already RUNNING cannot be canceled upstream; still clean up locally.
                logger.info(
                    "Best-effort Alibaba cancel for %s failed: %s", video_id, exc
                )
        self.outputs.delete(video_id)
        self.jobs.delete(video_id)
        return self.jobs.to_video(job)

    async def stream_output(
        self,
        video_id: str,
        field: str,
        media_type: str,
        output: int = 0,
        variant: str = "video",
    ) -> StreamingResponse | JSONResponse | FileResponse:
        job = await self.refresh(video_id)
        if field != "video_url":
            return openai_error(
                "Alibaba HappyWan models do not return a last frame",
                404,
                "unsupported_parameter",
            )
        if job["status"] != "completed":
            return openai_error(
                f"Video is not ready (status: {job['status']})", 409, "video_not_ready"
            )
        outputs = job["outputs"] or []
        if not 0 <= output < len(outputs) or variant not in outputs[output].get(
            "variants", ["video"]
        ):
            return openai_error(
                f"Output {output} has no {variant} variant", 404, "not_found"
            )
        path = self.outputs.path(video_id, output, variant)
        if path is None:
            return openai_error("Stored result has expired", 410, "output_expired")
        mime = outputs[output].get("mime_type") or media_type
        return FileResponse(path, media_type=mime)
