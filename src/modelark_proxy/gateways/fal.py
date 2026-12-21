"""fal.ai gateway adapter for Kling video and image models.

Uses fal.ai's Queue API (`https://queue.fal.run/{endpoint_id}`) with
`Authorization: Key <FAL_API_KEY>`, lazy status polling through the shared
`ProviderJobStore`, and local result storage through `OutputStore`.
"""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import datetime
from typing import Any

import httpx
from fastapi import HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from ..capabilities import ModelCapabilities, Param, TaskSpec
from ..config import Settings
from ..downloads import host_allowed, stream_remote
from ..errors import ApiError, openai_error, upstream_error
from ..ids import decode_video_id
from ..outputs import OutputStore
from ..provider_jobs import TERMINAL_STATUSES, ProviderJobStore
from ..providers.base import ProviderUnavailable, strip_model_namespace
from ..providers.kling.models import (
    MODELS as KLING_MODELS,
    QUALITY_RESOLUTIONS,
    canonical_model as canonical_kling_model,
    kling_capabilities,
)
from ..references import ReferenceResolver
from ..retry import with_retry
from ..schemas import VideoList, VideoObject
from ..unified import UnifiedRequest, normalize_request
from ..validation import ContractError, validate

logger = logging.getLogger(__name__)

# Canonical Kling video models routed through fal.ai (verified against api.fal.ai/v1/models).
FAL_KLING_VIDEO_MODELS: tuple[str, ...] = (
    "kling-4.5-preview",
    "kling-3.0-turbo",
    "kling-3.0",
    "kling-3.0-omni",
    "kling-o1",
    "kling-2.6",
    "kling-2.5-turbo",
)

# Canonical Kling image models routed through fal.ai.
FAL_IMAGE_MODELS: dict[str, dict[str, str]] = {
    "kling-image-v3": {
        "text_to_image": "fal-ai/kling-image/v3/text-to-image",
        "image_to_image": "fal-ai/kling-image/v3/image-to-image",
    },
    "kling-image-v3-omni": {
        "text_to_image": "fal-ai/kling-image/o3/text-to-image",
        "image_to_image": "fal-ai/kling-image/o3/image-to-image",
    },
    "kling-image-o1": {
        "image_to_image": "fal-ai/kling-image/o1",
    },
}

_FAL_STATUS_MAP = {
    "IN_QUEUE": "queued",
    "IN_PROGRESS": "in_progress",
}


