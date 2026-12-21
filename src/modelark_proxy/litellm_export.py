"""LiteLLM `model_list` export (docs/SPEC.md, section 15).

Apps reach capabilities and prompt guides through LiteLLM's
`GET /v1/model/info`, which returns each deployment's `model_info`, so the
export puts both there. The guide is only linked, not copied: the public
guide route always serves the current text, so a guide change needs no
LiteLLM config change.
"""

from __future__ import annotations

import re
from typing import Any

from .model_prices import ModelPrices
from .prompt_guides import PromptGuides

VENDOR_PREFIXES = ("dreamina-", "bytedance-", "dola-")
DROPPED_TOKENS = {"generate"}


def family_slug(family: str) -> str:
    """`dreamina-seedance-2-0-fast` → `seedance_20_fast` (the existing LiteLLM naming)."""
    name = family.lower()
    for prefix in VENDOR_PREFIXES:
        name = name.removeprefix(prefix)
    parts: list[str] = []
    for token in name.split("-"):
        if token in DROPPED_TOKENS or not token:
            continue
        token = token.replace(".", "")
        if token.isdigit() and parts and parts[-1].isdigit():
            parts[-1] += token
        else:
            parts.append(token)
    return "_".join(parts)


def export_model_list(
    models: list[dict[str, Any]],
    guides: PromptGuides,
    prices: ModelPrices,
    *,
    api_base: str,
    public_base_url: str | None,
    name_template: str = "{family_slug}_api",
    include_routes: bool = False,
) -> dict[str, Any]:
    entries = []
    for model in models:
        capabilities = model.get("capabilities") or {}
        family = capabilities.get("family") or re.sub(r"-\d{4,10}$", "", model["id"])
        guide = guides.for_model(model["id"])
        guide_url = None
        if guide and public_base_url:
            guide_url = f"{public_base_url.rstrip('/')}/v1/prompt-guides/{guide.id}"
        modalities = capabilities.get("modalities") or ["video"]
        mode = (
            "image_generation"
            if "image" in modalities and "video" not in modalities
            else "video_generation"
        )
        routing = model.get("routing") or {}
        entries.append(
            {
                "model_name": name_template.format(
                    family_slug=family_slug(family), model=model["id"]
                ),
                "litellm_params": {
                    "model": f"openai/{model['id']}",
                    "api_base": api_base,
                    "api_key": "os.environ/MODELARK_PROXY_API_KEY",
                    **prices.for_model(model["id"]),
                },
                "model_info": {
                    "mode": mode,
                    "provider": capabilities.get("provider", model.get("owned_by")),
                    "capabilities": capabilities,
                    "prompt_guide_url": guide_url,
                    **(
                        {"routing": routing}
                        if routing
                        else {}
                    ),
                },
            }
        )
        if include_routes and isinstance(routing, dict):
            available = routing.get("available_routes") or []
            routes_map = routing.get("routes") or {}
            for route in available:
                if route == "direct" or route == routing.get("default_route"):
                    continue
                route_caps = (routes_map.get(route) or {}).get("capabilities") or capabilities
                entries.append(
                    {
                        "model_name": name_template.format(
                            family_slug=f"{family_slug(family)}_{route}",
                            model=f"{route}/{model['id']}",
                        ),
                        "litellm_params": {
                            "model": f"openai/{route}/{model['id']}",
                            "api_base": api_base,
                            "api_key": "os.environ/MODELARK_PROXY_API_KEY",
                            **prices.for_model(model["id"]),
                        },
                        "model_info": {
                            "mode": mode,
                            "provider": capabilities.get("provider", model.get("owned_by")),
                            "route": route,
                            "capabilities": route_caps,
                            "prompt_guide_url": guide_url,
                        },
                    }
                )
    return {"model_list": entries}
