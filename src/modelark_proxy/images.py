"""Unified Image Generation catalog, capability v2 documents, and 5 provider adapters.

Zero-redundancy credentials:
- Google Nano Banana reuses GEMINI_API_KEY / Vertex AI
- BytePlus Seedream reuses ARK_API_KEY
- Meta Muse Image 2 reuses META_API_KEY
- Kling Image 3.0 & Omni reuse KLING_API_KEY
- OpenAI GPT Image 2.6 uses OPENAI_API_KEY (from per-user vault or ENV)
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import Settings
from .errors import ApiError, upstream_error
from .google_auth import TokenSource, VertexTokenSource
from .media import MediaStore
from .outputs import OutputStore
from .provider_jobs import ProviderJobStore
from .providers import (
    GATEWAY_ROUTES,
    ProviderUnavailable,
    parse_model_route,
    strip_model_namespace,
)
from .gateways.fal import FAL_IMAGE_MODELS
from .references import ReferenceResolver

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ImageModelSpec:
    id: str
    label: str
    provider: str
    ratios: tuple[str, ...]
    resolutions: tuple[str, ...]
    default_resolution: str
    formats: tuple[str, ...] = ("png", "jpeg", "webp")
    max_outputs: int = 4
    max_references: int = 10
    launch_stage: str | None = "ga"
    qualities: tuple[str, ...] = ()
    backgrounds: tuple[str, ...] = ()
    upstream_model: str | None = None
    upstream_endpoint: str | None = None


STANDARD_RATIOS = ("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9")
OPENAI_RATIOS = ("1:1", "3:2", "2:3", "16:9", "9:16", "auto")

IMAGE_CATALOG: tuple[ImageModelSpec, ...] = (
    # Google Nano Banana (reuses GEMINI_API_KEY / Vertex)
    ImageModelSpec(
        id="gemini-nano-banana-3",
        label="Nano Banana 3",
        provider="google",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K", "4K"),
        default_resolution="2K",
        formats=("png", "jpeg", "webp"),
        max_outputs=4,
        max_references=14,
    ),
    ImageModelSpec(
        id="gemini-nano-banana-2.1",
        label="Nano Banana 2.1",
        provider="google",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K", "4K"),
        default_resolution="2K",
        formats=("png", "jpeg", "webp"),
        max_outputs=4,
        max_references=14,
    ),
    ImageModelSpec(
        id="gemini-3-pro-image",
        label="Nano Banana Pro",
        provider="google",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K", "4K"),
        default_resolution="2K",
        formats=("png", "jpeg", "webp"),
        max_outputs=4,
        max_references=14,
    ),
    ImageModelSpec(
        id="gemini-3.1-flash-lite-image",
        label="Nano Banana 2 Lite",
        provider="google",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K"),
        default_resolution="1K",
        formats=("png", "jpeg", "webp"),
        max_outputs=4,
        max_references=10,
    ),
    # BytePlus ModelArk Seedream (reuses ARK_API_KEY)
    ImageModelSpec(
        id="dola-seedream-5-5-261028",
        label="Seedream 5.5",
        provider="modelark",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K", "4K"),
        default_resolution="2K",
        formats=("png", "jpeg"),
        max_outputs=4,
        max_references=10,
    ),
    ImageModelSpec(
        id="dola-seedream-5-0-pro-260628",
        label="Seedream 5.0 Pro",
        provider="modelark",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K", "4K"),
        default_resolution="2K",
        formats=("png", "jpeg"),
        max_outputs=4,
        max_references=10,
    ),
    ImageModelSpec(
        id="dola-seedream-5-0-flash-260915",
        label="Seedream 5.0 Flash",
        provider="modelark",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K"),
        default_resolution="2K",
        formats=("png", "jpeg"),
        max_outputs=4,
        max_references=10,
    ),
    ImageModelSpec(
        id="seedream-4-5-251128",
        label="Seedream 4.5",
        provider="modelark",
        ratios=STANDARD_RATIOS,
        resolutions=("1K", "2K", "4K"),
        default_resolution="2K",
        formats=("png", "jpeg"),
        max_outputs=4,
        max_references=10,
    ),
    # Meta Muse Image 2 (reuses META_API_KEY)
    ImageModelSpec(
        id="muse-image-2.0",
        label="Muse Image 2.0",
        provider="meta",
        ratios=("auto", *STANDARD_RATIOS),
        resolutions=("1K", "2K"),
        default_resolution="2K",
        formats=("png", "jpeg", "webp"),
        max_outputs=4,
        max_references=10,
    ),
    # Kling Image (reuses KLING_API_KEY)
    ImageModelSpec(
        id="kling-image-v3",
        label="Kling Image 3.0",
        provider="kling",
        ratios=("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9"),
        resolutions=("1K", "2K"),
        default_resolution="2K",
        formats=("png", "jpeg"),
        max_outputs=4,
        max_references=1,
        upstream_model="kling-v3",
        upstream_endpoint="/v1/images/generations",
    ),
    ImageModelSpec(
        id="kling-image-v3-omni",
        label="Kling Image 3.0 Omni",
        provider="kling",
        ratios=("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9"),
        resolutions=("1K", "2K", "4K"),
        default_resolution="2K",
        formats=("png", "jpeg"),
        max_outputs=4,
        max_references=10,
        upstream_model="kling-v3-omni",
        upstream_endpoint="/v1/images/omni-image",
    ),
    ImageModelSpec(
        id="kling-image-o1",
        label="Kling Image O1",
        provider="kling",
        ratios=("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9"),
        resolutions=("1K", "2K"),
        default_resolution="2K",
        formats=("png", "jpeg"),
        max_outputs=4,
        max_references=10,
        upstream_model="kling-image-o1",
        upstream_endpoint="/v1/images/omni-image",
    ),
    # OpenAI GPT Image 2.6 (latest generation, uses OPENAI_API_KEY)
    ImageModelSpec(
        id="gpt-image-2.6-sunburst",
        label="GPT Image 2.6 Sunburst",
        provider="openai",
        ratios=OPENAI_RATIOS,
        resolutions=("1K", "2K", "4K"),
        default_resolution="1K",
        formats=("png", "webp", "jpeg", "svg", "gif"),
        max_outputs=4,
        max_references=16,
        qualities=("medium", "high", "xhigh", "max", "low"),
        backgrounds=("auto", "opaque", "transparent"),
    ),
    ImageModelSpec(
        id="gpt-image-2.6-flare",
        label="GPT Image 2.6 Flare",
        provider="openai",
        ratios=OPENAI_RATIOS,
        resolutions=("1K", "2K"),
        default_resolution="1K",
        formats=("png", "webp", "jpeg", "svg", "gif"),
        max_outputs=4,
        max_references=16,
        qualities=("medium", "low", "high", "xhigh", "max"),
        backgrounds=("auto", "opaque", "transparent"),
    ),
)

IMAGE_CATALOG_BY_ID: dict[str, ImageModelSpec] = {spec.id: spec for spec in IMAGE_CATALOG}


def is_image_model(model_id: str) -> bool:
    return strip_model_namespace(model_id) in IMAGE_CATALOG_BY_ID


def image_capabilities(spec: ImageModelSpec) -> dict[str, Any]:
    params: dict[str, Any] = {
        "aspect_ratio": {"values": list(spec.ratios), "default": spec.ratios[0]},
        "resolution": {"values": list(spec.resolutions), "default": spec.default_resolution},
        "output_format": {"values": list(spec.formats), "default": spec.formats[0]},
    }
    if spec.qualities:
        params["quality"] = {"values": list(spec.qualities), "default": spec.qualities[0]}
    if spec.backgrounds:
        params["background"] = {"values": list(spec.backgrounds), "default": spec.backgrounds[0]}

    tasks: dict[str, Any] = {
        "text_to_image": {"prompt_required": True},
    }
    if spec.max_references > 0:
        tasks["image_to_image"] = {
            "prompt_required": True,
            "references": [
                {
                    "role": "reference",
                    "types": ["image"],
                    "min": 1,
                    "max": spec.max_references,
                }
            ],
        }
    return {
        "schema_version": 2,
        "provider": spec.provider,
        "modalities": ["image"],
        "launch_stage": spec.launch_stage,
        "outputs": {"max": spec.max_outputs, "types": ["image"]},
        "parameters": params,
        "tasks": tasks,
        "resolutions": list(spec.resolutions),
        "ratios": list(spec.ratios),
        "output_formats": list(spec.formats),
    }


def list_image_models(settings: Settings) -> list[dict[str, Any]]:
    enabled = {
        "google": settings.google_configured,
        "modelark": bool(settings.ark_api_key),
        "meta": settings.meta_configured,
        "kling": settings.kling_configured,
        "openai": settings.openai_configured,
    }
    models: list[dict[str, Any]] = []
    for spec in IMAGE_CATALOG:
        direct_ok = enabled.get(spec.provider, False)
        fal_ok = settings.fal_configured and spec.id in FAL_IMAGE_MODELS
        if not direct_ok and not fal_ok:
            continue
        caps = image_capabilities(spec)
        entry: dict[str, Any] = {
            "id": spec.id,
            "object": "model",
            "owned_by": spec.provider,
            "name": spec.label,
            "capabilities": caps,
        }
        if fal_ok:
            available_routes: list[str] = []
            routes_meta: dict[str, Any] = {}
            if direct_ok:
                available_routes.append("direct")
                routes_meta["direct"] = {"label": "Kling AI (Direkt)"}
            available_routes.append("fal")
            fal_caps = image_capabilities(spec)
            fal_caps["backend"] = "fal"
            if spec.id == "kling-image-o1":
                # fal-ai/kling-image/o1 requires at least one reference image.
                fal_caps["tasks"].pop("text_to_image", None)
            routes_meta["fal"] = {
                "label": "fal.ai (Gateway)",
                "capabilities": fal_caps,
            }
            default_route = "direct" if direct_ok else "fal"
            if default_route == "fal":
                entry["capabilities"] = fal_caps
            entry["routing"] = {
                "default_route": default_route,
                "available_routes": available_routes,
                "routes": routes_meta,
            }
        models.append(entry)
    return models


def _ratio_to_pixels(ratio: str, resolution: str, *, openai_mode: bool = False) -> str:
    if openai_mode:
        if ratio == "auto":
            return "auto"
        mapping = {
            "1:1": "1024x1024",
            "3:2": "1536x1024",
            "16:9": "1536x1024",
            "2:3": "1024x1536",
            "9:16": "1024x1536",
        }
        if resolution in {"2K", "4K"}:
            hi = {
                "1:1": "2048x2048",
                "3:2": "2048x1365",
                "16:9": "2048x1152",
                "2:3": "1365x2048",
                "9:16": "1152x2048",
            }
            return hi.get(ratio, mapping.get(ratio, "1024x1024"))
        return mapping.get(ratio, "1024x1024")

    # Standard 1K / 2K / 4K WxH tables (used for Seedream / Meta when explicit size needed)
    base = 1024 if resolution.upper() == "1K" else (4096 if resolution.upper() == "4K" else 2048)
    ratio_map = {
        "1:1": (1.0, 1.0),
        "16:9": (16.0, 9.0),
        "9:16": (9.0, 16.0),
        "4:3": (4.0, 3.0),
        "3:4": (3.0, 4.0),
        "3:2": (3.0, 2.0),
        "2:3": (2.0, 3.0),
        "4:5": (4.0, 5.0),
        "5:4": (5.0, 4.0),
        "21:9": (21.0, 9.0),
    }
    rw, rh = ratio_map.get(ratio, (1.0, 1.0))
    if rw >= rh:
        w = base
        h = max(256, int(round((base * rh / rw) / 64.0)) * 64)
    else:
        h = base
        w = max(256, int(round((base * rw / rh) / 64.0)) * 64)
    return f"{w}x{h}"


async def _single_chunk(data: bytes) -> AsyncIterator[bytes]:
    yield data


def _mime_for_format(fmt: str) -> str:
    return {
        "png": "image/png",
        "jpeg": "image/jpeg",
        "jpg": "image/jpeg",
        "webp": "image/webp",
        "svg": "image/svg+xml",
        "gif": "image/gif",
    }.get(fmt.lower(), "image/png")


def _extract_reference_urls(data: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for item in data.get("references") or []:
        if isinstance(item, str) and item.strip():
            urls.append(item.strip())
        elif isinstance(item, dict) and item.get("url"):
            urls.append(str(item["url"]).strip())
    for item in data.get("reference_urls") or []:
        if isinstance(item, str) and item.strip():
            urls.append(item.strip())
    img = data.get("image")
    if isinstance(img, str) and img.strip():
        urls.append(img.strip())
    elif isinstance(img, list):
        for item in img:
            if isinstance(item, str) and item.strip():
                urls.append(item.strip())
    return urls


def _should_fallback_image_error(exc: ApiError) -> bool:
    if exc.code in {
        "billing",
        "upstream_credentials_invalid",
        "upstream_forbidden",
        "model_unavailable",
    }:
        return True
    if exc.status in {401, 402, 403}:
        return True
    if exc.status < 500:
        lowered = str(exc).lower()
        if any(
            kw in lowered
            for kw in ("quota", "balance", "insufficient", "credit", "resource package")
        ):
            return True
    return False


class ImageService:
    """Executes image generations across Google, ModelArk, Meta, Kling, and OpenAI."""

    def __init__(
        self,
        *,
        provider_jobs: ProviderJobStore,
        outputs: OutputStore,
        media: MediaStore,
        references: ReferenceResolver,
        http: httpx.AsyncClient,
        vertex_token_source: TokenSource | None = None,
    ) -> None:
        self.provider_jobs = provider_jobs
        self.outputs = outputs
        self.media = media
        self.references = references
        self.http = http
        self.default_vertex_source = vertex_token_source

    async def _resolve_image_bytes(self, ref: str) -> tuple[bytes, str]:
        if ref.startswith("data:"):
            header, b64 = ref.split(",", 1)
            mime = header.split(";", 1)[0].removeprefix("data:") or "image/png"
            return base64.b64decode(b64), mime
        # Fast-path local MediaStore reference (no external HTTP round-trip needed)
        parsed = urlparse(ref)
        if "/media/reference/" in parsed.path:
            name = parsed.path.rsplit("/media/reference/", 1)[-1]
            local_path = self.media.resolve(name)
            if local_path is not None and local_path.is_file():
                mime = mimetypes.guess_type(local_path.name)[0] or "image/png"
                return local_path.read_bytes(), mime
        # Fallback: safe external HTTPS fetch via ReferenceResolver's HTTP rules
        resp = await self.http.get(ref, timeout=60.0)
        if resp.is_error:
            raise ApiError(f"Could not download reference image (HTTP {resp.status_code})", 400)
        mime = (resp.headers.get("content-type") or "image/png").split(";", 1)[0].strip()
        return resp.content, mime

    async def _download_result_url(self, url: str, default_mime: str = "image/png") -> tuple[bytes, str]:
        resp = await self.http.get(url, timeout=120.0)
        if resp.is_error:
            raise ApiError(f"Upstream image download failed (HTTP {resp.status_code})", 502)
        mime = (resp.headers.get("content-type") or default_mime).split(";", 1)[0].strip()
        return resp.content, mime

    def _vertex_source(self, settings: Settings) -> TokenSource | None:
        if settings.google_service_account_json:
            return VertexTokenSource(
                None, service_account_info=json.loads(settings.google_service_account_json)
            )
        if settings.vertex_project:
            return self.default_vertex_source or VertexTokenSource(
                Path(settings.google_application_credentials)
                if settings.google_application_credentials
                else None
            )
        return None

    async def _generate_google(
        self, spec: ImageModelSpec, settings: Settings, data: dict[str, Any]
    ) -> list[tuple[bytes, str]]:
        prompt = str(data.get("prompt") or "").strip()
        ratio = str(data.get("aspect_ratio") or "1:1")
        resolution = str(data.get("resolution") or spec.default_resolution).upper()
        refs = _extract_reference_urls(data)

        parts: list[dict[str, Any]] = []
        for ref in refs[: spec.max_references]:
            raw, mime = await self._resolve_image_bytes(ref)
            parts.append(
                {
                    "inlineData": {
                        "mimeType": mime,
                        "data": base64.b64encode(raw).decode("ascii"),
                    }
                }
            )
        parts.append({"text": prompt})

        image_config: dict[str, Any] = {}
        if ratio and ratio != "auto":
            image_config["aspectRatio"] = ratio
        if resolution in {"1K", "2K", "4K", "8K"}:
            image_config["imageSize"] = resolution

        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                **({"imageConfig": image_config} if image_config else {}),
            },
        }

        if settings.gemini_api_key:
            url = f"{settings.gemini_base_url.rstrip('/')}/models/{spec.id}:generateContent"
            headers = {"x-goog-api-key": settings.gemini_api_key}
        elif settings.vertex_project:
            v_src = self._vertex_source(settings)
            if v_src is None:
                raise ProviderUnavailable("Google Vertex credentials are not configured")
            token = await v_src()
            url = (
                f"https://aiplatform.googleapis.com/v1beta1/projects/"
                f"{settings.vertex_project}/locations/global/publishers/google/models/"
                f"{spec.id}:generateContent"
            )
            headers = {
                "Authorization": f"Bearer {token}",
                "x-goog-user-project": settings.vertex_project,
            }
        else:
            raise ProviderUnavailable("Google credentials are not configured")

        n = max(1, min(int(data.get("n") or 1), spec.max_outputs))
        images: list[tuple[bytes, str]] = []
        for _ in range(n):
            resp = await self.http.post(url, json=payload, headers=headers, timeout=180.0)
            try:
                body = resp.json()
            except ValueError:
                body = {"message": resp.text}
            if resp.is_error:
                raise upstream_error("Google", resp.status_code, body)
            for cand in body.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if isinstance(inline, dict) and inline.get("data"):
                        mime = str(inline.get("mimeType") or inline.get("mime_type") or "image/png")
                        images.append((base64.b64decode(inline["data"]), mime))
        if not images:
            raise ApiError("Google Nano Banana returned no image data", 502, "empty_image_response")
        return images

    async def _generate_meta(
        self, spec: ImageModelSpec, settings: Settings, data: dict[str, Any]
    ) -> list[tuple[bytes, str]]:
        if not settings.meta_api_key:
            raise ProviderUnavailable("Meta API key is not configured")
        prompt = str(data.get("prompt") or "").strip()
        ratio = str(data.get("aspect_ratio") or "auto")
        resolution = str(data.get("resolution") or spec.default_resolution).upper()
        size = str(data.get("size") or "").strip()
        if not size and ratio and ratio != "auto":
            size = _ratio_to_pixels(ratio, resolution)
        refs = _extract_reference_urls(data)
        base = settings.meta_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {settings.meta_api_key}"}

        payload: dict[str, Any] = {
            "model": spec.id,
            "prompt": prompt,
            "response_format": "b64_json",
        }
        if size:
            payload["size"] = size
        if data.get("n"):
            payload["n"] = max(1, min(int(data["n"]), spec.max_outputs))

        if refs:
            encoded_refs = []
            for ref in refs[: spec.max_references]:
                raw, mime = await self._resolve_image_bytes(ref)
                encoded_refs.append(
                    f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
                )
            payload["images"] = encoded_refs
            url = f"{base}/images/edits"
        else:
            url = f"{base}/images/generations"

        resp = await self.http.post(url, json=payload, headers=headers, timeout=180.0)
        try:
            body = resp.json()
        except ValueError:
            body = {"message": resp.text}
        if resp.is_error:
            raise upstream_error("Meta", resp.status_code, body)
        return await self._parse_openai_like_images(body, default_mime="image/png")

    async def _generate_modelark(
        self, spec: ImageModelSpec, settings: Settings, data: dict[str, Any]
    ) -> list[tuple[bytes, str]]:
        if not settings.ark_api_key:
            raise ProviderUnavailable("ModelArk ARK_API_KEY is not configured")
        prompt = str(data.get("prompt") or "").strip()
        ratio = str(data.get("aspect_ratio") or "1:1")
        resolution = str(data.get("resolution") or spec.default_resolution).upper()
        size = str(data.get("size") or "").strip() or (
            resolution if ratio == "1:1" and resolution in {"1K", "2K", "4K"} else _ratio_to_pixels(ratio, resolution)
        )
        refs = _extract_reference_urls(data)
        payload: dict[str, Any] = {
            "model": spec.id,
            "prompt": prompt,
            "size": size,
            "response_format": "b64_json",
            "watermark": bool(data.get("watermark", False)),
        }
        if refs:
            encoded = []
            for ref in refs[: spec.max_references]:
                raw, mime = await self._resolve_image_bytes(ref)
                encoded.append(f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}")
            payload["image"] = encoded[0] if len(encoded) == 1 else encoded

        url = f"{settings.ark_base_url.rstrip('/')}/images/generations"
        headers = {"Authorization": f"Bearer {settings.ark_api_key}"}
        n = max(1, min(int(data.get("n") or 1), spec.max_outputs))
        images: list[tuple[bytes, str]] = []
        for _ in range(n):
            resp = await self.http.post(url, json=payload, headers=headers, timeout=180.0)
            try:
                body = resp.json()
            except ValueError:
                body = {"message": resp.text}
            if resp.is_error:
                err_code = str(((body.get("error") or {}).get("code")) or "")
                if err_code == "ModelNotOpen":
                    raise ApiError(
                        f"Seedream-Modell '{spec.id}' ist in deiner BytePlus ModelArk Console noch nicht aktiviert. "
                        "Bitte aktiviere es einmalig unter ModelArk → Model Activation.",
                        400,
                        "model_not_activated",
                    )
                raise upstream_error("ModelArk", resp.status_code, body)
            images.extend(await self._parse_openai_like_images(body, default_mime="image/png"))
        return images

    async def _generate_openai(
        self, spec: ImageModelSpec, settings: Settings, data: dict[str, Any]
    ) -> list[tuple[bytes, str]]:
        if not settings.openai_api_key:
            raise ProviderUnavailable("OpenAI API key is not configured")
        prompt = str(data.get("prompt") or "").strip()
        ratio = str(data.get("aspect_ratio") or "1:1")
        resolution = str(data.get("resolution") or spec.default_resolution).upper()
        size = str(data.get("size") or "").strip() or _ratio_to_pixels(
            ratio, resolution, openai_mode=True
        )
        fmt = str(data.get("output_format") or "png").lower()
        quality = str(data.get("quality") or "").strip()
        background = str(data.get("background") or "").strip()
        n = max(1, min(int(data.get("n") or 1), spec.max_outputs))
        refs = _extract_reference_urls(data)
        base = settings.openai_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {settings.openai_api_key}"}

        if refs:
            files = []
            for idx, ref in enumerate(refs[: spec.max_references]):
                raw, mime = await self._resolve_image_bytes(ref)
                ext = mimetypes.guess_extension(mime) or ".png"
                files.append(("image[]", (f"ref-{idx}{ext}", raw, mime)))
            form_data: dict[str, str] = {
                "model": spec.id,
                "prompt": prompt,
                "n": str(n),
                "size": size,
                "output_format": fmt if fmt in {"png", "jpeg", "webp"} else "png",
            }
            if quality:
                form_data["quality"] = quality
            if background:
                form_data["background"] = background
            resp = await self.http.post(
                f"{base}/images/edits",
                data=form_data,
                files=files,
                headers=headers,
                timeout=180.0,
            )
        else:
            payload: dict[str, Any] = {
                "model": spec.id,
                "prompt": prompt,
                "n": n,
                "size": size,
                "output_format": fmt,
            }
            if quality:
                payload["quality"] = quality
            if background:
                payload["background"] = background
            resp = await self.http.post(
                f"{base}/images/generations",
                json=payload,
                headers=headers,
                timeout=180.0,
            )
        try:
            body = resp.json()
        except ValueError:
            body = {"message": resp.text}
        if resp.is_error:
            raise upstream_error("OpenAI", resp.status_code, body)
        return await self._parse_openai_like_images(body, default_mime=_mime_for_format(fmt))

    async def _generate_kling(
        self, spec: ImageModelSpec, settings: Settings, data: dict[str, Any]
    ) -> list[tuple[bytes, str]]:
        if not settings.kling_api_key:
            raise ProviderUnavailable("Kling API key is not configured")
        prompt = str(data.get("prompt") or "").strip()
        ratio = str(data.get("aspect_ratio") or "1:1")
        resolution = str(data.get("resolution") or spec.default_resolution).lower()
        n = max(1, min(int(data.get("n") or 1), spec.max_outputs))
        refs = _extract_reference_urls(data)
        base = settings.kling_base_url.rstrip("/")
        endpoint = spec.upstream_endpoint or "/v1/images/generations"
        headers = {"Authorization": f"Bearer {settings.kling_api_key}"}

        payload: dict[str, Any] = {
            "model_name": spec.upstream_model or "kling-v3",
            "prompt": prompt,
            "n": n,
        }
        if ratio and ratio != "auto":
            payload["aspect_ratio"] = ratio
        if resolution in {"1k", "2k", "4k"}:
            payload["resolution"] = resolution

        if refs:
            if "omni" in endpoint:
                payload["image_list"] = [
                    {"image": ref} for ref in refs[: spec.max_references]
                ]
            else:
                raw, _ = await self._resolve_image_bytes(refs[0])
                payload["image"] = base64.b64encode(raw).decode("ascii")

        submit = await self.http.post(
            f"{base}{endpoint}", json=payload, headers=headers, timeout=90.0
        )
        try:
            sbody = submit.json()
        except ValueError:
            sbody = {"message": submit.text}
        if submit.is_error or (isinstance(sbody, dict) and sbody.get("code", 0) != 0):
            raise upstream_error("Kling", submit.status_code if submit.is_error else 400, sbody)

        task_id = str(((sbody.get("data") or {}).get("task_id")) or "")
        if not task_id:
            raise ApiError("Kling image task did not return a task_id", 502)

        # Poll Kling image task until succeed/failed (usually 5-25s)
        for _ in range(60):
            await asyncio.sleep(2.0)
            poll = await self.http.get(
                f"{base}{endpoint}/{task_id}", headers=headers, timeout=30.0
            )
            try:
                pbody = poll.json()
            except ValueError:
                continue
            tdata = pbody.get("data") or {}
            tstatus = str(tdata.get("task_status") or "")
            if tstatus == "succeed":
                out_imgs = (tdata.get("task_result") or {}).get("images") or []
                results: list[tuple[bytes, str]] = []
                for item in out_imgs:
                    url = item.get("url") if isinstance(item, dict) else None
                    if url:
                        results.append(await self._download_result_url(str(url)))
                if not results:
                    raise ApiError("Kling image task succeeded without image URLs", 502)
                return results
            if tstatus == "failed":
                msg = str(tdata.get("task_status_msg") or "Kling image generation failed")
                raise ApiError(msg, 502, "kling_image_failed")
        raise ApiError("Kling image generation timed out", 504, "upstream_timeout")

    async def _generate_kling_fal(
        self, spec: ImageModelSpec, settings: Settings, data: dict[str, Any]
    ) -> list[tuple[bytes, str]]:
        if not settings.fal_configured:
            raise ProviderUnavailable("fal.ai API key is not configured")
        routes = FAL_IMAGE_MODELS.get(spec.id)
        if not routes:
            raise ProviderUnavailable(f"Gateway 'fal' does not support image model '{spec.id}'")
        refs = _extract_reference_urls(data)
        resolved_refs: list[str] = []
        for ref in refs[: spec.max_references]:
            if ref.startswith("data:") or (
                ref.startswith("https://") and not self.references.is_own_media(ref)
            ):
                resolved_refs.append(ref)
            else:
                raw, mime = await self._resolve_image_bytes(ref)
                resolved_refs.append(f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}")

        if resolved_refs and "image_to_image" in routes:
            endpoint_id = routes["image_to_image"]
        elif not resolved_refs and "text_to_image" in routes:
            endpoint_id = routes["text_to_image"]
        else:
            raise ApiError(
                f"{spec.label} on fal.ai requires at least one reference image",
                400,
                "invalid_request",
            )

        ratio = str(data.get("aspect_ratio") or spec.ratios[0])
        resolution = str(data.get("resolution") or spec.default_resolution).upper()
        output_format = str(data.get("output_format") or spec.formats[0]).lower()
        if output_format == "jpg":
            output_format = "jpeg"
        n = max(1, min(int(data.get("n") or 1), spec.max_outputs))

        payload: dict[str, Any] = {
            "prompt": str(data.get("prompt") or "").strip(),
            "aspect_ratio": ratio,
            "resolution": resolution,
            "output_format": output_format if output_format in {"png", "jpeg", "webp"} else "png",
            "num_images": n,
        }
        if resolved_refs:
            if endpoint_id == "fal-ai/kling-image/v3/image-to-image":
                payload["image_url"] = resolved_refs[0]
            else:
                payload["image_urls"] = resolved_refs

        headers = {
            "authorization": f"Key {settings.fal_api_key}",
            "content-type": "application/json",
        }
        queue_base = settings.fal_queue_base_url.rstrip("/")
        submit = await self.http.post(
            f"{queue_base}/{endpoint_id}", headers=headers, json=payload, timeout=60.0
        )
        try:
            sbody = submit.json()
        except ValueError:
            sbody = {"message": submit.text}
        if submit.is_error or not isinstance(sbody, dict):
            raise upstream_error("fal.ai", submit.status_code, sbody)

        request_id = str(sbody.get("request_id") or "")
        if not request_id:
            # Support synchronous response in case fal returns images directly.
            direct_imgs = sbody.get("images")
            if isinstance(direct_imgs, list) and direct_imgs:
                return await self._download_fal_images(direct_imgs, output_format)
            raise ApiError("fal.ai image task did not return a request_id", 502)

        status_url = str(
            sbody.get("status_url")
            or f"{queue_base}/{endpoint_id}/requests/{request_id}/status"
        )
        response_url = str(
            sbody.get("response_url")
            or f"{queue_base}/{endpoint_id}/requests/{request_id}"
        )

        for _ in range(90):
            poll = await self.http.get(status_url, headers=headers, timeout=30.0)
            try:
                pbody = poll.json()
            except ValueError:
                pbody = {}
            status_val = str(pbody.get("status") or "").upper()
            if status_val == "COMPLETED":
                res = await self.http.get(response_url, headers=headers, timeout=60.0)
                try:
                    rbody = res.json()
                except ValueError:
                    rbody = {"message": res.text}
                if res.is_error or not isinstance(rbody, dict):
                    raise upstream_error("fal.ai", res.status_code, rbody)
                return await self._download_fal_images(
                    rbody.get("images") or [], output_format
                )
            if status_val not in {"IN_QUEUE", "IN_PROGRESS", ""}:
                msg = str(pbody.get("error") or pbody.get("message") or f"fal.ai image status: {status_val}")
                raise ApiError(msg, 502, "fal_image_failed")
            await asyncio.sleep(1.0)
        raise ApiError("fal.ai image generation timed out", 504, "upstream_timeout")

    async def _download_fal_images(
        self, raw_images: list[Any], output_format: str
    ) -> list[tuple[bytes, str]]:
        default_mime = _mime_for_format(output_format)
        results: list[tuple[bytes, str]] = []
        for item in raw_images:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            if not url:
                continue
            mime = str(item.get("content_type") or default_mime)
            if str(url).startswith("data:"):
                raw_bytes, resolved_mime = await self._resolve_image_bytes(str(url))
                results.append((raw_bytes, resolved_mime))
            else:
                results.append(await self._download_result_url(str(url), mime))
        if not results:
            raise ApiError("fal.ai image task succeeded without image URLs", 502)
        return results

    async def _parse_openai_like_images(
        self, body: dict[str, Any], *, default_mime: str
    ) -> list[tuple[bytes, str]]:
        images: list[tuple[bytes, str]] = []
        for item in body.get("data") or []:
            if not isinstance(item, dict):
                continue
            if item.get("b64_json"):
                images.append((base64.b64decode(str(item["b64_json"])), default_mime))
            elif item.get("url"):
                images.append(await self._download_result_url(str(item["url"]), default_mime))
        if not images:
            raise ApiError("Provider returned no image data", 502, "empty_image_response")
        return images

    async def create_image_job(
        self, settings: Settings, data: dict[str, Any]
    ) -> tuple[dict[str, Any], list[tuple[bytes, str]]]:
        ns_route, model_id = parse_model_route(str(data.get("model") or ""))
        spec = IMAGE_CATALOG_BY_ID.get(model_id)
        if spec is None:
            raise ProviderUnavailable(f"Image model '{model_id}' is not supported")
        prompt = str(data.get("prompt") or "").strip()
        if not prompt:
            raise ApiError("prompt is required", 400, "invalid_request")

        raw_route = str(data.get("route") or "").strip().lower() or (ns_route or "")
        if raw_route == "auto":
            raw_route = ""
        if raw_route and raw_route not in {"direct", *GATEWAY_ROUTES}:
            raise ProviderUnavailable(f"Unknown route '{raw_route}' for image model '{model_id}'")

        # Resolve route for models supporting gateways (Direct default, Gateway fallback).
        use_fal = False
        if raw_route == "fal":
            if spec.id not in FAL_IMAGE_MODELS:
                raise ProviderUnavailable(f"Gateway 'fal' does not support image model '{spec.id}'")
            if not settings.fal_configured:
                raise ProviderUnavailable("fal.ai API key is not configured")
            use_fal = True
        elif raw_route == "direct":
            use_fal = False
        elif spec.provider == "kling" and not settings.kling_configured and settings.fal_configured:
            use_fal = True

        task = "image_to_image" if _extract_reference_urls(data) else "text_to_image"
        effective_provider = "fal" if use_fal else spec.provider
        job = self.provider_jobs.create(
            effective_provider,
            spec.id,
            task,
            {k: v for k, v in data.items() if k != "image"},
            slug=effective_provider,
            prefix="img",
        )
        job_id = str(job["id"])
        fallback_meta: dict[str, Any] | None = None
        try:
            if use_fal:
                images = await self._generate_kling_fal(spec, settings, data)
            elif spec.provider == "google":
                images = await self._generate_google(spec, settings, data)
            elif spec.provider == "meta":
                images = await self._generate_meta(spec, settings, data)
            elif spec.provider == "modelark":
                images = await self._generate_modelark(spec, settings, data)
            elif spec.provider == "kling":
                try:
                    images = await self._generate_kling(spec, settings, data)
                except ApiError as exc:
                    can_fallback = (
                        raw_route == ""
                        and settings.auto_gateway_fallback
                        and settings.fal_configured
                        and spec.id in FAL_IMAGE_MODELS
                        and _should_fallback_image_error(exc)
                    )
                    if not can_fallback:
                        raise
                    logger.warning(
                        "Direct Kling image rejected '%s' (%s); falling back to fal.ai",
                        spec.id,
                        exc.code,
                    )
                    images = await self._generate_kling_fal(spec, settings, data)
                    fallback_meta = {
                        "route": "fal",
                        "fallback_from": "kling",
                        "fallback_reason": exc.code,
                    }
            elif spec.provider == "openai":
                images = await self._generate_openai(spec, settings, data)
            else:
                raise ProviderUnavailable(f"Unsupported image provider '{spec.provider}'")

            saved_outputs: list[dict[str, Any]] = []
            for idx, (raw_bytes, mime) in enumerate(images):
                await self.outputs.save(job_id, idx, "image", _single_chunk(raw_bytes), mime)
                saved_outputs.append(
                    {"index": idx, "mime_type": mime, "variants": ["image"]}
                )
            update_kwargs: dict[str, Any] = {
                "status": "completed",
                "provider_status": "completed",
                "progress": 100,
                "outputs": saved_outputs,
            }
            if fallback_meta:
                update_kwargs["metadata"] = fallback_meta
            self.provider_jobs.update(job_id, **update_kwargs)
            updated = self.provider_jobs.get(job_id) or job
            return self.serialize_job(updated), images
        except Exception as exc:
            self.provider_jobs.update(
                job_id,
                status="failed",
                provider_status="failed",
                error={"message": str(exc)},
            )
            raise

    @staticmethod
    def serialize_job(job: dict[str, Any]) -> dict[str, Any]:
        meta = job.get("metadata") or {}
        route = str(meta.get("route") or ("fal" if job["provider"] == "fal" else "direct"))
        return {
            "id": job["id"],
            "object": "image.job",
            "model": job["model"],
            "provider": "fal" if route == "fal" else job["provider"],
            "route": route,
            "task": job["task"],
            "status": job["status"],
            "provider_status": job.get("provider_status"),
            "progress": job.get("progress") or (100 if job["status"] == "completed" else 0),
            "created_at": job["created_at"],
            "outputs": job.get("outputs") or [],
            "error": job.get("error"),
            "metadata": meta,
        }

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.provider_jobs.list(limit=max(limit, 100))
        return [
            self.serialize_job(row)
            for row in rows
            if str(row["id"]).startswith("img-")
        ][:limit]

    def get_job(self, job_id: str) -> dict[str, Any]:
        job = self.provider_jobs.get(job_id)
        if job is None or not str(job["id"]).startswith("img-"):
            raise ApiError(f"Image job '{job_id}' not found", 404, "not_found")
        return self.serialize_job(job)

    def delete_job(self, job_id: str) -> dict[str, Any]:
        job = self.provider_jobs.get(job_id)
        if job is None or not str(job["id"]).startswith("img-"):
            raise ApiError(f"Image job '{job_id}' not found", 404, "not_found")
        self.outputs.delete(job_id)
        self.provider_jobs.delete(job_id)
        return {"id": job_id, "object": "image.deleted", "deleted": True}

    def output_path(self, job_id: str, output: int = 0) -> tuple[Path, str]:
        job = self.provider_jobs.get(job_id)
        if job is None or not str(job["id"]).startswith("img-"):
            raise ApiError(f"Image job '{job_id}' not found", 404, "not_found")
        path = self.outputs.path(job_id, output, "image")
        if path is None or not path.is_file():
            raise ApiError(f"Image output {output} for '{job_id}' not found", 404, "not_found")
        outputs = job.get("outputs") or []
        mime = (
            outputs[output].get("mime_type")
            if output < len(outputs) and isinstance(outputs[output], dict)
            else None
        ) or mimetypes.guess_type(path.name)[0] or "image/png"
        return path, str(mime)
