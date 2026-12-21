from __future__ import annotations

import asyncio
import hmac
import json
import logging
import mimetypes
import re
import time
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from fastapi.routing import APIRoute
from starlette.datastructures import UploadFile as StarletteUploadFile

from . import __version__
from .asset_jobs import AssetJobManager
from .assets import AssetAPIError, AssetClient
from .client import ModelArkClient, ModelArkError
from .config import Settings
from .credentials import (
    LABELS as CREDENTIAL_LABELS,
    CredentialMonitor,
    ProviderCredentialsError,
    alibaba_check,
    fal_check,
    google_check,
    kling_check,
    meta_check,
    modelark_check,
    openai_check,
)
from .gateways import FalClient, FalVideoGateway
from .downloads import host_is_public, system_resolver
from .errors import ApiError, openai_error
from .google_auth import TokenSource, VertexTokenSource
from .ids import (
    decode_character_id,
    decode_video_id,
    encode_character_id,
    encode_video_id,
)
from .images import ImageService, list_image_models
from .litellm_export import export_model_list
from .mcp_server import MCPHandler
from .media import REFERENCE_SIZE_LIMITS, MediaStore, UploadTooLarge, upload_chunks
from .outputs import OutputStore
from .model_prices import ModelPrices
from .pricing import LivePricingStore
from .prompt_guides import PromptGuides
from .prompt_optimizer import PromptOptimizer, optimizer_status
from .provider_jobs import ProviderJobStore, purge_expired
from .providers import (
    DEFAULT_PROVIDER,
    ProviderRegistry,
    ProviderUnavailable,
    VideoGateway,
    VideoProvider,
    parse_model_route,
    seedance,
    strip_model_namespace,
)
from .providers.alibaba import AlibabaClient, AlibabaProvider
from .providers.google import GoogleProvider
from .providers.google_backends import GeminiBackend, GoogleBackend, VertexBackend
from .providers.kling import KlingProvider
from .providers.kling.client import KlingClient
from .providers.kling.models import EFFECTS
from .providers.meta import MetaClient, MetaProvider
from .providers.seedance import SeedanceProvider
from .references import ReferenceResolver
from .schemas import MediaReference, MediaReferenceList, VideoList, VideoObject
from .translation import TranslationError, byteplus_to_openai
from .unified import CHARACTER_PREFIX
from .vault import (
    RETENTION_MAX_HOURS,
    RETENTION_MIN_HOURS,
    TOKEN_PREFIX,
    VaultError,
    VaultStore,
)

# Model that LiteLLM uses to route character lookups back to this proxy.
CHARACTER_MODEL = "kling-3.0-omni"
from .validation import ContractError
from .webhooks import WebhookDispatcher, validate_webhook_url
from .workers import JobRunner

logger = logging.getLogger(__name__)
# HappyWan accepts 50 images + 10 videos + 10 audio clips in one request.
MAX_REFERENCE_UPLOADS = 70


def modelark_error_code(error: ModelArkError) -> str:
    body = error.body if isinstance(error.body, dict) else {}
    upstream_error = body.get("error", body)
    code = upstream_error.get("code") if isinstance(upstream_error, dict) else None
    return str(code) if code else "modelark_error"


INTEGER_FIELDS = {
    "duration",
    "frames",
    "seed",
    "execution_expires_after",
    "priority",
    "n",
}
BOOLEAN_FIELDS = {
    "generate_audio",
    "watermark",
    "camera_fixed",
    "return_last_frame",
    "real_human",
    "enhance_prompt",
}
# Object or array fields; clients may send each as a JSON string, which is the
# one encoding every LiteLLM version forwards unchanged.
STRUCTURED_FIELDS = {
    "reference_urls",
    "content",
    "references",
    "shots",
    "provider_options",
    "speech",
    "audio",
    "commerce",
    "selections",
    "metadata",
    "extra_body",
    "video",
}
_BRACKETS = re.compile(r"\[([^\[\]]*)\]")


def _coerce(key: str, value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if key in INTEGER_FIELDS:
        try:
            return int(value)
        except ValueError:
            return value
    if key in BOOLEAN_FIELDS:
        return value.lower() in {"1", "true", "yes", "on"}
    return value


def _set_path(container: Any, tokens: list[str], key: str, value: Any) -> Any:
    """Apply one `name[a][]`-style form field the way LiteLLM serializes it.

    An empty token appends to an array; within an array of objects a new object
    starts as soon as a key repeats.
    """
    if not tokens:
        return _coerce(key, value)
    token, rest = tokens[0], tokens[1:]
    if token == "":
        items = container if isinstance(container, list) else []
        if not rest:
            items.append(value)
            return items
        last = items[-1] if items else None
        if not isinstance(last, dict) or (len(rest) == 1 and rest[0] in last):
            last = {}
            items.append(last)
        _set_path(last, rest, key, value)
        return items
    mapping = container if isinstance(container, dict) else {}
    mapping[token] = _set_path(mapping.get(token), rest, token, value)
    return mapping


def normalize_fields(data: dict[str, Any]) -> dict[str, Any]:
    for key in STRUCTURED_FIELDS.intersection(data):
        value = data[key]
        if isinstance(value, str) and value.strip()[:1] in {"[", "{"}:
            try:
                data[key] = json.loads(value)
            except json.JSONDecodeError:
                pass
    extra = data.pop("extra_body", None)
    if isinstance(extra, dict):
        for key, value in extra.items():
            data.setdefault(key, value)
        normalize_fields(data)
    return data


def form_to_data(items: list[tuple[str, Any]]) -> dict[str, Any]:
    """Rebuild a request body from multipart fields (plain or bracket notation)."""
    data: dict[str, Any] = {}
    for name, value in items:
        bracket = name.find("[")
        if bracket <= 0:
            data[name] = _coerce(name, value)
            continue
        base = name[:bracket]
        tokens = _BRACKETS.findall(name[bracket:])
        data[base] = _set_path(data.get(base), tokens, base, value)
    return normalize_fields(data)


async def parse_create_request(
    request: Request,
) -> tuple[dict[str, Any], UploadFile | None]:
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        fields: list[tuple[str, Any]] = []
        upload: UploadFile | None = None
        for key, value in form.multi_items():
            if key == "input_reference" and isinstance(value, StarletteUploadFile):
                upload = value
                continue
            if isinstance(value, StarletteUploadFile):
                continue
            fields.append((key, value))
        return form_to_data(fields), upload
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail="Request body must be JSON or multipart/form-data"
        ) from exc
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=400, detail="Request body must be a JSON object"
        )
    # LiteLLM < 1.100 forwards form fields as JSON strings; type them as for forms.
    return normalize_fields(
        {key: _coerce(key, value) for key, value in body.items()}
    ), None


def _should_fallback_to_gateway(exc: Exception) -> bool:
    """Return True only when a direct provider rejected the job BEFORE execution.

    Guaranteed safe against double-charging: billing/quota exhaustion, missing
    model access, or invalid direct credentials — never timeouts or 502s.
    """
    if isinstance(exc, ProviderCredentialsError):
        return True
    if isinstance(exc, ApiError):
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
                for kw in (
                    "quota",
                    "balance",
                    "insufficient",
                    "credit",
                    "resource package",
                )
            ):
                return True
    return False


def _prepare_fal_fallback_data(data: dict[str, Any]) -> dict[str, Any]:
    """Strip direct-only Kling fields not exposed on fal.ai during auto-fallback."""
    cleaned = dict(data)
    cleaned.pop("watermark", None)
    opts = cleaned.get("provider_options")
    if isinstance(opts, dict) and isinstance(opts.get("kling"), dict):
        kling_opts = {k: v for k, v in opts["kling"].items() if k != "prompt_mode"}
        new_opts = dict(opts)
        if kling_opts:
            new_opts["kling"] = kling_opts
        else:
            new_opts.pop("kling", None)
        if new_opts:
            cleaned["provider_options"] = new_opts
        else:
            cleaned.pop("provider_options", None)
    return cleaned


def _requests_real_human(data: dict[str, Any]) -> bool:
    references = [
        *(data.get("references") or []),
        *(data.get("reference_urls") or []),
    ]
    return data.get("real_human") is True or any(
        isinstance(item, dict) and item.get("real_human") is True for item in references
    )


# SPEC 11.7: no provider renders thumbnails or sprite sheets. Other variant
# names (video, audio, watermarked, product_image_1 …) are resolved per job.
UNSUPPORTED_VARIANTS = ("thumbnail", "spritesheet")


def with_public_id(video: VideoObject, model: str | None = None) -> VideoObject:
    """Expose the LiteLLM-routable ID; see ids.py for why."""
    video.id = encode_video_id(video.id, model or video.model)
    return video


API_DESCRIPTION = (
    "OpenAI-compatible video API for BytePlus Seedance, Google Veo 3.1, "
    "Gemini Omni, Kling, Alibaba HappyWan and Meta Muse Video, usable directly "
    "or behind LiteLLM. Video generation and editing only; there are no "
    "text-to-speech or audio-only endpoints. Native provider routes live under "
    "`/v1/providers/`."
)

# Tags by path prefix, most specific first.
OPENAPI_TAGS = [
    {
        "name": "Videos",
        "description": "OpenAI Videos API: create, edit, extend, remix, list, download.",
    },
    {
        "name": "Images",
        "description": "Unified & OpenAI-compatible Image Generation API (Nano Banana, Seedream, Muse Image 2, Kling Image, GPT Image 2.6).",
    },
    {
        "name": "Characters",
        "description": "Reusable Kling characters for `/v1/videos`.",
    },
    {
        "name": "Models",
        "description": "Models, capabilities, prompt guides and LiteLLM config.",
    },
    {
        "name": "Media",
        "description": "Reference uploads and provider assets (Kling elements, voices, real humans).",
    },
    {"name": "ModelArk native", "description": "Seedance task API passthrough."},
    {
        "name": "Google native",
        "description": "Veo operations and Gemini Omni interactions.",
    },
    {"name": "Kling native", "description": "Kling API passthrough."},
    {
        "name": "Alibaba native",
        "description": "Alibaba Cloud Model Studio (HappyWan) passthrough.",
    },
    {
        "name": "Meta native",
        "description": "Meta Model API (Muse Video 2) passthrough.",
    },
    {
        "name": "Vault",
        "description": "Encrypted per-user provider keys, personal REST/MCP tokens, and users.",
    },
    {
        "name": "MCP",
        "description": "Streamable HTTP Model Context Protocol server.",
    },
    {"name": "System", "description": "Health check."},
]
_TAG_PREFIXES = (
    ("/v1/videos/characters", "Characters"),
    ("/v1/videos", "Videos"),
    ("/v1/images", "Images"),
    ("/v1/models", "Models"),
    ("/v1/prompt-guides", "Models"),
    ("/v1/litellm", "Models"),
    ("/v1/media", "Media"),
    ("/v1/assets", "Media"),
    ("/v1/real-human", "Media"),
    ("/v1/providers/modelark", "ModelArk native"),
    ("/v1/providers/google", "Google native"),
    ("/v1/providers/kling", "Kling native"),
    ("/v1/providers/alibaba", "Alibaba native"),
    ("/v1/providers/meta", "Meta native"),
    ("/v1/vault", "Vault"),
    ("/v1/internal/vault", "Vault"),
    ("/mcp", "MCP"),
)


