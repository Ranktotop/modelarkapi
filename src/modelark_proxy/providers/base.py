"""Provider contract and model routing shared by every video backend."""

from __future__ import annotations

from typing import Any, Protocol

from fastapi import Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

from ..schemas import VideoList, VideoObject

DEFAULT_PROVIDER = "modelark"
# First match wins. Everything without a known prefix belongs to ModelArk, which
# keeps today's Seedance model IDs (and future ModelArk families) routable.
MODEL_PREFIXES: tuple[tuple[str, str], ...] = (
    ("veo-", "google"),
    ("gemini-omni-", "google"),
    ("kling-", "kling"),
    ("happywan", "alibaba"),
    ("muse-video-", "meta"),
)
# Namespaces clients may put in front of a model ID, e.g. LiteLLM's `openai/`.
MODEL_NAMESPACES = ("openai/", "google/", "kling/", "modelark/", "alibaba/", "meta/")
# Configured gateway route identifiers (extensible for e.g. openrouter later).
GATEWAY_ROUTES: tuple[str, ...] = ("fal",)
ROUTE_NAMESPACES: tuple[str, ...] = ("direct", *GATEWAY_ROUTES)


class ProviderUnavailable(LookupError):
    """The model belongs to a provider this proxy has not configured."""


def parse_model_route(model: str) -> tuple[str | None, str]:
    """Split an optional route prefix (`fal/`, `direct/`) from a model ID.

    Handles LiteLLM's outer `openai/` wrapper as well as provider namespaces:
    - `openai/fal/kling-4.5-preview` -> `("fal", "kling-4.5-preview")`
    - `fal/kling-4.5-preview` -> `("fal", "kling-4.5-preview")`
    - `direct/kling-4.5-preview` -> `("direct", "kling-4.5-preview")`
    - `openai/kling-4.5-preview` -> `(None, "kling-4.5-preview")`
    """
    cleaned = model.strip()
    if cleaned.startswith("openai/"):
        cleaned = cleaned[len("openai/") :]
    route: str | None = None
    for candidate in ROUTE_NAMESPACES:
        prefix = f"{candidate}/"
        if cleaned.startswith(prefix):
            route = candidate
            cleaned = cleaned[len(prefix) :]
            break
    for namespace in MODEL_NAMESPACES:
        if cleaned.startswith(namespace):
            cleaned = cleaned[len(namespace) :]
            break
    return route, cleaned


def strip_model_namespace(model: str) -> str:
    _, bare = parse_model_route(model)
    return bare


def provider_name_for(model: str) -> str:
    bare = strip_model_namespace(model)
    for prefix, provider in MODEL_PREFIXES:
        if bare.startswith(prefix):
            return provider
    return DEFAULT_PROVIDER


class VideoProvider(Protocol):
    name: str

    def owns_video(self, video_id: str) -> bool: ...

    async def create_video(
        self, data: dict[str, Any], upload: UploadFile | None
    ) -> VideoObject: ...

    async def list_videos(self, request: Request) -> VideoList: ...

    async def get_video(self, video_id: str) -> VideoObject: ...

    async def delete_video(self, video_id: str) -> VideoObject: ...

    async def stream_output(
        self,
        video_id: str,
        field: str,
        media_type: str,
        output: int = 0,
        variant: str = "video",
    ) -> StreamingResponse | JSONResponse: ...


class VideoGateway(VideoProvider, Protocol):
    def supports_video_model(self, model: str) -> bool: ...

    async def list_models(self) -> list[dict[str, Any]]: ...


class ProviderRegistry:
    def __init__(
        self,
        providers: list[VideoProvider],
        gateways: list[VideoGateway] | None = None,
    ) -> None:
        self.providers = {provider.name: provider for provider in providers}
        self.gateways = {gateway.name: gateway for gateway in (gateways or [])}

    @property
    def all_providers(self) -> dict[str, VideoProvider]:
        return {**self.providers, **self.gateways}

    def for_model(self, model: str, *, route: str | None = None) -> VideoProvider:
        ns_route, bare = parse_model_route(model)
        requested = (route or "").strip().lower() or ns_route
        if requested == "auto":
            requested = None
        direct_name = provider_name_for(bare)

        if requested == "direct":
            provider = self.providers.get(direct_name)
            if provider is None:
                raise ProviderUnavailable(
                    f"Model '{bare}' requested direct route '{direct_name}', "
                    "which is not configured on this proxy"
                )
            return provider

        if requested is not None:
            if requested not in GATEWAY_ROUTES:
                raise ProviderUnavailable(
                    f"Unknown gateway route '{requested}' for model '{bare}'"
                )
            gateway = self.gateways.get(requested)
            if gateway is None:
                raise ProviderUnavailable(
                    f"Model '{bare}' requested gateway '{requested}', "
                    "which is not configured on this proxy"
                )
            if not gateway.supports_video_model(bare):
                raise ProviderUnavailable(
                    f"Gateway '{requested}' does not support model '{bare}'"
                )
            return gateway

        # Default policy: Direct provider always wins; gateways act as fallback.
        direct = self.providers.get(direct_name)
        if direct is not None:
            return direct
        for gateway in self.gateways.values():
            if gateway.supports_video_model(bare):
                return gateway
        raise ProviderUnavailable(
            f"Model '{bare}' needs the '{direct_name}' "
            "provider (or a configured gateway), which is not configured on this proxy"
        )

    def fallback_gateway_for(self, model: str) -> VideoGateway | None:
        _, bare = parse_model_route(model)
        for gateway in self.gateways.values():
            if gateway.supports_video_model(bare):
                return gateway
        return None

    def for_video(self, video_id: str) -> VideoProvider:
        for provider in self.providers.values():
            if provider.owns_video(video_id):
                return provider
        for gateway in self.gateways.values():
            if gateway.owns_video(video_id):
                return gateway
        provider = self.providers.get(DEFAULT_PROVIDER)
        if provider is None:
            raise ProviderUnavailable(f"Video '{video_id}' is not known to this proxy")
        return provider
