"""Meta Model API (Muse Video 2) video provider."""

from __future__ import annotations

import logging
import mimetypes
import time
from typing import Any

import httpx
from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from ...config import Settings
from ...downloads import stream_remote
from ...errors import ApiError, openai_error
from ...ids import decode_video_id
from ...outputs import OutputStore
from ...provider_jobs import TERMINAL_STATUSES, ProviderJobStore
from ...references import ReferenceResolver
from ...schemas import VideoObject
from ...unified import UnifiedRequest, normalize_request
from ...validation import ContractError, validate
from ..base import ProviderUnavailable, strip_model_namespace
from .client import MetaClient
from .models import MODELS, canonical_model, meta_capabilities

logger = logging.getLogger(__name__)

RUNNING_STATUSES = {"queued", "in_progress"}
NATIVE_ALLOWED_PREFIXES = ("/videos", "/models", "/files")
URL_FIELD_BY_TYPE = {
    "image": "image_url",
    "video": "video_url",
    "audio": "audio_url",
}
FALLBACK_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/x-icon": ".ico",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/mp4": ".m4a",
}


class MetaProvider:
    name = "meta"

    def __init__(
        self,
        settings: Settings,
        client: MetaClient,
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
        return video_id.startswith("vid-meta-")

    async def list_models(self) -> list[dict[str, Any]]:
        return [
            {
                "id": model.id,
                "object": "model",
                "owned_by": "meta",
                "name": model.label,
                "capabilities": meta_capabilities(model.id).to_dict(),
            }
            for model in MODELS.values()
        ]

    # --- media resolution ---------------------------------------------------

    def _meta_video_id_for(self, reference: dict[str, Any]) -> str | None:
        """Reuse Meta's own `video_id` when continuing or editing a finished Meta job."""
        task_id = reference.get("task_id")
        if not task_id or reference.get("type") != "video":
            return None
        job_id = decode_video_id(str(task_id))
        job = self.jobs.get(job_id)
        if not job or job.get("provider") != "meta":
            return None
        if job.get("status") != "completed":
            raise ContractError(
                f"Meta video job '{job_id}' is not completed yet",
                code="reference_unavailable",
                param="references",
            )
        upstream = job.get("upstream") or {}
        upstream_id = upstream.get("video_id")
        return str(upstream_id) if upstream_id else None

    async def _media_item(self, reference: dict[str, Any]) -> dict[str, str]:
        """Resolve a reference into a Meta `{video_id | file_id | *_url}` input object."""
        kind = str(reference.get("type", ""))
        url_field = URL_FIELD_BY_TYPE.get(kind)
        if url_field is None:
            raise ContractError(
                f"Unsupported reference type '{kind}' for Meta Muse Video 2",
                code="unsupported_parameter",
                param="references",
            )

        meta_video_id = self._meta_video_id_for(reference)
        if meta_video_id:
            return {"video_id": meta_video_id}

        url = reference.get("url")
        if (
            isinstance(url, str)
            and url.startswith("https://")
            and not self.references.is_own_media(url)
        ):
            return {url_field: url}

        resolved = await self.references.fetch(reference)
        ext = (
            FALLBACK_EXTENSIONS.get(resolved.mime_type)
            or mimetypes.guess_extension(resolved.mime_type)
            or ".bin"
        )
        filename = f"reference{ext}"
        file_id = await self.client.upload_file(
            resolved.data, filename, resolved.mime_type
        )
        return {"file_id": file_id}

    @staticmethod
    def _validate_options(options: dict[str, Any]) -> dict[str, Any]:
        validated: dict[str, Any] = {}
        if "safety_identifier" in options and options["safety_identifier"] is not None:
            sid = options["safety_identifier"]
            if not isinstance(sid, str) or not sid.strip() or len(sid) > 64:
                raise ContractError(
                    "provider_options.meta.safety_identifier must be a non-empty string up to 64 characters",
                    code="invalid_request",
                    param="provider_options.meta.safety_identifier",
                )
            validated["safety_identifier"] = sid
        if "moderation" in options and options["moderation"] is not None:
            mod = options["moderation"]
            if mod not in {"low", "auto"}:
                raise ContractError(
                    "provider_options.meta.moderation must be 'low' or 'auto'",
                    code="invalid_request",
                    param="provider_options.meta.moderation",
                )
            validated["moderation"] = mod
        return validated

    async def _build_body(
        self, request: UnifiedRequest, options: dict[str, Any]
    ) -> dict[str, Any]:
        params = request.params
        body: dict[str, Any] = {
            "model": request.model,
            "prompt": request.prompt,
            "duration": int(params.get("seconds", 10)),
            "ratio": str(params.get("aspect_ratio", "16:9")),
            "resolution": str(params.get("resolution", "720p")),
        }

        reference_images: list[dict[str, str]] = []
        reference_videos: list[dict[str, str]] = []
        reference_audios: list[dict[str, str]] = []
        previous_video: dict[str, str] | None = None

        # Place base_video first so edit prompts can address it as @Video1.
        ordered = sorted(
            request.references,
            key=lambda item: 0 if item.get("role") == "base_video" else 1,
        )
        for reference in ordered:
            item = await self._media_item(reference)
            role = reference.get("role")
            kind = reference.get("type")
            if request.task == "extend" and role == "base_video":
                previous_video = item
            elif kind == "image":
                reference_images.append(item)
            elif kind == "video":
                reference_videos.append(item)
            elif kind == "audio":
                reference_audios.append(item)

        if reference_images:
            body["reference_images"] = reference_images
        if reference_videos:
            body["reference_videos"] = reference_videos
        if reference_audios:
            body["reference_audios"] = reference_audios
        if previous_video is not None:
            body["previous_video"] = previous_video

        body.update(options)
        return body

    # --- create -------------------------------------------------------------

    async def create_video(
        self, data: dict[str, Any], upload: UploadFile | None
    ) -> VideoObject:
        if upload is not None:
            raise ContractError(
                "Meta models do not accept input_reference uploads; use references",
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
        caps = meta_capabilities(model_id)
        options = request.provider_options.get("meta") or {}
        if options:
            if not isinstance(options, dict):
                raise ContractError(
                    "provider_options.meta must be a JSON object",
                    code="invalid_request",
                    param="provider_options",
                )
            unknown = sorted(set(options) - set(caps.provider_options))
            if unknown:
                raise ContractError(
                    f"Unsupported provider_options.meta fields: {', '.join(unknown)}",
                    code="unsupported_parameter",
                    param="provider_options",
                )
            validated_options = self._validate_options(options)
        else:
            validated_options = {}

        request, adjustments = validate(caps, request)
        body = await self._build_body(request, validated_options)
        created = await self.client.raw("POST", "/videos", json=body)
        meta_video_id = created.get("id")
        if not meta_video_id:
            raise ApiError(
                "Meta Model API did not return a video id", 502, "upstream_error"
            )
        return self._register(
            model_id,
            request,
            upstream={"video_id": str(meta_video_id)},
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
            "meta",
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

    @staticmethod
    def _normalize_native_path(path: str) -> str:
        normalized = "/" + path.lstrip("/")
        if normalized == "/v1":
            return "/"
        if normalized.startswith("/v1/"):
            normalized = normalized[3:]
        return normalized

    async def native(
        self,
        method: str,
        path: str,
        params: dict[str, Any],
        body: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Forward a documented Meta Model API route; register created video jobs."""
        normalized = self._normalize_native_path(path)
        if ".." in normalized or not normalized.startswith(NATIVE_ALLOWED_PREFIXES):
            raise ApiError(f"{path} is not an available Meta route", 404, "not_found")
        if method == "DELETE" and not normalized.startswith("/files/"):
            raise ApiError(
                "DELETE on Meta native routes is only supported for /files/{file_id}",
                405,
                "method_not_allowed",
            )
        raw = await self.client.raw(
            method,
            normalized,
            params=params or None,
            json=body if method == "POST" and body is not None else None,
        )
        if method != "POST" or normalized != "/videos":
            return raw, None
        meta_video_id = raw.get("id")
        if not meta_video_id:
            return raw, None
        body = body or {}
        model = str(body.get("model") or "muse-video-2.0")
        job = self.jobs.create(
            "meta",
            canonical_model(model) or model,
            "native",
            {"prompt": str(body.get("prompt") or "")},
            upstream={"video_id": str(meta_video_id)},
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
        meta_video_id = job["upstream"]["video_id"]
        response = await self.client.raw("GET", f"/videos/{meta_video_id}")
        status = str(response.get("status") or "failed")
        if status in RUNNING_STATUSES:
            self.jobs.update(
                video_id,
                status=status,
                provider_status=status,
            )
            return self._job(video_id)
        if status == "completed":
            await self._complete(job, response)
            return self._job(video_id)

        err = response.get("error") if isinstance(response.get("error"), dict) else {}
        error_payload: dict[str, Any] = {
            "code": str(err.get("code") or "upstream_error"),
            "message": str(
                err.get("message") or f"Meta video job ended with status {status}"
            ),
        }
        if "retryable" in err:
            error_payload["retryable"] = bool(err["retryable"])
        if err.get("block_reasons"):
            error_payload["block_reasons"] = err["block_reasons"]

        self.jobs.update(
            video_id,
            status="failed",
            provider_status=status,
            error=error_payload,
        )
        return self._job(video_id)

    def _content_url(self, meta_video_id: str) -> str:
        return f"{self.client.base}/videos/{meta_video_id}/content"

    async def _open_remote_stream(
        self, meta_video_id: str, media_type: str = "video/mp4"
    ) -> StreamingResponse:
        return await stream_remote(
            self._content_url(meta_video_id),
            headers=self.client.auth_headers(),
            allowed_host_suffixes=self.settings.meta_download_host_suffixes,
            transport=self.download_transport,
            timeout=self.settings.download_timeout_seconds,
            media_type=media_type,
        )

    async def _store(self, video_id: str, meta_video_id: str) -> bool:
        try:
            response = await self._open_remote_stream(meta_video_id, "video/mp4")
            await self.outputs.save(
                video_id, 0, "video", response.body_iterator, "video/mp4"
            )
        except (HTTPException, httpx.HTTPError) as exc:
            logger.info(
                "Meta result for %s is not downloadable yet: %s", video_id, exc
            )
            return False
        return True

    async def _complete(self, job: dict[str, Any], response: dict[str, Any]) -> None:
        video_id = job["id"]
        meta_video_id = job["upstream"]["video_id"]
        if not await self._store(video_id, meta_video_id):
            self.jobs.update(
                video_id, status="in_progress", provider_status="finalizing"
            )
            return

        seconds_raw = response.get("seconds")
        seconds_val: int | float | None = None
        if seconds_raw is not None:
            try:
                seconds_val = int(seconds_raw)
            except (TypeError, ValueError):
                try:
                    seconds_val = float(seconds_raw)
                except (TypeError, ValueError):
                    seconds_val = None

        output_entry: dict[str, Any] = {
            "index": 0,
            "variants": ["video"],
            "mime_type": "video/mp4",
            "stored": True,
        }
        if seconds_val is not None:
            output_entry["seconds"] = seconds_val

        usage_record: dict[str, Any] = {"provider": "meta"}
        if seconds_val is not None:
            usage_record["seconds"] = seconds_val
        if response.get("size"):
            usage_record["size"] = response["size"]

        self.jobs.update(
            video_id,
            status="completed",
            provider_status="completed",
            progress=100,
            outputs=[output_entry],
            usage=usage_record,
        )

    async def get_video(self, video_id: str) -> VideoObject:
        return self.jobs.to_video(await self.refresh(video_id))

    async def delete_video(self, video_id: str) -> VideoObject:
        job = self._job(video_id)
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
                "Meta Muse Video 2 models do not return a last frame",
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
        mime = outputs[output].get("mime_type") or media_type
        path = self.outputs.path(video_id, output, variant)
        if path is not None:
            return FileResponse(path, media_type=mime)

        # Fallback: Meta retains finished clips for 30 days on /videos/{id}/content.
        meta_video_id = (job.get("upstream") or {}).get("video_id")
        if meta_video_id:
            try:
                return await self._open_remote_stream(str(meta_video_id), mime)
            except (HTTPException, httpx.HTTPError):
                pass
        return openai_error("Stored result has expired", 410, "output_expired")