def _parse_expires_at(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    text = str(raw).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def fal_kling_capabilities(model_id: str) -> ModelCapabilities:
    """Adapt canonical Kling capabilities to what fal.ai exposes for `model_id`."""
    base = kling_capabilities(model_id)
    parameters = dict(base.parameters)
    # fal.ai Kling endpoints do not expose Kling's watermark toggle.
    parameters.pop("watermark", None)
    features = {k: v for k, v in base.features.items() if k != "watermark"}

    # Strip Kling-native asset references (`element`, `voice`) that require direct Kling IDs.
    tasks: dict[str, TaskSpec] = {}
    for task_name, spec in base.tasks.items():
        if model_id == "kling-o1" and task_name == "text_to_video":
            # On fal.ai, kling-video/o1 exposes image-to-video, reference-to-video, and video edit.
            continue
        cleaned_refs = tuple(
            replace(
                slot,
                types=tuple(t for t in slot.types if t not in {"element", "voice"}),
            )
            for slot in spec.references
            if any(t not in {"element", "voice"} for t in slot.types)
        )
        tasks[task_name] = replace(spec, references=cleaned_refs)

    # fal.ai kling-video/o3 currently exposes standard (720p) and pro (1080p) tiers, not 4k.
    if model_id == "kling-3.0-omni" and "resolution" in parameters:
        parameters["resolution"] = Param(values=("720p", "1080p"), default="720p")

    # fal.ai kling/v4.5-preview does not expose `prompt_mode`.
    provider_options = tuple(
        opt for opt in base.provider_options if opt != "prompt_mode"
    )

    return replace(
        base,
        backend="fal",
        parameters=parameters,
        tasks=tasks,
        features=features,
        provider_options=provider_options,
    )


class FalClient:
    """Thin async client for fal.ai's Queue API."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http = http

    @property
    def queue_base(self) -> str:
        return self.settings.fal_queue_base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "authorization": f"Key {self.settings.fal_api_key}",
            "content-type": "application/json",
        }

    async def _request(
        self, method: str, url: str, *, json_body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"headers": self._headers()}
        if json_body is not None:
            kwargs["json"] = json_body
        if method == "POST":
            kwargs["timeout"] = self.settings.create_timeout_seconds
        response = await with_retry(
            lambda: self.http.request(method, url, **kwargs),
            attempts=self.settings.upstream_retry_attempts,
            backoff_seconds=self.settings.upstream_retry_backoff_seconds,
            max_backoff_seconds=self.settings.upstream_retry_max_backoff_seconds,
            description=f"fal.ai {method} {url.split('?')[0]}",
        )
        try:
            body = response.json()
        except ValueError:
            body = {"message": response.text}
        if response.is_error:
            raise upstream_error("fal.ai", response.status_code, body)
        return body if isinstance(body, dict) else {"data": body}

    async def submit(self, endpoint_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        slug = endpoint_id.lstrip("/")
        return await self._request(
            "POST", f"{self.queue_base}/{slug}", json_body=payload
        )

    async def status(self, status_url: str) -> dict[str, Any]:
        return await self._request("GET", status_url)

    async def result(self, response_url: str) -> dict[str, Any]:
        return await self._request("GET", response_url)

    async def cancel(self, cancel_url: str) -> dict[str, Any]:
        return await self._request("PUT", cancel_url)


class FalVideoGateway:
    """Routes supported canonical video models (currently Kling) through fal.ai."""

    name = "fal"

    def __init__(
        self,
        settings: Settings,
        client: FalClient,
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
        return video_id.startswith("vid-fal-")

    def supports_video_model(self, model: str) -> bool:
        bare = strip_model_namespace(model)
        canonical = canonical_kling_model(bare)
        return canonical in FAL_KLING_VIDEO_MODELS

    async def list_models(self) -> list[dict[str, Any]]:
        return [
            {
                "id": model_id,
                "object": "model",
                "owned_by": "kling",
                "name": KLING_MODELS[model_id].label,
                "capabilities": fal_kling_capabilities(model_id).to_dict(),
            }
            for model_id in FAL_KLING_VIDEO_MODELS
            if model_id in KLING_MODELS
        ]

    # --- media helpers ------------------------------------------------------

    async def _image_input(self, reference: dict[str, Any]) -> str:
        """Return an https URL or data URI accepted by fal.ai image parameters."""
        url = reference.get("url")
        if isinstance(url, str) and (
            url.startswith("https://") or url.startswith("data:")
        ):
            if not self.references.is_own_media(url):
                return url
            # When PUBLIC_BASE_URL is configured, fal.ai can fetch our public URL;
            # otherwise inline as data: URI for images.
            if self.settings.public_base_url:
                return url
        if self.settings.public_base_url:
            return await self.references.public_url(reference)
        media = await self.references.fetch(reference)
        return f"data:{media.mime_type};base64,{media.base64}"

    async def _video_input(self, reference: dict[str, Any]) -> str:
        return await self.references.public_url(reference)

    # --- create -------------------------------------------------------------

    async def create_video(
        self, data: dict[str, Any], upload: UploadFile | None
    ) -> VideoObject:
        if upload is not None:
            raise ContractError(
                "Kling models via fal.ai do not accept input_reference uploads; use references",
                code="unsupported_parameter",
                param="input_reference",
            )
        raw_model = strip_model_namespace(str(data.get("model", "")))
        model_id = canonical_kling_model(raw_model)
        if model_id is None or model_id not in FAL_KLING_VIDEO_MODELS:
            raise ProviderUnavailable(
                f"Gateway 'fal' does not support model '{raw_model}'"
            )

        if data.get("draft_task_id") is not None:
            return await self._create_draft_final(model_id, data)

        cleaned_data = {k: v for k, v in data.items() if k != "route"}
        request = normalize_request(
            cleaned_data, default_policy=self.settings.default_parameter_policy
        )
        request.model = model_id

        quality = request.params.get("quality")
        if quality in QUALITY_RESOLUTIONS:
            request.params.pop("quality")
            request.params.setdefault("resolution", QUALITY_RESOLUTIONS[quality])

        caps = fal_kling_capabilities(model_id)
        options = request.provider_options.get("kling") or {}
        unknown = sorted(set(options) - set(caps.provider_options))
        if unknown:
            raise ContractError(
                f"Unsupported provider_options.kling fields on fal.ai: {', '.join(unknown)}",
                code="unsupported_parameter",
                param="provider_options",
            )

        request, adjustments = validate(caps, request)
        endpoint_id, payload = await self._translate_request(model_id, request, options)
        submitted = await self.client.submit(endpoint_id, payload)
        request_id = str(submitted.get("request_id") or "")
        if not request_id:
            raise ApiError("fal.ai did not return a request_id", 502, "upstream_error")
        status_url = str(
            submitted.get("status_url")
            or f"{self.client.queue_base}/{endpoint_id}/requests/{request_id}/status"
        )
        response_url = str(
            submitted.get("response_url")
            or f"{self.client.queue_base}/{endpoint_id}/requests/{request_id}"
        )
        cancel_url = str(
            submitted.get("cancel_url")
            or f"{self.client.queue_base}/{endpoint_id}/requests/{request_id}/cancel"
        )
        upstream = {
            "gateway": "fal",
            "endpoint_id": endpoint_id,
            "request_id": request_id,
            "status_url": status_url,
            "response_url": response_url,
            "cancel_url": cancel_url,
        }
        job = self.jobs.create(
            "fal",
            model_id,
            request.task,
            {"prompt": request.prompt, "params": request.params, "route": "fal"},
            slug="fal",
            upstream=upstream,
        )
        if adjustments:
            self.jobs.update(job["id"], adjustments=adjustments)
        return self.jobs.to_video(self.jobs.get(job["id"]) or job)

    async def _create_draft_final(
        self, model_id: str, data: dict[str, Any]
    ) -> VideoObject:
        if model_id != "kling-4.5-preview":
            raise ContractError(
                f"{model_id} does not support draft_task_id",
                code="unsupported_parameter",
                param="draft_task_id",
            )
        inherited = [
            field
            for field in (
                "prompt",
                "references",
                "seconds",
                "duration",
                "aspect_ratio",
                "ratio",
                "size",
            )
            if data.get(field) not in (None, "", [])
        ]
        if inherited:
            raise ContractError(
                "A Kling draft final cut inherits prompt, references, duration and "
                f"aspect ratio from its draft; do not send {', '.join(inherited)}",
                code="invalid_request",
                param=inherited[0],
            )
        resolution = data.get("resolution")
        if resolution is not None and str(resolution) != "1080p":
            raise ContractError(
                f"{model_id} renders draft final cuts at 1080p only",
                code="unsupported_parameter",
                param="resolution",
            )
        raw_ref = str(data["draft_task_id"]).strip()
        if not raw_ref:
            raise ContractError(
                "draft_task_id must not be empty",
                code="invalid_request",
                param="draft_task_id",
            )
        job_id = decode_video_id(raw_ref)
        draft_job = self.jobs.get(job_id)
        if draft_job is not None:
            if draft_job.get("provider") != "fal":
                raise ContractError(
                    f"Draft job '{job_id}' was not created on fal.ai",
                    code="reference_unavailable",
                    param="draft_task_id",
                )
            if draft_job.get("status") != "completed":
                raise ContractError(
                    f"Draft job '{job_id}' is not completed yet",
                    code="reference_unavailable",
                    param="draft_task_id",
                )
            outputs = draft_job.get("outputs") or []
            draft_id = outputs[0].get("kling_video_id") if outputs else None
            if not draft_id:
                raise ContractError(
                    f"Draft job '{job_id}' has no fal.ai draft_id",
                    code="reference_unavailable",
                    param="draft_task_id",
                )
            draft_id = str(draft_id)
        elif job_id.startswith("vid-"):
            raise ContractError(
                f"Draft job '{job_id}' not found",
                code="reference_unavailable",
                param="draft_task_id",
            )
        else:
            draft_id = raw_ref

        endpoint_id = "kling/v4.5-preview/draft-to-video"
        submitted = await self.client.submit(endpoint_id, {"draft_id": draft_id})
        request_id = str(submitted.get("request_id") or "")
        if not request_id:
            raise ApiError("fal.ai did not return a request_id", 502, "upstream_error")
        upstream = {
            "gateway": "fal",
            "endpoint_id": endpoint_id,
            "request_id": request_id,
            "status_url": str(
                submitted.get("status_url")
                or f"{self.client.queue_base}/{endpoint_id}/requests/{request_id}/status"
            ),
            "response_url": str(
                submitted.get("response_url")
                or f"{self.client.queue_base}/{endpoint_id}/requests/{request_id}"
            ),
            "cancel_url": str(
                submitted.get("cancel_url")
                or f"{self.client.queue_base}/{endpoint_id}/requests/{request_id}/cancel"
            ),
        }
        job = self.jobs.create(
            "fal",
            model_id,
            "draft_to_video",
            {
                "prompt": "",
                "params": {"resolution": "1080p", "draft_task_id": raw_ref},
                "route": "fal",
            },
            slug="fal",
            upstream=upstream,
        )
        return self.jobs.to_video(self.jobs.get(job["id"]) or job)

    async def _translate_request(
        self,
        model_id: str,
        request: UnifiedRequest,
        options: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        if model_id == "kling-4.5-preview":
            return await self._build_kling_45(request)
        if model_id == "kling-3.0":
            return await self._build_kling_30(request, options)
        if model_id == "kling-3.0-turbo":
            return await self._build_kling_30_turbo(request)
        if model_id == "kling-3.0-omni":
            return await self._build_kling_o3(request, options)
        if model_id == "kling-o1":
            return await self._build_kling_o1(request, options)
        if model_id == "kling-2.6":
            return await self._build_kling_26(request, options)
        if model_id == "kling-2.5-turbo":
            return await self._build_kling_25_turbo(request)
        raise ProviderUnavailable(f"Gateway 'fal' does not support model '{model_id}'")

    async def _frames(self, request: UnifiedRequest) -> dict[str, str]:
        frames: dict[str, str] = {}
        for ref in request.references:
            if ref["type"] == "image":
                role = ref.get("role") or "first_frame"
                if role in {"first_frame", "last_frame", "subject"}:
                    frames[role] = await self._image_input(ref)
        return frames

    @staticmethod
    def _multi_prompt_payload(request: UnifiedRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        shot_mode = request.params.get("shot_mode")
        if shot_mode == "intelligence":
            payload["shot_type"] = "intelligent"
        elif shot_mode:
            payload["shot_type"] = str(shot_mode)
        if request.shots:
            payload["multi_prompt"] = [
                {
                    "prompt": str(shot.get("prompt") or ""),
                    **(
                        {"duration": str(int(shot["seconds"]))}
                        if shot.get("seconds") is not None
                        else {}
                    ),
                }
                for shot in request.shots
            ]
        return payload

    async def _build_kling_45(
        self, request: UnifiedRequest
    ) -> tuple[str, dict[str, Any]]:
        frames = await self._frames(request)
        seconds = request.params.get("seconds")
        resolution = str(request.params.get("resolution") or "1080p")
        payload: dict[str, Any] = {
            "prompt": request.prompt,
            "resolution": resolution,
        }
        if seconds is not None and seconds != "auto":
            payload["duration"] = int(seconds)
        if frames:
            if "first_frame" in frames:
                payload["start_image_url"] = frames["first_frame"]
            if "last_frame" in frames:
                payload["end_image_url"] = frames["last_frame"]
            return "kling/v4.5-preview/image-to-video", payload

        ratio = str(request.params.get("aspect_ratio") or "adaptive")
        payload["aspect_ratio"] = "auto" if ratio == "adaptive" else ratio
        return "kling/v4.5-preview/text-to-video", payload

    async def _build_kling_30(
        self, request: UnifiedRequest, options: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        resolution = str(request.params.get("resolution") or "720p")
        if request.task == "motion_control":
            tier = "pro" if resolution == "1080p" else "standard"
            frames = await self._frames(request)
            video_ref = next(
                (r for r in request.references if r["type"] == "video"), None
            )
            if video_ref is None:
                raise ContractError(
                    "motion_control requires a motion video reference",
                    code="invalid_request",
                    param="references",
                )
            payload: dict[str, Any] = {
                "video_url": await self._video_input(video_ref),
                "character_orientation": str(
                    options.get("character_orientation") or "video"
                ),
            }
            if "subject" in frames:
                payload["image_url"] = frames["subject"]
            elif "first_frame" in frames:
                payload["image_url"] = frames["first_frame"]
            if request.prompt:
                payload["prompt"] = request.prompt
            if "keep_original_sound" in options:
                payload["keep_original_sound"] = bool(options["keep_original_sound"])
            return f"fal-ai/kling-video/v3/{tier}/motion-control", payload

        tier = "4k" if resolution == "4k" else ("pro" if resolution == "1080p" else "standard")
        frames = await self._frames(request)
        payload = {
            "duration": str(int(request.params.get("seconds") or 5)),
            "generate_audio": bool(request.params.get("generate_audio", False)),
        }
        if request.prompt:
            payload["prompt"] = request.prompt
        if request.params.get("negative_prompt"):
            payload["negative_prompt"] = str(request.params["negative_prompt"])
        if request.task == "multi_shot":
            payload.update(self._multi_prompt_payload(request))
        if frames:
            payload["start_image_url"] = frames["first_frame"]
            if "last_frame" in frames:
                payload["end_image_url"] = frames["last_frame"]
            return f"fal-ai/kling-video/v3/{tier}/image-to-video", payload

        ratio = str(request.params.get("aspect_ratio") or "16:9")
        if ratio != "adaptive":
            payload["aspect_ratio"] = ratio
        return f"fal-ai/kling-video/v3/{tier}/text-to-video", payload

    async def _build_kling_30_turbo(
        self, request: UnifiedRequest
    ) -> tuple[str, dict[str, Any]]:
        resolution = str(request.params.get("resolution") or "720p")
        tier = "pro" if resolution == "1080p" else "standard"
        frames = await self._frames(request)
        payload: dict[str, Any] = {
            "duration": str(int(request.params.get("seconds") or 5)),
        }
        if request.prompt:
            payload["prompt"] = request.prompt
        if request.task == "multi_shot" and request.shots:
            payload["multi_prompt"] = self._multi_prompt_payload(request).get(
                "multi_prompt"
            )
        if frames:
            payload["image_url"] = frames["first_frame"]
            return f"fal-ai/kling-video/v3/turbo/{tier}/image-to-video", payload

        ratio = str(request.params.get("aspect_ratio") or "16:9")
        if ratio != "adaptive":
            payload["aspect_ratio"] = ratio
        return f"fal-ai/kling-video/v3/turbo/{tier}/text-to-video", payload

    async def _build_kling_o3(
        self, request: UnifiedRequest, options: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        resolution = str(request.params.get("resolution") or "720p")
        tier = "pro" if resolution == "1080p" else "standard"
        frames = await self._frames(request)
        ref_images = [
            await self._image_input(r)
            for r in request.references
            if r["type"] == "image" and r.get("role") not in {"first_frame", "last_frame"}
        ]
        video_ref = next((r for r in request.references if r["type"] == "video"), None)

        if request.task == "edit":
            if video_ref is None:
                raise ContractError(
                    "edit requires a base_video reference",
                    code="invalid_request",
                    param="references",
                )
            payload: dict[str, Any] = {
                "prompt": request.prompt,
                "video_url": await self._video_input(video_ref),
                "keep_audio": bool(options.get("keep_original_sound", True)),
            }
            if ref_images:
                payload["image_urls"] = ref_images
            return f"fal-ai/kling-video/o3/{tier}/video-to-video/edit", payload

        if request.task == "reference_to_video":
            if video_ref is not None:
                payload = {
                    "prompt": request.prompt,
                    "video_url": await self._video_input(video_ref),
                    "keep_audio": bool(options.get("keep_original_sound", True)),
                }
                if request.params.get("seconds") not in (None, "auto"):
                    payload["duration"] = str(int(request.params["seconds"]))
                ratio = str(request.params.get("aspect_ratio") or "adaptive")
                payload["aspect_ratio"] = "auto" if ratio == "adaptive" else ratio
                if ref_images:
                    payload["image_urls"] = ref_images
                return f"fal-ai/kling-video/o3/{tier}/video-to-video/reference", payload

            payload = {
                "duration": str(int(request.params.get("seconds") or 5)),
                "generate_audio": bool(request.params.get("generate_audio", False)),
            }
            if request.prompt:
                payload["prompt"] = request.prompt
            ratio = str(request.params.get("aspect_ratio") or "16:9")
            if ratio != "adaptive":
                payload["aspect_ratio"] = ratio
            if ref_images:
                payload["image_urls"] = ref_images
            if "first_frame" in frames:
                payload["start_image_url"] = frames["first_frame"]
            if "last_frame" in frames:
                payload["end_image_url"] = frames["last_frame"]
            return f"fal-ai/kling-video/o3/{tier}/reference-to-video", payload

        payload = {
            "duration": str(int(request.params.get("seconds") or 5)),
            "generate_audio": bool(request.params.get("generate_audio", False)),
        }
        if request.prompt:
            payload["prompt"] = request.prompt
        if request.task == "multi_shot":
            payload.update(self._multi_prompt_payload(request))
        if frames:
            payload["image_url"] = frames["first_frame"]
            if "last_frame" in frames:
                payload["end_image_url"] = frames["last_frame"]
            return f"fal-ai/kling-video/o3/{tier}/image-to-video", payload

        ratio = str(request.params.get("aspect_ratio") or "16:9")
        if ratio != "adaptive":
            payload["aspect_ratio"] = ratio
        return f"fal-ai/kling-video/o3/{tier}/text-to-video", payload

    async def _build_kling_o1(
        self, request: UnifiedRequest, options: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        resolution = str(request.params.get("resolution") or "1080p")
        frames = await self._frames(request)
        ref_images = [
            await self._image_input(r)
            for r in request.references
            if r["type"] == "image" and r.get("role") not in {"first_frame", "last_frame"}
        ]
        video_ref = next((r for r in request.references if r["type"] == "video"), None)

        if request.task == "edit":
            if video_ref is None:
                raise ContractError(
                    "edit requires a base_video reference",
                    code="invalid_request",
                    param="references",
                )
            payload: dict[str, Any] = {
                "prompt": request.prompt,
                "video_url": await self._video_input(video_ref),
                "keep_audio": bool(options.get("keep_original_sound", False)),
            }
            if ref_images:
                payload["image_urls"] = ref_images
            return "fal-ai/kling-video/o1/video-to-video/edit", payload

        if request.task == "reference_to_video":
            payload = {
                "prompt": request.prompt,
                "duration": str(int(request.params.get("seconds") or 5)),
            }
            ratio = str(request.params.get("aspect_ratio") or "16:9")
            if ratio != "adaptive":
                payload["aspect_ratio"] = ratio
            if ref_images:
                payload["image_urls"] = ref_images
            return "fal-ai/kling-video/o1/reference-to-video", payload

        payload = {
            "prompt": request.prompt,
            "start_image_url": frames["first_frame"],
            "duration": str(int(request.params.get("seconds") or 5)),
        }
        if "last_frame" in frames:
            payload["end_image_url"] = frames["last_frame"]
        slug = (
            "fal-ai/kling-video/o1/standard/image-to-video"
            if resolution == "720p"
            else "fal-ai/kling-video/o1/image-to-video"
        )
        return slug, payload

    async def _build_kling_26(
        self, request: UnifiedRequest, options: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        resolution = str(request.params.get("resolution") or "1080p")
        if request.task == "motion_control":
            tier = "pro" if resolution == "1080p" else "standard"
            frames = await self._frames(request)
            video_ref = next(
                (r for r in request.references if r["type"] == "video"), None
            )
            if video_ref is None:
                raise ContractError(
                    "motion_control requires a motion video reference",
                    code="invalid_request",
                    param="references",
                )
            payload: dict[str, Any] = {
                "video_url": await self._video_input(video_ref),
                "character_orientation": str(
                    options.get("character_orientation") or "video"
                ),
            }
            if "subject" in frames:
                payload["image_url"] = frames["subject"]
            elif "first_frame" in frames:
                payload["image_url"] = frames["first_frame"]
            if request.prompt:
                payload["prompt"] = request.prompt
            if "keep_original_sound" in options:
                payload["keep_original_sound"] = bool(options["keep_original_sound"])
            return f"fal-ai/kling-video/v2.6/{tier}/motion-control", payload

        frames = await self._frames(request)
        payload = {
            "prompt": request.prompt,
            "duration": str(int(request.params.get("seconds") or 5)),
            "generate_audio": bool(request.params.get("generate_audio", False)),
        }
        if request.params.get("negative_prompt"):
            payload["negative_prompt"] = str(request.params["negative_prompt"])
        if frames:
            payload["start_image_url"] = frames["first_frame"]
            if "last_frame" in frames:
                payload["end_image_url"] = frames["last_frame"]
            return "fal-ai/kling-video/v2.6/pro/image-to-video", payload

        ratio = str(request.params.get("aspect_ratio") or "16:9")
        if ratio != "adaptive":
            payload["aspect_ratio"] = ratio
        return "fal-ai/kling-video/v2.6/pro/text-to-video", payload

    async def _build_kling_25_turbo(
        self, request: UnifiedRequest
    ) -> tuple[str, dict[str, Any]]:
        frames = await self._frames(request)
        payload: dict[str, Any] = {
            "prompt": request.prompt,
            "duration": str(int(request.params.get("seconds") or 5)),
        }
        if request.params.get("negative_prompt"):
            payload["negative_prompt"] = str(request.params["negative_prompt"])
        if frames:
            payload["image_url"] = frames["first_frame"]
            if "last_frame" in frames:
                payload["tail_image_url"] = frames["last_frame"]
            return "fal-ai/kling-video/v2.5-turbo/pro/image-to-video", payload

        ratio = str(request.params.get("aspect_ratio") or "16:9")
        if ratio != "adaptive":
            payload["aspect_ratio"] = ratio
        return "fal-ai/kling-video/v2.5-turbo/pro/text-to-video", payload

    # --- polling, downloads & lifecycle -------------------------------------

    def _job(self, video_id: str) -> dict[str, Any]:
        job = self.jobs.get(video_id)
        if job is None or job["provider"] != "fal":
            raise ApiError(f"Video '{video_id}' not found", 404, "not_found")
        return job

    async def list_videos(self, request: Request) -> VideoList:
        return VideoList(
            data=[
                self.jobs.to_video(job)
                for job in self.jobs.list(provider="fal", limit=100)
                if not str(job["id"]).startswith("img-")
            ]
        )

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
        upstream = job["upstream"]
        state = await self.client.status(upstream["status_url"])
        raw_status = str(state.get("status") or "").upper()
        if raw_status in _FAL_STATUS_MAP:
            mapped = _FAL_STATUS_MAP[raw_status]
            self.jobs.update(video_id, status=mapped, provider_status=raw_status)
            return self._job(video_id)
        if raw_status == "COMPLETED":
            try:
                result = await self.client.result(upstream["response_url"])
            except ApiError as exc:
                self.jobs.update(
                    video_id,
                    status="failed",
                    provider_status="FAILED",
                    error=exc.to_error(),
                )
                return self._job(video_id)
            await self._complete(job, result)
            return self._job(video_id)

        err_msg = (
            str(state.get("error") or "")
            or str(state.get("message") or "")
            or f"fal.ai job ended with status {raw_status or 'UNKNOWN'}"
        )
        self.jobs.update(
            video_id,
            status="failed",
            provider_status=raw_status or "FAILED",
            error={"code": "upstream_error", "message": err_msg},
        )
        return self._job(video_id)

    async def _store(
        self, video_id: str, index: int, variant: str, url: str, mime_type: str
    ) -> bool:
        if not host_allowed(url, self.settings.fal_download_host_suffixes):
            raise ApiError(
                f"fal.ai returned a result on an unexpected host: {url}",
                502,
                "upstream_error",
            )
        try:
            response = await stream_remote(
                url,
                headers={},
                allowed_host_suffixes=self.settings.fal_download_host_suffixes,
                transport=self.download_transport,
                timeout=self.settings.download_timeout_seconds,
                media_type=mime_type,
            )
            await self.outputs.save(
                video_id, index, variant, response.body_iterator, mime_type
            )
        except (HTTPException, httpx.HTTPError) as exc:
            logger.info(
                "fal.ai result for %s is not downloadable yet: %s", video_id, exc
            )
            return False
        return True

    async def _complete(self, job: dict[str, Any], result: dict[str, Any]) -> None:
        video_id = job["id"]
        video_obj = result.get("video")
        video_url = (
            video_obj.get("url")
            if isinstance(video_obj, dict)
            else (video_obj if isinstance(video_obj, str) else None)
        )
        if not video_url:
            self.jobs.update(
                video_id,
                status="failed",
                provider_status="FAILED",
                error={
                    "code": "upstream_error",
                    "message": "fal.ai completed without returning a video URL",
                },
            )
            return
        mime_type = (
            str(video_obj.get("content_type") or "video/mp4")
            if isinstance(video_obj, dict)
            else "video/mp4"
        )
        try:
            if not await self._store(video_id, 0, "video", str(video_url), mime_type):
                self.jobs.update(
                    video_id, status="in_progress", provider_status="FINALIZING"
                )
                return
        except ApiError as exc:
            self.jobs.update(video_id, status="failed", error=exc.to_error())
            return

        draft_id = result.get("draft_id")
        draft_expires_at = _parse_expires_at(result.get("draft_expires_at"))
        output_entry: dict[str, Any] = {
            "index": 0,
            "variants": ["video"],
            "mime_type": mime_type,
            "stored": True,
        }
        if draft_id:
            output_entry["kling_video_id"] = str(draft_id)
        if draft_expires_at is not None:
            output_entry["draft_expires_at"] = draft_expires_at

        self.jobs.update(
            video_id,
            status="completed",
            provider_status="COMPLETED",
            progress=100,
            outputs=[output_entry],
            usage={"provider": "kling", "gateway": "fal"},
        )

    async def get_video(self, video_id: str) -> VideoObject:
        return self.jobs.to_video(await self.refresh(video_id))

    async def delete_video(self, video_id: str) -> VideoObject:
        job = self._job(video_id)
        upstream = job.get("upstream") or {}
        if job["status"] not in TERMINAL_STATUSES and upstream.get("cancel_url"):
            try:
                await self.client.cancel(str(upstream["cancel_url"]))
            except Exception:
                logger.debug("Ignoring fal.ai cancel error for %s", video_id)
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
                "Kling models via fal.ai do not return a last frame",
                404,
                "unsupported_parameter",
            )
        if job["status"] != "completed":
            return openai_error(
                f"Video is not ready (status: {job['status']})",
                409,
                "video_not_ready",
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
        mime = str(outputs[output].get("mime_type") or "video/mp4")
        return FileResponse(path, media_type=mime)