def _tag_for(path: str) -> str:
    return next(
        (tag for prefix, tag in _TAG_PREFIXES if path.startswith(prefix)), "System"
    )


def create_app(
    settings: Settings | None = None,
    *,
    ark_transport: httpx.AsyncBaseTransport | None = None,
    asset_transport: httpx.AsyncBaseTransport | None = None,
    download_transport: httpx.AsyncBaseTransport | None = None,
    webhook_transport: httpx.AsyncBaseTransport | None = None,
    google_transport: httpx.AsyncBaseTransport | None = None,
    kling_transport: httpx.AsyncBaseTransport | None = None,
    alibaba_transport: httpx.AsyncBaseTransport | None = None,
    meta_transport: httpx.AsyncBaseTransport | None = None,
    fal_transport: httpx.AsyncBaseTransport | None = None,
    image_transport: httpx.AsyncBaseTransport | None = None,
    vertex_token_source: TokenSource | None = None,
    reference_transport: httpx.AsyncBaseTransport | None = None,
    reference_resolver: Callable[[str], list[str]] | None = None,
    webhook_resolver: Callable[[str], list[str]] = system_resolver,
    validate_startup_credentials: bool = True,
) -> FastAPI:
    settings = settings or Settings()
    media = MediaStore(
        settings.media_dir, settings.max_upload_bytes, settings.media_ttl_seconds
    )
    ark = ModelArkClient(settings, ark_transport)
    assets = AssetClient(settings, asset_transport)
    model_cache: list[dict[str, Any]] | None = None
    model_cache_expires_at = 0.0
    model_cache_lock = asyncio.Lock()
    check_timeout = httpx.Timeout(settings.credential_validation_timeout_seconds)
    google_http = httpx.AsyncClient(timeout=check_timeout, transport=google_transport)
    kling_http = httpx.AsyncClient(timeout=check_timeout, transport=kling_transport)
    alibaba_http = httpx.AsyncClient(timeout=check_timeout, transport=alibaba_transport)
    meta_http = httpx.AsyncClient(timeout=check_timeout, transport=meta_transport)
    fal_http = httpx.AsyncClient(timeout=check_timeout, transport=fal_transport)
    if vertex_token_source is None and settings.vertex_project:
        vertex_token_source = VertexTokenSource(
            Path(settings.google_application_credentials)
            if settings.google_application_credentials
            else None
        )
    model_prices = ModelPrices(settings.model_prices_file)
    live_pricing = LivePricingStore(
        settings.model_prices_file, cache_path=settings.resolved_pricing_cache
    )
    credentials = CredentialMonitor(
        {
            "modelark": modelark_check(settings, ark, assets)
            if settings.modelark_configured
            else None,
            "google": google_check(settings, google_http, vertex_token_source)
            if settings.google_configured
            else None,
            "kling": kling_check(settings, kling_http)
            if settings.kling_configured
            else None,
            "alibaba": alibaba_check(
                settings,
                alibaba_http,
                on_models=live_pricing.apply_alibaba_live_models,
            )
            if settings.alibaba_configured
            else None,
            "meta": meta_check(settings, meta_http)
            if settings.meta_configured
            else None,
            "fal": fal_check(settings, fal_http)
            if settings.fal_configured
            else None,
        },
        validate=validate_startup_credentials,
    )
    # Kept for /health's legacy `credentials` field (ModelArk only).
    credential_state = credentials.state["modelark"]
    asset_jobs = AssetJobManager(
        settings,
        assets,
        ark,
        lambda data, references: seedance.build_task_payload(
            data, settings, None, internal_asset_references=references
        ),
        media.remove,
    )
    provider_jobs = ProviderJobStore(
        settings.provider_job_db, settings.provider_job_ttl_seconds
    )
    outputs = OutputStore(settings.output_dir)
    job_runner = JobRunner(
        provider_jobs,
        settings.provider_worker_concurrency,
        poll_interval_seconds=settings.provider_poll_interval_seconds,
        retry_base_seconds=settings.asset_transient_retry_seconds,
        retry_max_seconds=settings.asset_transient_retry_max_seconds,
    )
    prompt_guides = PromptGuides(settings.prompt_guides_dir)
    google_api = httpx.AsyncClient(
        timeout=settings.request_timeout_seconds,
        transport=google_transport,
        limits=httpx.Limits(
            max_connections=settings.max_upstream_connections,
            max_keepalive_connections=settings.max_keepalive_connections,
        ),
    )
    veo_backend: GoogleBackend | None = None
    if settings.google_veo_backend == "vertex" and settings.vertex_project:
        assert vertex_token_source is not None
        veo_backend = VertexBackend(
            settings, google_api, vertex_token_source, settings.google_veo_location
        )
    elif settings.google_veo_backend == "gemini" and settings.gemini_api_key:
        veo_backend = GeminiBackend(settings, google_api)
    omni_backend: GoogleBackend | None = None
    omni_preview_backend: GoogleBackend | None = None
    if settings.google_omni_backend == "both":
        if settings.gemini_api_key:
            omni_backend = GeminiBackend(settings, google_api)
        if settings.vertex_project:
            assert vertex_token_source is not None
            vertex = VertexBackend(
                settings, google_api, vertex_token_source, settings.google_omni_location
            )
            if omni_backend is None:
                omni_backend = vertex
            else:
                omni_preview_backend = vertex
    elif settings.google_omni_backend == "vertex" and settings.vertex_project:
        assert vertex_token_source is not None
        omni_backend = VertexBackend(
            settings, google_api, vertex_token_source, settings.google_omni_location
        )
    elif settings.google_omni_backend == "gemini" and settings.gemini_api_key:
        omni_backend = GeminiBackend(settings, google_api)
    references = ReferenceResolver(
        settings,
        media,
        provider_jobs,
        outputs,
        transport=reference_transport,
        resolver=reference_resolver or system_resolver,
    )
    enabled_providers: list[VideoProvider] = []
    if settings.modelark_configured:
        enabled_providers.append(
            SeedanceProvider(
                settings, ark, asset_jobs, media, download_transport, references
            )
        )
    if settings.google_configured:
        enabled_providers.append(
            GoogleProvider(
                settings,
                veo_backend,
                omni_backend,
                provider_jobs,
                outputs,
                references,
                download_transport or google_transport,
                omni_preview_backend=omni_preview_backend,
            )
        )
    kling_api = httpx.AsyncClient(
        timeout=settings.request_timeout_seconds,
        transport=kling_transport,
        limits=httpx.Limits(
            max_connections=settings.max_upstream_connections,
            max_keepalive_connections=settings.max_keepalive_connections,
        ),
    )
    if settings.kling_configured:
        kling_provider_instance = KlingProvider(
            settings,
            KlingClient(settings, kling_api),
            provider_jobs,
            outputs,
            references,
            download_transport or kling_transport,
        )
        kling_provider_instance.runner = job_runner
        job_runner.register("kling", kling_provider_instance.run_job)
        enabled_providers.append(kling_provider_instance)
    alibaba_api = httpx.AsyncClient(
        timeout=settings.request_timeout_seconds,
        transport=alibaba_transport,
        limits=httpx.Limits(
            max_connections=settings.max_upstream_connections,
            max_keepalive_connections=settings.max_keepalive_connections,
        ),
    )
    if settings.alibaba_configured:
        enabled_providers.append(
            AlibabaProvider(
                settings,
                AlibabaClient(settings, alibaba_api),
                provider_jobs,
                outputs,
                references,
                download_transport or alibaba_transport,
            )
        )
    meta_api = httpx.AsyncClient(
        timeout=settings.request_timeout_seconds,
        transport=meta_transport,
        limits=httpx.Limits(
            max_connections=settings.max_upstream_connections,
            max_keepalive_connections=settings.max_keepalive_connections,
        ),
    )
    fal_api = httpx.AsyncClient(
        timeout=settings.request_timeout_seconds,
        transport=fal_transport,
        limits=httpx.Limits(
            max_connections=settings.max_upstream_connections,
            max_keepalive_connections=settings.max_keepalive_connections,
        ),
    )
    openai_http = httpx.AsyncClient(timeout=check_timeout)
    image_http = httpx.AsyncClient(
        timeout=180.0,
        transport=image_transport,
        limits=httpx.Limits(
            max_connections=settings.max_upstream_connections,
            max_keepalive_connections=settings.max_keepalive_connections,
        ),
    )
    image_service = ImageService(
        provider_jobs=provider_jobs,
        outputs=outputs,
        media=media,
        references=references,
        http=image_http,
        vertex_token_source=vertex_token_source,
    )
    prompt_optimizer = PromptOptimizer(prompt_guides, image_http)
    if settings.meta_configured:
        enabled_providers.append(
            MetaProvider(
                settings,
                MetaClient(settings, meta_api),
                provider_jobs,
                outputs,
                references,
                download_transport or meta_transport,
            )
        )
    enabled_gateways: list[VideoGateway] = []
    if settings.fal_configured:
        enabled_gateways.append(
            FalVideoGateway(
                settings,
                FalClient(settings, fal_api),
                provider_jobs,
                outputs,
                references,
                download_transport or fal_transport,
            )
        )
    providers = ProviderRegistry(enabled_providers, enabled_gateways)
    vault = VaultStore(settings)

    def _retention_payload() -> dict[str, Any]:
        overrides = vault.get_retention_overrides()
        env_proxy_hours = max(1, round(settings.provider_job_ttl_seconds / 3600))
        env_ref_hours = max(1, round(settings.media_ttl_seconds / 3600))
        media_override = overrides["media_retention_hours"]
        ref_override = overrides["reference_retention_hours"]
        return {
            "media_retention_override_hours": media_override,
            "reference_retention_override_hours": ref_override,
            "proxy_job_env_hours": env_proxy_hours,
            "reference_env_hours": env_ref_hours,
            "effective_proxy_job_hours": media_override if media_override is not None else env_proxy_hours,
            "effective_reference_hours": ref_override if ref_override is not None else env_ref_hours,
            "media_source": "ui" if media_override is not None else "env",
            "reference_source": "ui" if ref_override is not None else "env",
            "min_hours": RETENTION_MIN_HOURS,
            "max_hours": RETENTION_MAX_HOURS,
        }

    def _apply_retention(*, recalculate: bool = False) -> dict[str, Any]:
        payload = _retention_payload()
        job_ttl = (
            payload["media_retention_override_hours"] * 3600
            if payload["media_retention_override_hours"] is not None
            else settings.provider_job_ttl_seconds
        )
        ref_ttl = (
            payload["reference_retention_override_hours"] * 3600
            if payload["reference_retention_override_hours"] is not None
            else settings.media_ttl_seconds
        )
        media.ttl_seconds = ref_ttl
        if recalculate:
            provider_jobs.recalculate_expiration(job_ttl)
        else:
            provider_jobs.ttl_seconds = job_ttl
        return payload

    _apply_retention(recalculate=False)
    settings.auto_gateway_fallback = vault.get_system_auto_gateway_fallback()

    @dataclass
    class _Runtime:
        settings: Settings
        providers: ProviderRegistry
        ark: ModelArkClient
        assets: AssetClient
        user_id: str | None = None
        user_overridden: frozenset[str] = frozenset()
        owned_clients: tuple[Any, ...] = ()

        def is_enabled(self, name: str) -> bool:
            if name not in self.providers.all_providers:
                return False
            if self.user_id is None:
                return credentials.enabled(name)
            return True

        def require(self, name: str) -> None:
            if name not in self.providers.all_providers:
                raise ProviderUnavailable(f"The '{name}' provider is not configured")
            if self.user_id is None or name not in self.user_overridden:
                if credentials.enabled(name):
                    credentials.require(name)

    default_runtime = _Runtime(
        settings=settings,
        providers=providers,
        ark=ark,
        assets=assets,
    )
    current_runtime: ContextVar[_Runtime] = ContextVar(
        "modelark_current_runtime", default=default_runtime
    )
    user_runtimes: dict[str, _Runtime] = {}

    def _build_user_runtime(user_id: str) -> _Runtime:
        effective = vault.build_effective_settings(user_id)
        stored_names = frozenset(
            p["id"]
            for p in vault.list_user_providers(user_id)
            if p["user_configured"]
        )
        owned: list[Any] = []
        user_ark = ark
        user_assets = assets
        user_enabled: list[VideoProvider] = []

        if effective.modelark_configured:
            if "modelark" in stored_names:
                user_ark = ModelArkClient(effective, ark_transport)
                user_assets = AssetClient(effective, asset_transport)
                owned.extend([user_ark, user_assets])
            user_enabled.append(
                SeedanceProvider(
                    effective,
                    user_ark,
                    asset_jobs,
                    media,
                    download_transport,
                    references,
                )
            )

        if effective.google_configured:
            u_vertex_source: TokenSource | None = None
            if effective.google_service_account_json:
                try:
                    info = json.loads(effective.google_service_account_json)
                    u_vertex_source = VertexTokenSource(None, service_account_info=info)
                except ValueError:
                    u_vertex_source = None
            elif effective.vertex_project:
                u_vertex_source = vertex_token_source or VertexTokenSource(
                    Path(effective.google_application_credentials)
                    if effective.google_application_credentials
                    else None
                )
            u_veo: GoogleBackend | None = None
            if effective.google_veo_backend == "vertex" and effective.vertex_project and u_vertex_source:
                u_veo = VertexBackend(
                    effective, google_api, u_vertex_source, effective.google_veo_location
                )
            elif effective.google_veo_backend == "gemini" and effective.gemini_api_key:
                u_veo = GeminiBackend(effective, google_api)
            elif effective.gemini_api_key:
                u_veo = GeminiBackend(effective, google_api)

            u_omni: GoogleBackend | None = None
            u_omni_preview: GoogleBackend | None = None
            if effective.google_omni_backend == "both":
                if effective.gemini_api_key:
                    u_omni = GeminiBackend(effective, google_api)
                if effective.vertex_project and u_vertex_source:
                    v_be = VertexBackend(
                        effective, google_api, u_vertex_source, effective.google_omni_location
                    )
                    if u_omni is None:
                        u_omni = v_be
                    else:
                        u_omni_preview = v_be
            elif effective.google_omni_backend == "vertex" and effective.vertex_project and u_vertex_source:
                u_omni = VertexBackend(
                    effective, google_api, u_vertex_source, effective.google_omni_location
                )
            elif effective.gemini_api_key:
                u_omni = GeminiBackend(effective, google_api)

            user_enabled.append(
                GoogleProvider(
                    effective,
                    u_veo,
                    u_omni,
                    provider_jobs,
                    outputs,
                    references,
                    download_transport or google_transport,
                    omni_preview_backend=u_omni_preview,
                )
            )

        if effective.kling_configured:
            u_kling = KlingProvider(
                effective,
                KlingClient(effective, kling_api),
                provider_jobs,
                outputs,
                references,
                download_transport or kling_transport,
            )
            u_kling.runner = job_runner
            user_enabled.append(u_kling)

        if effective.alibaba_configured:
            user_enabled.append(
                AlibabaProvider(
                    effective,
                    AlibabaClient(effective, alibaba_api),
                    provider_jobs,
                    outputs,
                    references,
                    download_transport or alibaba_transport,
                )
            )

        if effective.meta_configured:
            user_enabled.append(
                MetaProvider(
                    effective,
                    MetaClient(effective, meta_api),
                    provider_jobs,
                    outputs,
                    references,
                    download_transport or meta_transport,
                )
            )

        user_gateways: list[VideoGateway] = []
        if effective.fal_configured:
            user_gateways.append(
                FalVideoGateway(
                    effective,
                    FalClient(effective, fal_api),
                    provider_jobs,
                    outputs,
                    references,
                    download_transport or fal_transport,
                )
            )

        return _Runtime(
            settings=effective,
            providers=ProviderRegistry(user_enabled, user_gateways),
            ark=user_ark,
            assets=user_assets,
            user_id=user_id,
            user_overridden=stored_names,
            owned_clients=tuple(owned),
        )

    def _get_user_runtime(user_id: str) -> _Runtime:
        cached = user_runtimes.get(user_id)
        if cached is None:
            cached = _build_user_runtime(user_id)
            user_runtimes[user_id] = cached
        return cached

    async def _evict_user_runtime(user_id: str) -> None:
        old = user_runtimes.pop(user_id, None)
        if old is not None:
            for client in old.owned_clients:
                with suppress(Exception):
                    await client.close()

    def active_runtime() -> _Runtime:
        return current_runtime.get()

    webhooks = WebhookDispatcher(
        settings.provider_job_db,
        settings.webhook_secret,
        transport=webhook_transport,
        resolver=webhook_resolver,
        timeout_seconds=settings.webhook_timeout_seconds,
        max_attempts=settings.webhook_max_attempts,
    )

    def video_provider(video_id: str) -> VideoProvider:
        rt = active_runtime()
        provider = rt.providers.for_video(video_id)
        rt.require(provider.name)
        return provider

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async def cleanup_media() -> None:
            while True:
                await asyncio.sleep(settings.media_cleanup_interval_seconds)
                media.cleanup()
                purge_expired(provider_jobs, outputs)

        async def get_public_video(video_id: str) -> VideoObject:
            video = await video_provider(video_id).get_video(video_id)
            return with_public_id(video)

        async def deliver_webhooks() -> None:
            while True:
                await asyncio.sleep(settings.webhook_interval_seconds)
                try:
                    await webhooks.check(get_public_video)
                    await webhooks.deliver_due()
                except Exception:
                    logger.exception("Webhook maintenance failed")

        async def maintain_asset_jobs() -> None:
            while True:
                if credential_state["status"] == "valid":
                    await asset_jobs.maintenance()
                await asyncio.sleep(settings.asset_maintenance_interval_seconds)

        async def maintain_credential_state() -> None:
            while True:
                interval = settings.credential_validation_interval_seconds
                if credentials.needs_recheck():
                    interval = min(
                        interval, settings.credential_revalidation_interval_seconds
                    )
                await asyncio.sleep(interval)
                await credentials.refresh()

        async def maintain_pricing() -> None:
            while True:
                try:
                    await live_pricing.refresh_all()
                except Exception:
                    logger.exception("Background live pricing refresh failed")
                await asyncio.sleep(settings.pricing_refresh_interval_seconds)

        cleanup_task: asyncio.Task[None] | None = None
        webhook_task: asyncio.Task[None] | None = None
        asset_task: asyncio.Task[None] | None = None
        credential_task: asyncio.Task[None] | None = None
        pricing_task: asyncio.Task[None] | None = None
        try:
            if not any(
                map(
                    credentials.enabled,
                    ("modelark", "google", "kling", "alibaba", "meta", "fal"),
                )
            ):
                logger.warning(
                    "No video provider is configured; set ARK_API_KEY, "
                    "GEMINI_API_KEY/VERTEX_PROJECT, KLING_API_KEY, ALIBABA_API_KEY, "
                    "META_API_KEY, or FAL_API_KEY"
                )
            if validate_startup_credentials:
                await credentials.refresh()
            media.cleanup()
            purge_expired(provider_jobs, outputs)
            job_runner.resume()
            cleanup_task = asyncio.create_task(cleanup_media())
            webhook_task = asyncio.create_task(deliver_webhooks())
            asset_task = asyncio.create_task(maintain_asset_jobs())
            if validate_startup_credentials:
                credential_task = asyncio.create_task(maintain_credential_state())
                if settings.live_pricing_enabled:
                    pricing_task = asyncio.create_task(maintain_pricing())
            yield
        finally:
            if pricing_task is not None:
                pricing_task.cancel()
                with suppress(asyncio.CancelledError):
                    await pricing_task
            if cleanup_task is not None:
                cleanup_task.cancel()
                with suppress(asyncio.CancelledError):
                    await cleanup_task
            if webhook_task is not None:
                webhook_task.cancel()
                with suppress(asyncio.CancelledError):
                    await webhook_task
            await webhooks.close()
            if asset_task is not None:
                asset_task.cancel()
                with suppress(asyncio.CancelledError):
                    await asset_task
            if credential_task is not None:
                credential_task.cancel()
                with suppress(asyncio.CancelledError):
                    await credential_task
            for uid in list(user_runtimes):
                await _evict_user_runtime(uid)
            vault.close()
            await job_runner.close()
            provider_jobs.close()
            await asset_jobs.close()
            await assets.close()
            await ark.close()
            await google_http.aclose()
            await google_api.aclose()
            await kling_api.aclose()
            await kling_http.aclose()
            await alibaba_api.aclose()
            await alibaba_http.aclose()
            await meta_api.aclose()
            await meta_http.aclose()
            await fal_api.aclose()
            await fal_http.aclose()
            await openai_http.aclose()
            await image_http.aclose()

    app = FastAPI(
        title="AI Video Studio API",
        version=__version__,
        description=API_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.ark = ark
    app.state.assets = assets
    app.state.asset_jobs = asset_jobs
    app.state.credential_state = credential_state
    app.state.credentials = credentials
    app.state.providers = providers
    app.state.provider_jobs = provider_jobs
    app.state.outputs = outputs
    app.state.media = media
    app.state.job_runner = job_runner
    app.state.webhooks = webhooks
    app.state.vault = vault
    app.state.live_pricing = live_pricing

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        request.state.auth_kind = "public"
        request.state.vault_user = None
        request.state.vault_token = None
        path = request.url.path
        is_public = path.startswith(
            ("/health", "/media/reference/", "/v1/prompt-guides", "/prompt-guides")
        )
        authorization = request.headers.get("authorization", "")
        bearer = (
            authorization[7:].strip()
            if authorization.lower().startswith("bearer ")
            else ""
        )

        if not is_public:
            if bearer.startswith(TOKEN_PREFIX):
                required_scope = "mcp" if path.startswith("/mcp") else "rest"
                verified = vault.verify_token(bearer, required_scope=required_scope)
                if verified is None:
                    # Distinguish insufficient scope from invalid/revoked token.
                    if vault.verify_token(bearer, required_scope=None) is not None:
                        return openai_error(
                            f"This API key does not include the '{required_scope}' scope",
                            403,
                            "insufficient_scope",
                        )
                    response = openai_error("Invalid API key", 401, "invalid_api_key")
                    response.headers["WWW-Authenticate"] = "Bearer"
                    return response
                user, token_meta = verified
                request.state.auth_kind = "user_token"
                request.state.vault_user = user
                request.state.vault_token = token_meta
            elif settings.proxy_api_key:
                expected = f"Bearer {settings.proxy_api_key}"
                if not hmac.compare_digest(authorization, expected):
                    response = openai_error("Invalid API key", 401, "invalid_api_key")
                    response.headers["WWW-Authenticate"] = "Bearer"
                    return response
                request.state.auth_kind = "proxy_key"
            else:
                request.state.auth_kind = "dev"

            if request.state.auth_kind in {"proxy_key", "dev"}:
                studio_uid = request.headers.get("x-studio-user-id", "").strip()
                if studio_uid:
                    user = vault.get_user(studio_uid)
                    if user is None or not user["active"]:
                        return openai_error(
                            "Studio user not found or inactive", 401, "invalid_user"
                        )
                    request.state.vault_user = user

        rt_token = None
        try:
            if request.state.vault_user is not None:
                rt = _get_user_runtime(request.state.vault_user["id"])
                rt_token = current_runtime.set(rt)
            return await call_next(request)
        except VaultError as exc:
            return openai_error(str(exc), exc.status, exc.code)
        except ModelArkError as exc:
            return openai_error(str(exc), exc.status_code, modelark_error_code(exc))
        except AssetAPIError as exc:
            return openai_error(str(exc), 502, "modelark_asset_error")
        except TranslationError as exc:
            return openai_error(
                str(exc),
                400,
                getattr(exc, "code", "invalid_request"),
                getattr(exc, "param", None),
            )
        except ApiError as exc:
            return openai_error(str(exc), exc.status, exc.code)
        except ProviderUnavailable as exc:
            return openai_error(str(exc), 404, "model_unavailable")
        except ProviderCredentialsError as exc:
            return openai_error(str(exc), 503, exc.code)
        except UploadTooLarge as exc:
            return openai_error(str(exc), 413, "upload_too_large")
        except httpx.TimeoutException as exc:
            # Not retried: a create may already be accepted (and billed) upstream.
            logger.warning("Upstream timeout on %s: %r", request.url.path, exc)
            return openai_error(
                "The provider did not answer in time and the task could not be "
                "found afterwards. It was not resent, so nothing is billed twice.",
                504,
                "upstream_timeout",
            )
        except httpx.TransportError as exc:
            logger.warning(
                "Upstream connection failed on %s: %r", request.url.path, exc
            )
            return openai_error(
                f"The provider could not be reached: {exc}", 502, "upstream_unavailable"
            )
        finally:
            if rt_token is not None:
                current_runtime.reset(rt_token)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": settings.app_version,
            "credentials": deepcopy(credential_state),
            "providers": credentials.snapshot(),
        }

    async def modelark_models() -> list[dict[str, Any]]:
        nonlocal model_cache, model_cache_expires_at
        rt = active_runtime()
        if rt.user_id is not None and "modelark" in rt.user_overridden:
            if not rt.settings.model_management_configured:
                # Users who only configure ARK_API_KEY still get standard Seedance models.
                return [
                    {
                        "id": "dreamina-seedance-2-5-260628",
                        "object": "model",
                        "owned_by": "modelark",
                        "name": "Seedance 2.5",
                        "capabilities": seedance.capabilities_for("dreamina-seedance-2-5"),
                    },
                    {
                        "id": "dreamina-seedance-2-0-fast-260128",
                        "object": "model",
                        "owned_by": "modelark",
                        "name": "Seedance 2.0 Fast",
                        "capabilities": seedance.capabilities_for("dreamina-seedance-2-0-fast"),
                    },
                ]
            discovered = await rt.assets.list_available_seedance_models()
            return [
                {
                    "id": model["id"],
                    "object": "model",
                    "owned_by": "modelark",
                    "name": model["label"],
                    "capabilities": model["capabilities"],
                }
                for model in discovered
            ]
        if not rt.settings.model_management_configured:
            raise HTTPException(
                status_code=503,
                detail="Model discovery requires BytePlus access-key credentials",
            )
        now = time.monotonic()
        if model_cache is None or now >= model_cache_expires_at:
            async with model_cache_lock:
                now = time.monotonic()
                if model_cache is None or now >= model_cache_expires_at:
                    model_cache = await assets.list_available_seedance_models()
                    model_cache_expires_at = now + settings.model_cache_ttl_seconds
        return [
            {
                "id": model["id"],
                "object": "model",
                "owned_by": "modelark",
                "name": model["label"],
                "capabilities": model["capabilities"],
            }
            for model in model_cache
        ]

    async def collect_models() -> list[dict[str, Any]]:
        """Models of every usable provider & gateway; fails only if none can answer."""
        rt = active_runtime()
        sources = [
            (name, loader)
            for name, loader in (
                ("modelark", modelark_models),
                ("google", lambda: rt.providers.providers["google"].list_models()),
                ("kling", lambda: rt.providers.providers["kling"].list_models()),
                ("alibaba", lambda: rt.providers.providers["alibaba"].list_models()),
                ("meta", lambda: rt.providers.providers["meta"].list_models()),
            )
            if rt.is_enabled(name) and name in rt.providers.providers
        ]
        gateway_sources = [
            (gw_name, gw)
            for gw_name, gw in rt.providers.gateways.items()
            if rt.is_enabled(gw_name)
        ]
        total_sources = len(sources) + len(gateway_sources)
        models: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        failures: list[Exception] = []
        for name, loader in sources:
            try:
                rt.require(name)
                for item in await loader():
                    models.append(item)
                    by_id[item["id"]] = item
            except (ProviderCredentialsError, ApiError, HTTPException) as exc:
                logger.warning("Model discovery for %s failed: %s", name, exc)
                failures.append(exc)
        for gw_name, gateway in gateway_sources:
            try:
                rt.require(gw_name)
                gw_label = f"{CREDENTIAL_LABELS.get(gw_name, gw_name)} (Gateway)"
                for gw_model in await gateway.list_models():
                    mid = gw_model["id"]
                    if mid in by_id:
                        existing = by_id[mid]
                        direct_owner = str(existing.get("owned_by") or "direct")
                        direct_label = f"{CREDENTIAL_LABELS.get(direct_owner, direct_owner)} (Direkt)"
                        routing = existing.setdefault(
                            "routing",
                            {
                                "default_route": "direct",
                                "available_routes": ["direct"],
                                "routes": {"direct": {"label": direct_label}},
                            },
                        )
                        if gw_name not in routing["available_routes"]:
                            routing["available_routes"].append(gw_name)
                        routing["routes"][gw_name] = {
                            "label": gw_label,
                            "capabilities": gw_model["capabilities"],
                        }
                    else:
                        gw_model["routing"] = {
                            "default_route": gw_name,
                            "available_routes": [gw_name],
                            "routes": {gw_name: {"label": gw_label}},
                        }
                        models.append(gw_model)
                        by_id[mid] = gw_model
            except (ProviderCredentialsError, ApiError, HTTPException) as exc:
                logger.warning("Model discovery for gateway %s failed: %s", gw_name, exc)
                failures.append(exc)
        if failures and len(failures) == total_sources:
            raise failures[0]
        models.extend(list_image_models(rt.settings))
        for model in models:
            guide = prompt_guides.for_model(model["id"])
            model["links"] = {"prompt_guide": guide.summary()["url"] if guide else None}
            pricing = live_pricing.for_model(model["id"])
            if pricing is not None:
                model["pricing"] = pricing
        return models

    @app.get("/v1/pricing")
    @app.get("/pricing", include_in_schema=False)
    async def get_pricing_summary() -> dict[str, Any]:
        return live_pricing.summary()

    @app.post("/v1/pricing/refresh")
    async def refresh_pricing() -> dict[str, Any]:
        return await live_pricing.refresh_all()

    @app.get("/v1/models")
    @app.get("/models", include_in_schema=False)
    async def list_models() -> dict[str, Any]:
        return {"object": "list", "data": await collect_models()}

    @app.get("/v1/models/{model_id:path}")
    @app.get("/models/{model_id:path}", include_in_schema=False)
    async def get_model(model_id: str) -> dict[str, Any]:
        bare = strip_model_namespace(model_id)
        model = next((m for m in await collect_models() if m["id"] == bare), None)
        if model is None:
            raise ProviderUnavailable(f"Model '{bare}' is not available on this proxy")
        guide = prompt_guides.for_model(bare)
        return {
            **model,
            "prompt_guide": {**guide.summary(), "markdown": guide.markdown()}
            if guide
            else None,
        }

    @app.get("/v1/prompt-guides")
    @app.get("/prompt-guides", include_in_schema=False)
    async def list_prompt_guides() -> dict[str, Any]:
        return {
            "object": "list",
            "data": [guide.summary() for guide in prompt_guides.all()],
        }

    @app.get("/v1/prompt-guides/{guide_id}")
    @app.get("/prompt-guides/{guide_id}", include_in_schema=False)
    async def get_prompt_guide(guide_id: str, request: Request):
        guide = prompt_guides.get(guide_id)
        if guide is None:
            return openai_error(
                f"Prompt guide '{guide_id}' not found", 404, "not_found"
            )
        if "application/json" in request.headers.get("accept", ""):
            return {**guide.summary(), "markdown": guide.markdown()}
        return PlainTextResponse(
            guide.markdown(), media_type="text/markdown; charset=utf-8"
        )

    @app.get("/v1/prompts/optimizer-status")
    async def get_prompt_optimizer_status() -> dict[str, Any]:
        return optimizer_status(active_runtime().settings)

    @app.post("/v1/prompts/optimize")
    async def optimize_prompt_route(request: Request) -> dict[str, Any]:
        body = await json_body(request)
        return await prompt_optimizer.optimize(active_runtime().settings, body)

    @app.get("/v1/litellm/config")
    async def litellm_config(
        format: str = "yaml",
        api_base: str | None = None,
        name_template: str = "{family_slug}_api",
        include_routes: bool = False,
    ):
        base = api_base or (
            f"{settings.public_base_url.rstrip('/')}/v1"
            if settings.public_base_url
            else "http://modelarkapi_server:8080/v1"
        )
        try:
            config = export_model_list(
                await collect_models(),
                prompt_guides,
                model_prices,
                api_base=base,
                public_base_url=settings.public_base_url,
                name_template=name_template,
                include_routes=include_routes,
            )
        except (KeyError, IndexError) as exc:
            raise TranslationError(
                "name_template may only use {family_slug} and {model}"
            ) from exc
        if format == "json":
            return config
        return PlainTextResponse(
            yaml.safe_dump(config, sort_keys=False, allow_unicode=True, width=1000),
            media_type="application/yaml",
        )

    @app.get("/v1/real-human/configuration")
    @app.get("/real-human/configuration", include_in_schema=False)
    async def real_human_configuration() -> dict[str, Any]:
        if credentials.enabled("modelark"):
            credentials.require("modelark")
        if not settings.real_human_assets_configured:
            return {"configured": False, "verified": False}
        result = await assets.list_asset_groups()
        items = result.get("Items", [])
        matched = next(
            (
                item
                for item in items
                if isinstance(item, dict)
                and item.get("Id") == settings.byteplus_asset_group_id
            ),
            None,
        )
        return {
            "configured": True,
            "verified": matched is not None,
            "group_id": settings.byteplus_asset_group_id,
            "project_name": settings.byteplus_project_name,
            "group_type": matched.get("GroupType") if matched else None,
        }

    @app.get("/media/reference/{name}", include_in_schema=False)
    async def reference_media(name: str):
        path = media.resolve(name)
        if not path:
            raise HTTPException(status_code=404, detail="Reference not found")
        media_type = mimetypes.guess_type(path.name)[0]
        return FileResponse(
            path,
            media_type=media_type,
            headers={
                "Cache-Control": "private, no-store, max-age=0",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )

    @app.post("/v1/media/references", response_model=MediaReferenceList)
    async def upload_references(request: Request) -> MediaReferenceList:
        if not settings.public_base_url:
            raise TranslationError(
                "PUBLIC_BASE_URL is required for uploaded references"
            )
        form = await request.form()
        uploads = [
            value
            for _, value in form.multi_items()
            if isinstance(value, StarletteUploadFile)
        ]
        if not uploads:
            raise TranslationError("At least one reference file is required")
        if len(uploads) > MAX_REFERENCE_UPLOADS:
            raise TranslationError(
                f"At most {MAX_REFERENCE_UPLOADS} reference files are allowed "
                "per upload"
            )

        saved: list[str] = []
        references: list[MediaReference] = []
        try:
            for upload in uploads:
                name, media_type = await media.save(
                    upload_chunks(upload),
                    filename=upload.filename,
                    declared_type=upload.content_type,
                )
                saved.append(name)
                kind = media_type.split("/", 1)[0]
                path = media.resolve(name)
                size_limit = REFERENCE_SIZE_LIMITS[kind]
                if path and path.stat().st_size > size_limit:
                    raise UploadTooLarge(
                        f"{kind.capitalize()} reference exceeds {size_limit} bytes"
                    )
                references.append(
                    MediaReference(
                        id=name,
                        url=(
                            f"{settings.public_base_url.rstrip('/')}"
                            f"/media/reference/{name}"
                        ),
                        media_type=media_type,
                        kind=kind,
                        filename=upload.filename,
                        expires_at=int(time.time()) + media.ttl_seconds,
                    )
                )
        except Exception:
            for name in saved:
                media.remove(name)
            raise
        return MediaReferenceList(data=references)

    @app.get("/v1/media/references/{reference_id}", include_in_schema=False)
    async def get_reference_media(reference_id: str):
        return await reference_media(reference_id)

    @app.delete("/v1/media/references/{reference_id}")
    async def delete_reference(reference_id: str) -> dict[str, Any]:
        return {"id": reference_id, "deleted": media.remove(reference_id)}

    async def create_video(request: Request) -> VideoObject:
        data, upload = await parse_create_request(request)
        return await create_from(data, upload)

    async def source_reference(
        source: Any,
    ) -> tuple[dict[str, Any], str | None, VideoObject | None]:
        """Reference and model for an OpenAI `video` source (id, URL, or upload)."""
        source_id = str(
            (source or {}).get("id") if isinstance(source, dict) else source or ""
        )
        if not source_id:
            raise TranslationError("video.id is required")
        if source_id.startswith(("data:", "https://")):
            return {"type": "video", "url": source_id}, None, None
        internal = decode_video_id(source_id)
        try:
            video = await video_provider(internal).get_video(internal)
        except (ApiError, ProviderUnavailable):
            return {"type": "video", "upload_id": internal}, None, None
        return {"task_id": internal, "role": "base_video"}, video.model, video

    async def derived_create(
        body: dict[str, Any], source: Any, task: str
    ) -> VideoObject:
        data = normalize_fields(dict(body))
        reference, model, video = await source_reference(source)
        data.setdefault("model", model)
        resolution = (video.model_extra or {}).get("resolution") if video else None
        if (
            task == "edit"
            and resolution
            and data["model"] == model
            and not {"resolution", "size", "quality"} & data.keys()
        ):
            # A remix or edit keeps the source's resolution unless asked otherwise.
            data["resolution"] = resolution
        data["task"] = task
        data["references"] = [reference, *(data.get("references") or [])]
        return await create_from(data, None)

    async def json_body(request: Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise TranslationError("Request body must be a JSON object")
        return body

    @app.post("/v1/videos/edits", response_model=VideoObject)
    @app.post("/videos/edits", response_model=VideoObject, include_in_schema=False)
    async def edit_video(request: Request) -> VideoObject:
        body = await json_body(request)
        return await derived_create(body, body.pop("video", None), "edit")

    @app.post("/v1/videos/extensions", response_model=VideoObject)
    @app.post("/videos/extensions", response_model=VideoObject, include_in_schema=False)
    async def extend_video(request: Request) -> VideoObject:
        body = await json_body(request)
        return await derived_create(body, body.pop("video", None), "extend")

    @app.post("/v1/videos/{video_id}/remix", response_model=VideoObject)
    @app.post(
        "/videos/{video_id}/remix", response_model=VideoObject, include_in_schema=False
    )
    async def remix_video(video_id: str, request: Request) -> VideoObject:
        video = await derived_create(await json_body(request), {"id": video_id}, "edit")
        source = decode_video_id(video_id)
        source_model = (await video_provider(source).get_video(source)).model
        video.remixed_from_video_id = encode_video_id(source, source_model)
        return video

    async def create_from(
        data: dict[str, Any], upload: UploadFile | None
    ) -> VideoObject:
        model = data.get("model")
        if not isinstance(model, str) or not model.strip():
            raise TranslationError("model is required")
        source_id = data.get("input_reference_task_id")
        if isinstance(source_id, str):
            data["input_reference_task_id"] = decode_video_id(source_id)
        webhook_url = data.pop("webhook_url", None)
        if webhook_url is not None:
            if not settings.webhook_secret:
                raise TranslationError(
                    "webhook_url requires WEBHOOK_SECRET to be configured on the proxy"
                )
            try:
                validate_webhook_url(str(webhook_url))
            except ValueError as exc:
                raise TranslationError(str(exc)) from exc
            host = urlparse(str(webhook_url)).hostname or ""
            if not await host_is_public(host, webhook_resolver):
                raise TranslationError("webhook_url must resolve to a public address")
        rt = active_runtime()
        ns_route, bare_model = parse_model_route(model)
        requested_route = str(data.pop("route", None) or "").strip().lower() or None
        if requested_route == "auto":
            requested_route = None
        # For draft upgrades, automatically route back to the gateway/provider that created the draft.
        if requested_route is None and ns_route is None and data.get("draft_task_id") is not None:
            draft_internal = decode_video_id(str(data["draft_task_id"]).strip())
            if draft_internal.startswith("vid-fal-"):
                requested_route = "fal"
            elif draft_internal.startswith("vid-kling-"):
                requested_route = "direct"
        explicit_route = requested_route or ns_route
        provider = rt.providers.for_model(model, route=requested_route)
        if provider.name != "modelark" and _requests_real_human(data):
            raise ContractError(
                "real_human is available for Seedance models only",
                code="unsupported_parameter",
                param="real_human",
            )
        allow_fallback = (
            explicit_route is None
            and rt.settings.auto_gateway_fallback
            and provider.name not in rt.providers.gateways
            and data.get("draft_task_id") is None
        )
        try:
            rt.require(provider.name)
            video = await provider.create_video(data, upload)
        except (ProviderCredentialsError, ApiError) as exc:
            fallback_gw = (
                rt.providers.fallback_gateway_for(bare_model) if allow_fallback else None
            )
            if (
                fallback_gw is None
                or not rt.is_enabled(fallback_gw.name)
                or not _should_fallback_to_gateway(exc)
            ):
                raise
            logger.warning(
                "Direct provider '%s' rejected '%s' (%s); falling back to gateway '%s'",
                provider.name,
                bare_model,
                getattr(exc, "code", type(exc).__name__),
                fallback_gw.name,
            )
            rt.require(fallback_gw.name)
            video = await fallback_gw.create_video(
                _prepare_fal_fallback_data(data), upload
            )
            job_row = provider_jobs.get(video.id)
            if job_row is not None:
                meta = dict(job_row.get("metadata") or {})
                meta["fallback_from"] = provider.name
                meta["fallback_reason"] = getattr(exc, "code", "upstream_error")
                provider_jobs.update(video.id, metadata=meta)
                video = provider_jobs.to_video(provider_jobs.get(video.id) or job_row)
        if webhook_url is not None:
            webhooks.watch(video.id, str(webhook_url), video.status)
        return with_public_id(video, strip_model_namespace(model))

    app.add_api_route(
        "/v1/videos", create_video, methods=["POST"], response_model=VideoObject
    )
    app.add_api_route(
        "/videos",
        create_video,
        methods=["POST"],
        response_model=VideoObject,
        include_in_schema=False,
    )

    async def list_videos(request: Request) -> VideoList:
        query = request.query_params
        rt = active_runtime()
        if any(
            key in {"page_num", "page_size"} or key.startswith("filter.")
            for key in query
        ):
            # Previous Seedance clients: ModelArk's own paging, unchanged.
            if not rt.is_enabled(DEFAULT_PROVIDER):
                return VideoList(data=[])
            rt.require(DEFAULT_PROVIDER)
            videos = await rt.providers.providers[DEFAULT_PROVIDER].list_videos(request)
            videos.data = [with_public_id(video) for video in videos.data]
            return videos
        return await combined_list(query)

    async def combined_list(query: Any) -> VideoList:
        """SPEC 11.5: ModelArk tasks plus the local job register, newest first."""
        rt = active_runtime()
        try:
            limit = int(query.get("limit", 20))
        except ValueError as exc:
            raise TranslationError("limit must be an integer") from exc
        if not 1 <= limit <= 100:
            raise TranslationError("limit must be between 1 and 100")
        order = query.get("order", "desc")
        if order not in {"asc", "desc"}:
            raise TranslationError("order must be asc or desc")
        wanted = query.get("provider")
        model = query.get("model")
        model = strip_model_namespace(model) if model else None
        status = query.get("status")

        videos: list[VideoObject] = []
        warnings: list[dict[str, Any]] = []
        for name, provider in rt.providers.all_providers.items():
            if wanted not in (None, name) or not rt.is_enabled(name):
                continue
            try:
                rt.require(name)
                if name == DEFAULT_PROVIDER:
                    params = [("page_size", "100")]
                    if model:
                        params.append(("filter.model", model))
                    result = await provider.native_list(params)
                    videos.extend(
                        byteplus_to_openai(item) for item in result.get("items") or []
                    )
                else:
                    videos.extend(
                        provider_jobs.to_video(job)
                        for job in provider_jobs.list(provider=name, limit=500)
                        if not str(job["id"]).startswith("img-")
                    )
            except (
                ApiError,
                HTTPException,
                ModelArkError,
                ProviderCredentialsError,
                httpx.HTTPError,
            ) as exc:
                detail = getattr(exc, "detail", None) or str(exc)
                warnings.append({"provider": name, "message": str(detail)})
        videos = [
            video
            for video in videos
            if (not model or strip_model_namespace(video.model or "") == model)
            and (not status or video.status == status)
        ]
        # The ID breaks ties, so paging with `after` is stable within a second.
        videos.sort(
            key=lambda video: (video.created_at or 0, video.id),
            reverse=order == "desc",
        )
        after = query.get("after")
        if after:
            internal = decode_video_id(after)
            position = next(
                (i for i, video in enumerate(videos) if video.id == internal), None
            )
            videos = videos[position + 1 :] if position is not None else []
        page = [with_public_id(video) for video in videos[:limit]]
        return VideoList(
            data=page,
            has_more=len(videos) > limit,
            first_id=page[0].id if page else None,
            last_id=page[-1].id if page else None,
            warnings=warnings or None,
        )

    app.add_api_route(
        "/v1/videos", list_videos, methods=["GET"], response_model=VideoList
    )
    app.add_api_route(
        "/videos",
        list_videos,
        methods=["GET"],
        response_model=VideoList,
        include_in_schema=False,
    )

    async def get_video(video_id: str) -> VideoObject:
        video_id = decode_video_id(video_id)
        return with_public_id(await video_provider(video_id).get_video(video_id))

    app.add_api_route(
        "/v1/videos/{video_id}", get_video, methods=["GET"], response_model=VideoObject
    )
    app.add_api_route(
        "/videos/{video_id}",
        get_video,
        methods=["GET"],
        response_model=VideoObject,
        include_in_schema=False,
    )

    async def delete_video(video_id: str) -> VideoObject:
        video_id = decode_video_id(video_id)
        video = await video_provider(video_id).delete_video(video_id)
        # SPEC 11.6: OpenAI's deletion shape plus the previous video fields.
        video.object = "video.deleted"
        video.deleted = True
        return with_public_id(video)

    app.add_api_route(
        "/v1/videos/{video_id}",
        delete_video,
        methods=["DELETE"],
        response_model=VideoObject,
    )
    app.add_api_route(
        "/videos/{video_id}",
        delete_video,
        methods=["DELETE"],
        response_model=VideoObject,
        include_in_schema=False,
    )

    async def stream_task_output(
        video_id: str,
        field: str,
        media_type: str,
        output: int = 0,
        variant: str = "video",
    ) -> StreamingResponse | JSONResponse:
        video_id = decode_video_id(video_id)
        provider = video_provider(video_id)
        if variant == "video":
            return await provider.stream_output(
                video_id, field, media_type, output=output
            )
        return await provider.stream_output(
            video_id, field, media_type, output=output, variant=variant
        )

    async def video_content(
        video_id: str, output: int = 0, variant: str = "video", format: str = "mp3"
    ):
        if variant == "last_frame":
            return await stream_task_output(video_id, "last_frame_url", "image/png")
        if variant in UNSUPPORTED_VARIANTS:
            return openai_error(
                f"Unsupported variant '{variant}'; no provider renders it",
                400,
                "unsupported_parameter",
                "variant",
            )
        if variant == "audio" and format == "wav":
            variant = "audio_wav"
        return await stream_task_output(
            video_id, "video_url", "video/mp4", output=output, variant=variant
        )

    async def last_frame_content(video_id: str):
        return await stream_task_output(video_id, "last_frame_url", "image/png")

    app.add_api_route("/v1/videos/{video_id}/content", video_content, methods=["GET"])
    app.add_api_route(
        "/videos/{video_id}/content",
        video_content,
        methods=["GET"],
        include_in_schema=False,
    )
    app.add_api_route(
        "/v1/videos/{video_id}/last_frame", last_frame_content, methods=["GET"]
    )
    app.add_api_route(
        "/videos/{video_id}/last_frame",
        last_frame_content,
        methods=["GET"],
        include_in_schema=False,
    )

    @app.post("/v1/providers/google/veo/{model}:predictLongRunning")
    async def native_veo_create(model: str, request: Request) -> dict[str, Any]:
        google = google_provider()
        body = await request.json()
        if not isinstance(body, dict):
            raise TranslationError("Request body must be a JSON object")
        result = await google.create_native_veo(model, body)
        job_id = result.pop("proxy_job_id")
        public_id = encode_video_id(job_id, strip_model_namespace(model))
        return {
            **result,
            "proxy": {"id": public_id, "status_url": f"/v1/videos/{public_id}"},
        }

    @app.get("/v1/providers/google/veo/operations/{video_id}")
    async def native_veo_operation(video_id: str) -> dict[str, Any]:
        video_id = decode_video_id(video_id)
        return await video_provider(video_id).native_operation(video_id)

    def google_provider() -> Any:
        rt = active_runtime()
        rt.require("google")
        google = rt.providers.providers.get("google")
        if google is None:
            raise ProviderUnavailable("The 'google' provider is not configured")
        return google

    @app.post("/v1/providers/google/interactions")
    async def native_interaction_create(request: Request) -> dict[str, Any]:
        result = await google_provider().create_native_omni(await json_body(request))
        job_id = result.pop("proxy_job_id")
        public_id = encode_video_id(
            job_id, strip_model_namespace(result.get("model") or "")
        )
        return {
            **result,
            "proxy": {"id": public_id, "status_url": f"/v1/videos/{public_id}"},
        }

    @app.get("/v1/providers/google/interactions/{video_id}")
    async def native_interaction_get(video_id: str) -> dict[str, Any]:
        return await google_provider().native_operation(decode_video_id(video_id))

    @app.post("/v1/providers/google/interactions/{video_id}/cancel")
    async def native_interaction_cancel(video_id: str) -> dict[str, Any]:
        return await google_provider().native_cancel(decode_video_id(video_id))

    @app.delete("/v1/providers/google/interactions/{video_id}")
    async def native_interaction_delete(video_id: str) -> VideoObject:
        return await delete_video(video_id)

    def modelark_provider() -> Any:
        rt = active_runtime()
        rt.require(DEFAULT_PROVIDER)
        provider = rt.providers.providers.get(DEFAULT_PROVIDER)
        if provider is None:
            raise ProviderUnavailable("The 'modelark' provider is not configured")
        return provider

    @app.post("/v1/providers/modelark/tasks")
    async def native_task_create(request: Request) -> dict[str, Any]:
        body = await json_body(request)
        result = await modelark_provider().native_create(body)
        public_id = encode_video_id(
            str(result["id"]), strip_model_namespace(str(body.get("model") or ""))
        )
        return {
            **result,
            "proxy": {"id": public_id, "status_url": f"/v1/videos/{public_id}"},
        }

    @app.get("/v1/providers/modelark/tasks")
    async def native_task_list(request: Request) -> dict[str, Any]:
        return await modelark_provider().native_list(
            list(request.query_params.multi_items())
        )

    @app.get("/v1/providers/modelark/tasks/{task_id}")
    async def native_task_get(task_id: str) -> dict[str, Any]:
        return await modelark_provider().native_get(decode_video_id(task_id))

    @app.delete("/v1/providers/modelark/tasks/{task_id}")
    async def native_task_delete(task_id: str) -> dict[str, Any]:
        return await modelark_provider().native_delete(decode_video_id(task_id))

    def kling_provider() -> Any:
        rt = active_runtime()
        rt.require("kling")
        kling = rt.providers.providers.get("kling")
        if kling is None:
            raise ProviderUnavailable("The 'kling' provider is not configured")
        return kling

    @app.get("/v1/providers/kling/effects")
    async def kling_effects() -> dict[str, Any]:
        kling_provider()
        return {"object": "list", "data": EFFECTS}

    @app.get("/v1/providers/kling/{path:path}", operation_id="native_kling_get")
    @app.post("/v1/providers/kling/{path:path}", operation_id="native_kling_post")
    async def native_kling(path: str, request: Request) -> dict[str, Any]:
        body = None
        if request.method == "POST":
            body = await request.json() if await request.body() else {}
            if not isinstance(body, dict):
                raise TranslationError("Request body must be a JSON object")
        raw, job = await kling_provider().native(
            request.method, path, dict(request.query_params), body
        )
        if job is not None:
            public_id = encode_video_id(job["id"], job["model"])
            raw = {
                **raw,
                "proxy": {"id": public_id, "status_url": f"/v1/videos/{public_id}"},
            }
        return raw

    def alibaba_provider() -> Any:
        rt = active_runtime()
        rt.require("alibaba")
        alibaba = rt.providers.providers.get("alibaba")
        if alibaba is None:
            raise ProviderUnavailable("The 'alibaba' provider is not configured")
        return alibaba

    @app.get("/v1/providers/alibaba/{path:path}", operation_id="native_alibaba_get")
    @app.post("/v1/providers/alibaba/{path:path}", operation_id="native_alibaba_post")
    async def native_alibaba(path: str, request: Request) -> dict[str, Any]:
        body = None
        if request.method == "POST":
            body = await request.json() if await request.body() else {}
            if not isinstance(body, dict):
                raise TranslationError("Request body must be a JSON object")
        raw, job = await alibaba_provider().native(
            request.method, path, dict(request.query_params), body
        )
        if job is not None:
            public_id = encode_video_id(job["id"], job["model"])
            raw = {
                **raw,
                "proxy": {"id": public_id, "status_url": f"/v1/videos/{public_id}"},
            }
        return raw

    def meta_provider() -> Any:
        rt = active_runtime()
        rt.require("meta")
        meta = rt.providers.providers.get("meta")
        if meta is None:
            raise ProviderUnavailable("The 'meta' provider is not configured")
        return meta

    @app.get("/v1/providers/meta/{path:path}", operation_id="native_meta_get")
    @app.post("/v1/providers/meta/{path:path}", operation_id="native_meta_post")
    @app.delete("/v1/providers/meta/{path:path}", operation_id="native_meta_delete")
    async def native_meta(path: str, request: Request) -> dict[str, Any]:
        body = None
        if request.method == "POST":
            body = await request.json() if await request.body() else {}
            if not isinstance(body, dict):
                raise TranslationError("Request body must be a JSON object")
        raw, job = await meta_provider().native(
            request.method, path, dict(request.query_params), body
        )
        if job is not None:
            public_id = encode_video_id(job["id"], job["model"])
            raw = {
                **raw,
                "proxy": {"id": public_id, "status_url": f"/v1/videos/{public_id}"},
            }
        return raw

    def character(asset: dict[str, Any], name: str | None = None) -> dict[str, Any]:
        plain = CHARACTER_PREFIX + str(asset["id"]).removeprefix("asset-")
        return {
            # Routed by LiteLLM through any Kling deployment of this proxy.
            "id": encode_character_id(plain, CHARACTER_MODEL),
            "object": "character",
            "created_at": int(time.time()),
            # LiteLLM's CharacterObject requires a string, even while processing.
            "name": asset.get("name") or name or "",
            "status": asset.get("status"),
            "error": asset.get("error"),
        }

    @app.post("/v1/videos/characters")
    @app.post("/videos/characters", include_in_schema=False)
    async def create_character(request: Request) -> dict[str, Any]:
        """OpenAI character from a short video, stored as a Kling video element."""
        if not settings.public_base_url:
            raise TranslationError("PUBLIC_BASE_URL is required to create characters")
        form = await request.form()
        name = form.get("name")
        video = form.get("video")
        if not isinstance(name, str) or not isinstance(video, StarletteUploadFile):
            raise TranslationError("A character needs a name and a video file")
        saved, _ = await media.save(
            upload_chunks(video),
            filename=video.filename,
            declared_type=video.content_type,
        )
        description = form.get("description")
        asset = await kling_provider().assets.create(
            {
                "type": "element",
                "name": name,
                "description": description if isinstance(description, str) else name,
                "references": [
                    {
                        "type": "video",
                        "url": f"{settings.public_base_url.rstrip('/')}"
                        f"/media/reference/{saved}",
                    }
                ],
            }
        )
        return character(asset, name)

    @app.get("/v1/videos/characters/{character_id}")
    @app.get("/videos/characters/{character_id}", include_in_schema=False)
    async def get_character(character_id: str) -> dict[str, Any]:
        character_id = decode_character_id(character_id)
        if not character_id.startswith(CHARACTER_PREFIX):
            raise ApiError(f"Character '{character_id}' not found", 404, "not_found")
        asset_id = "asset-" + character_id.removeprefix(CHARACTER_PREFIX)
        return character(await kling_provider().assets.get(asset_id))

    def asset_provider(provider: str) -> Any:
        if provider != "kling":
            raise TranslationError(
                "Reusable assets exist for the kling provider only; Seedance "
                "real-human assets are managed per request"
            )
        return kling_provider().assets

    @app.get("/v1/assets")
    async def list_assets(
        provider: str = "kling", type: str = "element", scope: str = "custom"
    ) -> dict[str, Any]:
        return {
            "object": "list",
            "data": await asset_provider(provider).list(type, scope),
        }

    @app.post("/v1/assets")
    async def create_asset(request: Request) -> dict[str, Any]:
        body = await json_body(request)
        return await asset_provider(str(body.get("provider", "kling"))).create(body)

    @app.get("/v1/assets/{asset_id}")
    async def get_asset(asset_id: str) -> dict[str, Any]:
        return await asset_provider("kling").get(asset_id)

    @app.delete("/v1/assets/{asset_id}")
    async def delete_asset(asset_id: str) -> dict[str, Any]:
        return await asset_provider("kling").delete(asset_id)

    # --- Encrypted Per-User Key Vault, Multi-User & REST/MCP Tokens ---------

    def _require_internal(request: Request) -> None:
        if getattr(request.state, "auth_kind", "") not in {"proxy_key", "dev"}:
            raise VaultError("Internal endpoint requires server authorization", 403, "forbidden")

    def _require_vault_user(request: Request) -> dict[str, Any]:
        user = getattr(request.state, "vault_user", None)
        if not isinstance(user, dict):
            raise VaultError("Benutzerkontext erforderlich", 401, "authentication_required")
        return user

    def _require_admin(request: Request) -> dict[str, Any]:
        user = getattr(request.state, "vault_user", None)
        if isinstance(user, dict):
            if user.get("role") != "admin":
                raise VaultError("Admin-Rechte erforderlich", 403, "forbidden")
            return user
        if getattr(request.state, "auth_kind", "") in {"proxy_key", "dev"}:
            return {"id": "", "username": "system", "role": "admin"}
        raise VaultError("Admin-Rechte erforderlich", 403, "forbidden")

    @app.post("/v1/internal/vault/bootstrap-admin", include_in_schema=False)
    async def vault_bootstrap_admin(request: Request) -> dict[str, Any]:
        _require_internal(request)
        body = await json_body(request)
        user = vault.bootstrap_admin(
            str(body.get("username") or ""), str(body.get("password") or "")
        )
        return {"user": user}

    @app.post("/v1/internal/vault/authenticate", include_in_schema=False)
    async def vault_authenticate(request: Request) -> JSONResponse:
        _require_internal(request)
        body = await json_body(request)
        user = vault.authenticate(
            str(body.get("username") or ""), str(body.get("password") or "")
        )
        if user is None:
            return JSONResponse({"authenticated": False}, status_code=401)
        return JSONResponse({"authenticated": True, "user": user})

    @app.get("/v1/vault/me")
    async def vault_me(request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        return {
            "user": user,
            "vault_key_source": vault.key_source,
            "public_base_url": settings.public_base_url or "",
        }

    @app.post("/v1/vault/me/password")
    async def vault_change_password(request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        body = await json_body(request)
        vault.change_own_password(
            user["id"],
            str(body.get("current_password") or ""),
            str(body.get("new_password") or ""),
        )
        return {"updated": True}

    @app.get("/v1/vault/providers")
    async def vault_list_providers(request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        return {"object": "list", "data": vault.list_user_providers(user["id"])}

    @app.put("/v1/vault/providers/{provider}")
    async def vault_set_provider(provider: str, request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        body = await json_body(request)
        fields = body.get("fields") if isinstance(body.get("fields"), dict) else body
        updated = vault.set_provider_credentials(user["id"], provider, fields)
        await _evict_user_runtime(user["id"])
        return updated

    @app.delete("/v1/vault/providers/{provider}")
    async def vault_delete_provider(provider: str, request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        vault.delete_provider_credentials(user["id"], provider)
        await _evict_user_runtime(user["id"])
        return {"deleted": True, "provider": provider}

    @app.post("/v1/vault/providers/{provider}/test")
    async def vault_test_provider(provider: str, request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        effective = vault.build_effective_settings(user["id"])
        results: list[tuple[str, str | None, bool]] = []
        temp_clients: list[Any] = []
        try:
            if provider == "modelark":
                if not effective.modelark_configured:
                    return {"provider": provider, "status": "disabled", "message": "Kein Key hinterlegt"}
                t_ark = ModelArkClient(effective, ark_transport)
                t_assets = AssetClient(effective, asset_transport)
                temp_clients.extend([t_ark, t_assets])
                if effective.model_management_configured:
                    results = await modelark_check(effective, t_ark, t_assets)()
                else:
                    # Only check ARK_API_KEY when optional BytePlus IAM keys are omitted.
                    try:
                        async with asyncio.timeout(effective.credential_validation_timeout_seconds):
                            await t_ark.validate_api_key()
                        results = [("ark_api_key", None, False)]
                    except ModelArkError as exc:
                        results = [("ark_api_key", f"ARK_API_KEY abgelehnt (HTTP {exc.status_code})", False)]
                    except (TimeoutError, httpx.HTTPError):
                        results = [("ark_api_key", "ModelArk nicht erreichbar", True)]
            elif provider == "google":
                if not effective.google_configured:
                    return {"provider": provider, "status": "disabled", "message": "Kein Key hinterlegt"}
                t_vertex: TokenSource | None = None
                if effective.google_service_account_json:
                    t_vertex = VertexTokenSource(
                        None, service_account_info=json.loads(effective.google_service_account_json)
                    )
                elif effective.vertex_project:
                    t_vertex = vertex_token_source or VertexTokenSource(
                        Path(effective.google_application_credentials)
                        if effective.google_application_credentials
                        else None
                    )
                results = await google_check(effective, google_http, t_vertex)()
            elif provider == "kling":
                if not effective.kling_configured:
                    return {"provider": provider, "status": "disabled", "message": "Kein Key hinterlegt"}
                results = await kling_check(effective, kling_http)()
            elif provider == "alibaba":
                if not effective.alibaba_configured:
                    return {"provider": provider, "status": "disabled", "message": "Kein Key hinterlegt"}
                results = await alibaba_check(
                    effective,
                    alibaba_http,
                    on_models=live_pricing.apply_alibaba_live_models,
                )()
            elif provider == "meta":
                if not effective.meta_configured:
                    return {"provider": provider, "status": "disabled", "message": "Kein Key hinterlegt"}
                results = await meta_check(effective, meta_http)()
            elif provider == "openai":
                if not effective.openai_configured:
                    return {"provider": provider, "status": "disabled", "message": "Kein Key hinterlegt"}
                results = await openai_check(effective, openai_http)()
            elif provider == "fal":
                if not effective.fal_configured:
                    return {"provider": provider, "status": "disabled", "message": "Kein Key hinterlegt"}
                results = await fal_check(effective, fal_http)()
            else:
                raise VaultError(f"Unbekannter Provider '{provider}'", 404, "unknown_provider")
        finally:
            for c in temp_clients:
                with suppress(Exception):
                    await c.close()

        failures = [msg for _, msg, down in results if msg and not down]
        unreachable = [msg for _, msg, down in results if msg and down]
        if failures:
            return {"provider": provider, "status": "invalid", "message": "; ".join(failures)}
        if unreachable:
            return {"provider": provider, "status": "unreachable", "message": "; ".join(unreachable)}
        return {"provider": provider, "status": "valid", "message": "Verbindung erfolgreich (kostenloser Read-only-Check)"}

    @app.get("/v1/vault/tokens")
    async def vault_list_tokens(request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        return {"object": "list", "data": vault.list_tokens(user["id"])}

    @app.post("/v1/vault/tokens")
    async def vault_create_token(request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        body = await json_body(request)
        scopes = body.get("scopes") if isinstance(body.get("scopes"), list) else None
        expires = body.get("expires_in_days")
        return vault.create_token(
            user["id"],
            str(body.get("name") or ""),
            scopes=[str(s) for s in scopes] if scopes is not None else None,
            expires_in_days=int(expires) if expires not in (None, "", 0) else None,
        )

    @app.delete("/v1/vault/tokens/{token_id}")
    async def vault_revoke_token(token_id: str, request: Request) -> dict[str, Any]:
        user = _require_vault_user(request)
        vault.revoke_token(user["id"], token_id)
        return {"revoked": True, "id": token_id}

    @app.get("/v1/vault/users")
    async def vault_list_users(request: Request) -> dict[str, Any]:
        _require_admin(request)
        return {"object": "list", "data": vault.list_users()}

    @app.post("/v1/vault/users")
    async def vault_create_user(request: Request) -> dict[str, Any]:
        _require_admin(request)
        body = await json_body(request)
        return vault.create_user(
            str(body.get("username") or ""),
            str(body.get("password") or ""),
            role=str(body.get("role") or "user"),
            allow_env_fallback=bool(body.get("allow_env_fallback", False)),
        )

    @app.patch("/v1/vault/users/{user_id}")
    async def vault_update_user(user_id: str, request: Request) -> dict[str, Any]:
        _require_admin(request)
        body = await json_body(request)
        updated = vault.update_user(
            user_id,
            role=str(body["role"]) if "role" in body and body["role"] is not None else None,
            active=bool(body["active"]) if "active" in body and body["active"] is not None else None,
            allow_env_fallback=(
                bool(body["allow_env_fallback"])
                if "allow_env_fallback" in body and body["allow_env_fallback"] is not None
                else None
            ),
            password=str(body["password"]) if body.get("password") else None,
        )
        await _evict_user_runtime(user_id)
        return updated

    @app.delete("/v1/vault/users/{user_id}")
    async def vault_delete_user(user_id: str, request: Request) -> dict[str, Any]:
        admin = _require_admin(request)
        if admin.get("id") and admin["id"] == user_id:
            raise VaultError("Du kannst deinen eigenen Admin-Account nicht löschen", 400)
        vault.delete_user(user_id)
        await _evict_user_runtime(user_id)
        return {"deleted": True, "id": user_id}

    @app.get("/v1/vault/settings/routing")
    async def vault_get_routing(request: Request) -> dict[str, Any]:
        uid = getattr(request.state, "user_id", None)
        if uid:
            user = vault.get_user(str(uid))
            if user is None:
                raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")
            return {"auto_gateway_fallback": bool(user.get("auto_gateway_fallback", True))}
        if getattr(request.state, "auth_kind", "public") == "public" and settings.require_proxy_api_key:
            raise VaultError("Authentifizierung erforderlich", 401, "unauthorized")
        return {"auto_gateway_fallback": bool(settings.auto_gateway_fallback)}

    @app.put("/v1/vault/settings/routing")
    async def vault_put_routing(request: Request) -> dict[str, Any]:
        body = await json_body(request)
        if "auto_gateway_fallback" not in body:
            raise VaultError("auto_gateway_fallback ist erforderlich", 400, "invalid_request")
        enabled = bool(body["auto_gateway_fallback"])
        uid = getattr(request.state, "user_id", None)
        if uid:
            updated = vault.set_auto_gateway_fallback(str(uid), enabled)
            await _evict_user_runtime(str(uid))
            return {"auto_gateway_fallback": bool(updated["auto_gateway_fallback"])}
        if getattr(request.state, "auth_kind", "public") == "public" and settings.require_proxy_api_key:
            raise VaultError("Authentifizierung erforderlich", 401, "unauthorized")
        vault.set_system_auto_gateway_fallback(enabled)
        settings.auto_gateway_fallback = enabled
        return {"auto_gateway_fallback": enabled}

    @app.get("/v1/vault/settings/retention")
    async def vault_get_retention(request: Request) -> dict[str, Any]:
        # Readable by any authenticated user or master proxy key so the UI can display effective TTL.
        if getattr(request.state, "auth_kind", "public") == "public" and settings.require_proxy_api_key:
            raise VaultError("Authentifizierung erforderlich", 401, "unauthorized")
        return _retention_payload()

    @app.put("/v1/vault/settings/retention")
    async def vault_put_retention(request: Request) -> dict[str, Any]:
        _require_admin(request)
        body = await json_body(request)
        update_media = "media_retention_hours" in body
        update_reference = "reference_retention_hours" in body
        if not update_media and not update_reference:
            raise VaultError(
                "Bitte mindestens media_retention_hours oder reference_retention_hours angeben",
                400,
            )
        vault.set_retention_overrides(
            media_retention_hours=body.get("media_retention_hours"),
            reference_retention_hours=body.get("reference_retention_hours"),
            update_media=update_media,
            update_reference=update_reference,
        )
        return _apply_retention(recalculate=True)

    # --- Unified & OpenAI-Compatible Image Generation API -------------------

    @app.get("/v1/images")
    async def list_images_route(limit: int = 50) -> dict[str, Any]:
        return {"object": "list", "data": image_service.list_jobs(limit=limit)}

    @app.post("/v1/images")
    async def create_image_route(request: Request) -> dict[str, Any]:
        body = await json_body(request)
        job, _ = await image_service.create_image_job(active_runtime().settings, body)
        return job

    @app.get("/v1/images/{image_id}")
    async def get_image_route(image_id: str) -> dict[str, Any]:
        return image_service.get_job(image_id)

    @app.delete("/v1/images/{image_id}")
    async def delete_image_route(image_id: str) -> dict[str, Any]:
        return image_service.delete_job(image_id)

    @app.get("/v1/images/{image_id}/content")
    async def get_image_content_route(image_id: str, output: int = 0):
        path, mime = image_service.output_path(image_id, output=output)
        return FileResponse(path, media_type=mime)

    @app.post("/v1/images/generations")
    async def openai_images_generations(request: Request) -> dict[str, Any]:
        import base64 as _b64

        body = await json_body(request)
        job, images = await image_service.create_image_job(active_runtime().settings, body)
        return {
            "created": job["created_at"],
            "id": job["id"],
            "data": [
                {
                    "b64_json": _b64.b64encode(raw).decode("ascii"),
                    "mime_type": mime,
                }
                for raw, mime in images
            ],
        }

    @app.post("/v1/images/edits")
    async def openai_images_edits(request: Request) -> dict[str, Any]:
        import base64 as _b64

        content_type = request.headers.get("content-type", "")
        if content_type.startswith("multipart/form-data"):
            form = await request.form()
            body: dict[str, Any] = {}
            refs: list[str] = []
            for key, value in form.multi_items():
                if isinstance(value, StarletteUploadFile):
                    raw = await value.read()
                    mime = value.content_type or "image/png"
                    refs.append(f"data:{mime};base64,{_b64.b64encode(raw).decode('ascii')}")
                else:
                    body[key] = value
            if refs:
                body["reference_urls"] = refs
        else:
            body = await json_body(request)
        job, images = await image_service.create_image_job(active_runtime().settings, body)
        return {
            "created": job["created_at"],
            "id": job["id"],
            "data": [
                {
                    "b64_json": _b64.b64encode(raw).decode("ascii"),
                    "mime_type": mime,
                }
                for raw, mime in images
            ],
        }

    # --- Built-in Streamable HTTP MCP Server (`/mcp`) -----------------------

    async def _mcp_create_image(_req: Request, data: dict[str, Any]) -> dict[str, Any]:
        job, _ = await image_service.create_image_job(active_runtime().settings, data)
        return job

    mcp_handler = MCPHandler(
        prompt_guides=prompt_guides,
        collect_models=lambda _req: collect_models(),
        create_video=lambda _req, data: create_from(normalize_fields(data), None),
        get_video=lambda _req, vid: get_video(vid),
        list_videos=lambda _req, query: combined_list(query),
        delete_video=lambda _req, vid: delete_video(vid),
        create_image=_mcp_create_image,
        list_images=lambda _req, limit: image_service.list_jobs(limit=limit),
    )

    @app.post("/mcp")
    async def mcp_post(request: Request) -> Response:
        return await mcp_handler.handle_post(request)

    @app.get("/mcp")
    async def mcp_get() -> JSONResponse:
        return JSONResponse(
            {
                "name": "modelark-ai-studio",
                "version": __version__,
                "transport": "streamable-http",
                "hint": "Send JSON-RPC 2.0 POST requests with Authorization: Bearer <msk_...>",
            }
        )

    @app.delete("/mcp")
    async def mcp_delete() -> Response:
        return Response(status_code=204)

    for route in app.routes:
        if isinstance(route, APIRoute) and not route.tags:
            route.tags = [_tag_for(route.path)]
    return app
