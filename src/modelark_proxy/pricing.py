"""Hybrid model pricing catalog with live official-doc sync and safe fallback.

Pricing comes from three layers (highest priority wins per model):
1. `live_api`: structured live pricing returned directly by a provider API
   (currently Alibaba Cloud Model Studio's `GET /api/v1/models`).
2. `live_docs`: machine-readable official Markdown / embedded-Markdown pricing
   pages fetched periodically in the background (Kling, Meta, Google, OpenAI,
   BytePlus) with strict plausibility validation and local JSON caching.
3. `catalog`: curated estimation baselines in `model_prices.yaml`, which also
   keep LiteLLM's flat `prices:` table untouched and act as an immediate,
   always-available fallback if any upstream page changes format or is offline.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

import httpx
import yaml

from .providers import strip_model_namespace

logger = logging.getLogger(__name__)

KLING_VIDEO_PRICING_URL = "https://kling.ai/document-api/pricing/base/video.md"
KLING_IMAGE_PRICING_URL = "https://kling.ai/document-api/pricing/base/image.md"
META_PRICING_URL = "https://dev.meta.ai/docs/pricing-rate-limits.md"
GOOGLE_PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing.md.txt"
OPENAI_PRICING_URL = "https://developers.openai.com/api/docs/pricing.md"
BYTEPLUS_PRICING_URL = "https://docs.byteplus.com/en/docs/ModelArk/model-pricing"
FX_FRANKFURTER_URL = "https://api.frankfurter.dev/v1/latest?base=USD&symbols=EUR"

DEFAULT_EUR_PER_USD = 0.93


def _now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _valid_unit_price(value: float, *, max_value: float = 50.0) -> bool:
    return isinstance(value, int | float) and 0 < float(value) < max_value


def _valid_token_million_price(value: float) -> bool:
    return isinstance(value, int | float) and 0 < float(value) < 500.0


def _first_dollar(cell: str) -> float | None:
    """Extract the first USD amount (e.g. `$0.197`) from a Markdown table cell."""
    match = re.search(r"\$\s*(\d+(?:\.\d+)?)", cell)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return []
    parts = [part.strip() for part in stripped.strip("|").split("|")]
    return parts


# ---------------------------------------------------------------------------
# Pure provider pricing parsers (offline unit-testable)
# ---------------------------------------------------------------------------


def parse_kling_video_pricing_md(markdown: str) -> dict[str, dict[str, Any]]:
    """Parse Kling's official `pricing/base/video.md` Markdown tables."""
    updates: dict[str, dict[str, Any]] = {}

    def ensure(model: str, billing_mode: str = "per_second_matrix") -> dict[str, Any]:
        entry = updates.setdefault(
            model,
            {
                "billing_mode": billing_mode,
                "unit": "request" if billing_mode == "per_request" else "second",
                "rates": {},
            },
        )
        return entry

    model_map = {
        "kling 4.5 preview": "kling-4.5-preview",
        "kling 4.0": "kling-4.0",
        "kling 4.0 flash": "kling-4.0-flash",
        "kling 3.0 turbo": "kling-3.0-turbo",
        "kling 3.0": "kling-3.0",
        "kling 3.0 omni": "kling-3.0-omni",
        "kling o1": "kling-o1",
        "kling 2.6": "kling-2.6",
        "kling 2.5 turbo": "kling-2.5-turbo",
        "multi-element video editing": "kling-multi-elements",
        "avatar": "kling-avatar",
        "lip sync": "kling-lip-sync",
        "audio generation": "kling-video-to-audio",
    }

    for line in markdown.splitlines():
        cols = _split_md_row(line)
        if len(cols) < 7 or cols[0].lower() == "model" or cols[0].startswith("---"):
            continue
        raw_model = cols[0].strip().lower()
        features = cols[1].strip().lower()
        billing_type = cols[2].strip().lower()
        model_id = model_map.get(raw_model)
        if not model_id:
            continue

        divisor = 5.0 if "per 5 seconds" in billing_type else 1.0
        res_cols = {
            "480p": _first_dollar(cols[3]),
            "720p": _first_dollar(cols[4]),
            "1080p": _first_dollar(cols[5]),
            "4k": _first_dollar(cols[6]),
        }

        if model_id == "kling-video-to-audio":
            if "video to audio" in features:
                price = res_cols["720p"]
                if price is not None and _valid_unit_price(price):
                    entry = ensure(model_id, "per_request")
                    entry["request_rate"] = round(price, 6)
                    entry["base_rate"] = round(price, 6)
            continue

        if model_id == "kling-avatar" and "tts" in features:
            continue
        if model_id == "kling-lip-sync" and "face recognition" in features:
            continue
        if "hdr output" in features:
            continue

        entry = ensure(model_id)
        rates: dict[str, float] = entry["rates"]

        suffix = ""
        if model_id == "kling-4.5-preview":
            if "draft to video" in features:
                suffix = ":draft_upgrade"
        elif "motion control" in features:
            suffix = ":motion_control"
        elif "with input video" in features or "with reference video" in features:
            suffix = ":video_input"
        elif "with native audio" in features:
            if "with voice reference" in features:
                continue
            suffix = ":audio"
        elif "no native audio" in features:
            suffix = ":no_audio"

        for res, raw_price in res_cols.items():
            if raw_price is None:
                continue
            per_sec = round(raw_price / divisor, 6)
            if not _valid_unit_price(per_sec):
                continue
            if suffix:
                rates[f"{res}{suffix}"] = per_sec
            if suffix in {"", ":no_audio"} or res not in rates:
                rates.setdefault(res, per_sec)

    # Set sensible base_rate + default rate per parsed model
    cleaned: dict[str, dict[str, Any]] = {}
    for model_id, entry in updates.items():
        if entry["billing_mode"] == "per_request":
            if "request_rate" in entry:
                entry.pop("rates", None)
                entry["source_url"] = "https://kling.ai/document-api/pricing/base/video"
                cleaned[model_id] = entry
            continue
        rates = entry.get("rates") or {}
        if not rates:
            continue
        default_rate = (
            rates.get("1080p")
            if model_id == "kling-4.5-preview"
            else (rates.get("720p:no_audio") or rates.get("720p") or next(iter(rates.values())))
        )
        if default_rate is None:
            continue
        rates["default"] = default_rate
        entry["base_rate"] = default_rate
        entry["source_url"] = "https://kling.ai/document-api/pricing/base/video"
        cleaned[model_id] = entry
    return cleaned


def parse_kling_image_pricing_md(markdown: str) -> dict[str, dict[str, Any]]:
    """Parse Kling's official `pricing/base/image.md` Markdown tables."""
    updates: dict[str, dict[str, Any]] = {}
    model_map = {
        "kling image 3.0": "kling-image-v3",
        "kling image 3.0 omni": "kling-image-v3-omni",
        "kling image o1": "kling-image-o1",
    }
    for line in markdown.splitlines():
        cols = _split_md_row(line)
        if len(cols) < 7 or cols[0].lower() == "model" or cols[0].startswith("---"):
            continue
        model_id = model_map.get(cols[0].strip().lower())
        if not model_id:
            continue
        res_cell = cols[5].lower()
        price = _first_dollar(cols[6])
        if price is None or not _valid_unit_price(price):
            continue
        entry = updates.setdefault(
            model_id,
            {
                "billing_mode": "per_image_matrix",
                "unit": "image",
                "image_rates": {},
                "source_url": "https://kling.ai/document-api/pricing/base/image",
            },
        )
        for tier in ("1k", "2k", "4k", "8k"):
            if tier in res_cell:
                entry["image_rates"][tier] = round(price, 6)
        entry["image_rates"].setdefault("default", round(price, 6))
        entry["base_rate"] = entry["image_rates"].get("1k") or entry["image_rates"]["default"]
    return updates


def parse_meta_pricing_md(markdown: str) -> dict[str, dict[str, Any]]:
    """Parse Meta Model API's official `pricing-rate-limits.md`."""
    updates: dict[str, dict[str, Any]] = {}

    # Muse Video section
    video_section = re.search(
        r"###\s+Muse Video\b(.*?)(?=\n###\s|\n##\s|\Z)", markdown, re.S | re.I
    )
    if video_section:
        out_rate = None
        in_rate = None
        for line in video_section.group(1).splitlines():
            cols = _split_md_row(line)
            if len(cols) < 2:
                continue
            label = cols[0].lower()
            price = _first_dollar(cols[1])
            if price is None or not _valid_unit_price(price):
                continue
            if "generated video" in label:
                out_rate = round(price, 6)
            elif "input video" in label:
                in_rate = round(price, 6)
        if out_rate is not None:
            updates["muse-video-2.0"] = {
                "billing_mode": "video_io_seconds",
                "unit": "second",
                "base_rate": out_rate,
                "base_label": "720p",
                "video_input_billing": "separate_io",
                "output_rates": {"720p": out_rate, "default": out_rate},
                "input_video_rates": {
                    "720p": in_rate if in_rate is not None else out_rate,
                    "default": in_rate if in_rate is not None else out_rate,
                },
                "source_url": "https://dev.meta.ai/docs/pricing-rate-limits",
            }

    # Muse Image section
    image_section = re.search(
        r"###\s+Muse Image\b(.*?)(?=\n###\s|\n##\s|\Z)", markdown, re.S | re.I
    )
    if image_section:
        for line in image_section.group(1).splitlines():
            cols = _split_md_row(line)
            if len(cols) < 3:
                continue
            if "muse-image-2.0" in cols[0].lower():
                price = _first_dollar(cols[2])
                if price is not None and _valid_unit_price(price):
                    updates["muse-image-2.0"] = {
                        "billing_mode": "per_image_matrix",
                        "unit": "image",
                        "base_rate": round(price, 6),
                        "image_rates": {"default": round(price, 6)},
                        "source_url": "https://dev.meta.ai/docs/pricing-rate-limits",
                    }
    return updates


def parse_google_pricing_md(markdown: str) -> dict[str, dict[str, Any]]:
    """Parse Google Gemini API's official `pricing.md.txt` for Omni & Image models."""
    updates: dict[str, dict[str, Any]] = {}

    sections = re.split(r"(?=^##\s+)", markdown, flags=re.M)
    for section in sections:
        header_line = section.splitlines()[0] if section.splitlines() else ""
        # Standard section only (before Batch table)
        standard_part = section.split("\nBatch\n", 1)[0]

        # Gemini Omni video models
        omni_match = re.search(r"\{#(gemini-omni-[a-z0-9.\-]+)\}", header_line, re.I)
        if omni_match:
            model_id = omni_match.group(1).lower()
            rates: dict[str, float] = {}
            # e.g. "approximately $0.07 per second ... $0.023/s for 360p ... $0.104/s for 1080p ... $0.209/s for 4K"
            m720 = re.search(r"approximately\s+\$(\d+(?:\.\d+)?)\s+per\s+second", standard_part, re.I)
            if m720 and _valid_unit_price(float(m720.group(1))):
                rates["720p"] = float(m720.group(1))
            for res_pat, key in (
                (r"\$(\d+(?:\.\d+)?)/s\s+for\s+360p", "360p"),
                (r"\$(\d+(?:\.\d+)?)/s\s+for\s+480p", "480p"),
                (r"\$(\d+(?:\.\d+)?)/s\s+for\s+720p", "720p"),
                (r"\$(\d+(?:\.\d+)?)/s\s+for\s+1080p", "1080p"),
                (r"\$(\d+(?:\.\d+)?)/s\s+for\s+4K", "4k"),
            ):
                m = re.search(res_pat, standard_part, re.I)
                if m and _valid_unit_price(float(m.group(1))):
                    rates[key] = float(m.group(1))
            if rates:
                base = rates.get("720p") or next(iter(rates.values()))
                rates["default"] = base
                for target_id in (model_id, "gemini-omni-1.1-flash", "gemini-omni-flash"):
                    if target_id == model_id or model_id == "gemini-omni-1.2-flash":
                        updates.setdefault(
                            target_id,
                            {
                                "billing_mode": "per_second_matrix",
                                "unit": "second",
                                "base_rate": base,
                                "base_label": "720p",
                                "rates": dict(rates),
                                "source_url": "https://ai.google.dev/gemini-api/docs/pricing",
                            },
                        )
            continue

        # Image models (Nano Banana 3, 2.1, Gemini 3 Pro Image, Gemini 3.1 Flash Lite Image)
        img_match = re.search(
            r"\{#(gemini-(?:nano-banana-[a-z0-9.\-]+|3-pro-image|3\.1-flash-lite-image))\}",
            header_line,
            re.I,
        )
        if img_match:
            model_id = img_match.group(1).lower()
            image_rates: dict[str, float] = {}
            for tier_match in re.finditer(
                r"\$(\d+(?:\.\d+)?)\s+per\s+((?:1K|2K|4K|8K)(?:/(?:1K|2K|4K|8K))?)\s+(?:resolution\s+)?image",
                standard_part,
                re.I,
            ):
                val = float(tier_match.group(1))
                if not _valid_unit_price(val):
                    continue
                for tier in tier_match.group(2).lower().split("/"):
                    image_rates[tier] = val
            if image_rates:
                base = image_rates.get("1k") or image_rates.get("2k") or next(iter(image_rates.values()))
                image_rates["default"] = base
                entry: dict[str, Any] = {
                    "billing_mode": "per_image_matrix",
                    "unit": "image",
                    "base_rate": base,
                    "base_label": "1K",
                    "image_rates": image_rates,
                    "source_url": "https://ai.google.dev/gemini-api/docs/pricing",
                }
                # Check explicit input image cost (e.g. "$0.0011 per image" or input $/1M tokens)
                in_img = re.search(
                    r"Input price.*?equivalent to\s+\$(\d+(?:\.\d+)?)\s+per\s+image",
                    standard_part,
                    re.S | re.I,
                )
                if in_img and _valid_unit_price(float(in_img.group(1))):
                    entry["input_image_rate"] = float(in_img.group(1))
                else:
                    in_tok = re.search(
                        r"Input price.*?\$(\d+(?:\.\d+)?)\s*\(text\s*/\s*image",
                        standard_part,
                        re.S | re.I,
                    )
                    if in_tok and _valid_token_million_price(float(in_tok.group(1))):
                        # ~560 tokens per input image on Gemini image models
                        entry["input_image_rate"] = round(float(in_tok.group(1)) * 560 / 1_000_000, 6)
                updates[model_id] = entry

    return updates


def parse_openai_pricing_md(markdown: str) -> dict[str, dict[str, Any]]:
    """Parse OpenAI's official `developers.openai.com/api/docs/pricing.md` for GPT Image 2.6 token rates."""
    updates: dict[str, dict[str, Any]] = {}
    # Only take the first occurrence (Standard tier, before Batch tier)
    for line in markdown.splitlines():
        cols = _split_md_row(line)
        if len(cols) < 4:
            continue
        model_id = cols[0].strip().lower()
        modality = cols[1].strip().lower()
        if model_id not in {"gpt-image-2.6-sunburst", "gpt-image-2.6-flare"} or modality != "image":
            continue
        if model_id in updates:
            continue
        input_per_m = _first_dollar(cols[2])
        output_per_m = _first_dollar(cols[3])
        if (
            input_per_m is not None
            and output_per_m is not None
            and _valid_token_million_price(input_per_m)
            and _valid_token_million_price(output_per_m)
        ):
            updates[model_id] = {
                "token_input_image_rate_per_1m": input_per_m,
                "token_output_rate_per_1m": output_per_m,
                "source_url": "https://developers.openai.com/api/docs/pricing",
            }
    return updates


def parse_byteplus_pricing_html(html: str) -> dict[str, dict[str, Any]]:
    """Parse BytePlus ModelArk embedded `MDContent` pricing tables for Seedance & Seedream."""
    match = re.search(r'"MDContent":"((?:\\.|[^"\\])*)"', html)
    if not match:
        return {}
    try:
        markdown = json.loads('"' + match.group(1) + '"')
    except json.JSONDecodeError:
        return {}

    updates: dict[str, dict[str, Any]] = {}
    in_with_video = False
    seedance_prefixes = (
        "dreamina-seedance-2-6-flash",
        "dreamina-seedance-2-6",
        "dreamina-seedance-2-5-flash",
        "dreamina-seedance-2-5",
        "dreamina-seedance-2-0-mini",
        "dreamina-seedance-2-0-fast",
        "dreamina-seedance-2-0",
        "seedance-1-0-pro-fast",
        "seedance-1-0-pro",
    )

    for line in markdown.splitlines():
        lower = line.lower()
        if "**input with video**" in lower:
            in_with_video = True
            continue
        if "**input without video**" in lower or "### billing rules" in lower:
            in_with_video = False
            continue

        cols = _split_md_row(line)
        if len(cols) >= 5:
            raw_id = cols[0].replace("\\-", "-").replace("`", "").strip().lower()
            matched_prefix = next((p for p in seedance_prefixes if raw_id.startswith(p)), None)
            if matched_prefix:
                res_vals = {
                    "480p": _first_dollar(cols[1]),
                    "720p": _first_dollar(cols[2]),
                    "1080p": _first_dollar(cols[3]),
                    "4k": _first_dollar(cols[4]),
                }
                valid_vals = {
                    k: v
                    for k, v in res_vals.items()
                    if v is not None and _valid_token_million_price(v)
                }
                if valid_vals:
                    entry = updates.setdefault(
                        matched_prefix,
                        {
                            "billing_mode": "video_tokens",
                            "unit": "second",
                            "fps": 24,
                            "video_input_billing": (
                                "none" if matched_prefix.startswith("seedance-1-0") else "included_in_tokens"
                            ),
                            "token_rates_per_1m": {},
                            "token_rates_per_1m_with_video": {},
                            "source_url": BYTEPLUS_PRICING_URL,
                        },
                    )
                    bucket = "token_rates_per_1m_with_video" if in_with_video else "token_rates_per_1m"
                    entry[bucket].update(valid_vals)
                    # Derive 720p 16:9 24fps per-second base_rate for ModelPicker chip
                    rate_720 = entry["token_rates_per_1m"].get("720p")
                    if rate_720 is not None:
                        tokens_per_sec = (1280 * 720 * 24) / 1024
                        entry["base_rate"] = round(tokens_per_sec * rate_720 / 1_000_000, 4)
                        entry["base_label"] = "720p"
                    continue

        # Seedream image pricing rows: |`dola-seedream-5-5-261028` |$0.008 |...
        if len(cols) >= 3 and "seedream" in lower:
            raw_id = cols[0].replace("\\-", "-").replace("`", "").strip().lower()
            seedream_prefix = next(
                (
                    p
                    for p in (
                        "dola-seedream-5-5",
                        "dola-seedream-5-0-pro",
                        "dola-seedream-5-0-flash",
                        "seedream-5-0-lite",
                        "seedream-4-5",
                    )
                    if raw_id.startswith(p)
                ),
                None,
            )
            if not seedream_prefix:
                continue
            in_cell = cols[1]
            out_cell = cols[2]
            out_dollars = [
                float(m)
                for m in re.findall(r"\$\s*(\d+(?:\.\d+)?)", out_cell)
                if _valid_unit_price(float(m))
            ]
            if not out_dollars:
                continue
            entry = {
                "billing_mode": "per_image_matrix",
                "unit": "image",
                "image_rates": {},
                "source_url": BYTEPLUS_PRICING_URL,
            }
            if seedream_prefix == "dola-seedream-5-5" and len(out_dollars) >= 3:
                entry["image_rates"] = {
                    "1k": out_dollars[0],
                    "2k": out_dollars[1],
                    "4k": out_dollars[2],
                    "default": out_dollars[1],
                }
                entry["base_rate"] = out_dollars[1]
                entry["base_label"] = "2K"
            elif seedream_prefix == "dola-seedream-5-0-pro" and len(out_dollars) >= 2:
                entry["image_rates"] = {
                    "1k": out_dollars[0],
                    "2k": out_dollars[1],
                    "4k": out_dollars[1],
                    "default": out_dollars[0],
                }
                entry["base_rate"] = out_dollars[0]
                entry["base_label"] = "1K"
                entry["free_input_images"] = 1
            else:
                entry["image_rates"] = {"default": out_dollars[0]}
                entry["base_rate"] = out_dollars[0]

            in_price = _first_dollar(in_cell)
            if in_price is not None and _valid_unit_price(in_price):
                entry["input_image_rate"] = in_price
            updates[seedream_prefix] = entry

    return updates


def parse_alibaba_models_pricing(payload: Any) -> dict[str, dict[str, Any]]:
    """Extract live USD/s input & output rates from Alibaba's `GET /api/v1/models` response."""
    if not isinstance(payload, dict):
        return {}
    output = payload.get("output")
    models = output.get("models") if isinstance(output, dict) else payload.get("data")
    if not isinstance(models, list):
        return {}

    updates: dict[str, dict[str, Any]] = {}
    for item in models:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("model") or item.get("id") or "").strip().lower()
        if not model_id:
            continue
        # Search recursively for pricing dicts/lists containing resolution + input/output USD prices
        output_rates: dict[str, float] = {}
        input_rates: dict[str, float] = {}

        def walk(node: Any) -> None:
            if isinstance(node, list):
                for child in node:
                    walk(child)
                return
            if not isinstance(node, dict):
                return
            res_raw = str(
                node.get("resolution")
                or node.get("spec")
                or node.get("tier")
                or node.get("name")
                or ""
            ).lower()
            res_match = re.search(r"(480p|720p|1080p|4k)", res_raw)
            if res_match:
                res_key = res_match.group(1)
                for out_k in (
                    "output_price",
                    "output_unit_price",
                    "video_output_price",
                    "price",
                    "unit_price",
                ):
                    raw_val = node.get(out_k)
                    if isinstance(raw_val, int | float | str):
                        try:
                            val = float(raw_val)
                            if _valid_unit_price(val):
                                output_rates.setdefault(res_key, round(val, 6))
                                break
                        except ValueError:
                            pass
                for in_k in ("input_price", "input_unit_price", "video_input_price"):
                    raw_val = node.get(in_k)
                    if isinstance(raw_val, int | float | str):
                        try:
                            val = float(raw_val)
                            if _valid_unit_price(val):
                                input_rates.setdefault(res_key, round(val, 6))
                                break
                        except ValueError:
                            pass
            for v in node.values():
                if isinstance(v, dict | list):
                    walk(v)

        walk(item)
        if output_rates:
            base = output_rates.get("720p") or next(iter(output_rates.values()))
            updates[model_id] = {
                "billing_mode": "video_io_seconds",
                "unit": "second",
                "base_rate": base,
                "base_label": "720p",
                "video_input_billing": "separate_io",
                "output_rates": output_rates,
                "input_video_rates": input_rates or dict(output_rates),
                "source_url": "https://modelstudio.console.alibabacloud.com/",
            }
    return updates


# ---------------------------------------------------------------------------
# LivePricingStore
# ---------------------------------------------------------------------------


def _merge_entry(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    # Special handling for OpenAI token-rate scaling when live doc updates token $/1M
    if (
        "token_output_rate_per_1m" in override
        and "image_rates" in merged
        and "token_output_rate_per_1m" in merged
        and merged["token_output_rate_per_1m"] > 0
    ):
        old_out = float(merged["token_output_rate_per_1m"])
        new_out = float(override["token_output_rate_per_1m"])
        ratio = new_out / old_out
        if 0.1 <= ratio <= 10.0:
            merged["image_rates"] = {
                k: round(float(v) * ratio, 5) for k, v in merged["image_rates"].items()
            }
            if "base_rate" in merged:
                merged["base_rate"] = round(float(merged["base_rate"]) * ratio, 5)
        merged["token_output_rate_per_1m"] = new_out
    if (
        "token_input_image_rate_per_1m" in override
        and "input_image_rate" in merged
        and "token_input_image_rate_per_1m" in merged
        and merged["token_input_image_rate_per_1m"] > 0
    ):
        old_in = float(merged["token_input_image_rate_per_1m"])
        new_in = float(override["token_input_image_rate_per_1m"])
        ratio = new_in / old_in
        if 0.1 <= ratio <= 10.0:
            merged["input_image_rate"] = round(float(merged["input_image_rate"]) * ratio, 5)
        merged["token_input_image_rate_per_1m"] = new_in

    for key, val in override.items():
        if key in {"token_output_rate_per_1m", "token_input_image_rate_per_1m"} and "image_rates" in merged:
            continue
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **val}
        else:
            merged[key] = deepcopy(val)
    return merged


class LivePricingStore:
    """Thread-safe pricing catalog combining `model_prices.yaml`, live doc sync, and live APIs."""

    def __init__(
        self,
        prices_path: Path,
        *,
        cache_path: Path | None = None,
    ) -> None:
        self.prices_path = prices_path
        self.cache_path = cache_path
        self._lock = RLock()
        self._catalog: dict[str, dict[str, Any]] = {}
        self._live_docs: dict[str, dict[str, Any]] = {}
        self._live_api: dict[str, dict[str, Any]] = {}
        self._fx: dict[str, Any] = {
            "base": "USD",
            "target": "EUR",
            "rate": DEFAULT_EUR_PER_USD,
            "source": "fallback",
            "updated_at": None,
        }
        self._last_sync_at: str | None = None
        self._sync_status: dict[str, dict[str, Any]] = {}
        self._load_catalog()
        self._load_cache()

    def _load_catalog(self) -> None:
        if not self.prices_path.is_file():
            return
        raw = yaml.safe_load(self.prices_path.read_text(encoding="utf-8")) or {}
        for entry in raw.get("estimates") or []:
            model = str(entry.get("model") or "").strip()
            if not model:
                continue
            item = {k: v for k, v in entry.items() if k != "model"}
            item.setdefault("currency", "USD")
            item["source"] = "catalog"
            item["updated_at"] = None
            self._catalog[model] = item

        # Fallback: include models present only in LiteLLM `prices:` section
        for entry in raw.get("prices") or []:
            model = str(entry.get("model") or "").strip()
            if not model or model in self._catalog:
                continue
            if "output_cost_per_second" in entry:
                rate = float(entry["output_cost_per_second"])
                self._catalog[model] = {
                    "unit": "second",
                    "billing_mode": "per_second_matrix",
                    "currency": "USD",
                    "base_rate": rate,
                    "rates": {"default": rate},
                    "source": "catalog",
                    "updated_at": None,
                }
            elif "output_cost_per_image" in entry:
                rate = float(entry["output_cost_per_image"])
                self._catalog[model] = {
                    "unit": "image",
                    "billing_mode": "per_image_matrix",
                    "currency": "USD",
                    "base_rate": rate,
                    "image_rates": {"default": rate},
                    "source": "catalog",
                    "updated_at": None,
                }

    def _load_cache(self) -> None:
        if not self.cache_path or not self.cache_path.is_file():
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Ignoring corrupt pricing cache %s: %s", self.cache_path, exc)
            return
        if not isinstance(data, dict):
            return
        with self._lock:
            if isinstance(data.get("live_docs"), dict):
                self._live_docs = data["live_docs"]
            if isinstance(data.get("live_api"), dict):
                self._live_api = data["live_api"]
            if isinstance(data.get("fx"), dict) and _valid_unit_price(
                float(data["fx"].get("rate", 0)), max_value=10.0
            ):
                self._fx = data["fx"]
            if isinstance(data.get("last_sync_at"), str):
                self._last_sync_at = data["last_sync_at"]
            if isinstance(data.get("sync_status"), dict):
                self._sync_status = data["sync_status"]

    def _save_cache(self) -> None:
        if not self.cache_path:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                payload = {
                    "live_docs": self._live_docs,
                    "live_api": self._live_api,
                    "fx": self._fx,
                    "last_sync_at": self._last_sync_at,
                    "sync_status": self._sync_status,
                }
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(self.cache_path)
        except Exception as exc:
            logger.warning("Failed to persist pricing cache %s: %s", self.cache_path, exc)

    def apply_alibaba_live_models(self, payload: Any) -> int:
        """Ingest live USD/s pricing from Alibaba Cloud's `GET /api/v1/models` response."""
        parsed = parse_alibaba_models_pricing(payload)
        if not parsed:
            return 0
        now = _now_iso()
        with self._lock:
            for model_id, entry in parsed.items():
                entry["source"] = "live_api"
                entry["updated_at"] = now
                self._live_api[model_id] = entry
            self._sync_status["alibaba"] = {
                "status": "ok",
                "source": "live_api",
                "models": len(parsed),
                "updated_at": now,
            }
        self._save_cache()
        return len(parsed)

    def for_model(self, model: str) -> dict[str, Any] | None:
        bare = strip_model_namespace(model).lower()
        with self._lock:
            all_prefixes = set(self._catalog) | set(self._live_docs) | set(self._live_api)
            matches = [prefix for prefix in all_prefixes if bare.startswith(prefix.lower())]
            if not matches:
                return None
            prefix = max(matches, key=len)
            # Match original key case across layers
            base = self._catalog.get(prefix, {})
            doc_ov = self._live_docs.get(prefix)
            api_ov = self._live_api.get(prefix)

            result = deepcopy(base)
            if doc_ov:
                result = _merge_entry(result, doc_ov) if result else deepcopy(doc_ov)
                result["source"] = "live_docs"
                result["updated_at"] = doc_ov.get("updated_at")
            if api_ov:
                result = _merge_entry(result, api_ov) if result else deepcopy(api_ov)
                result["source"] = "live_api"
                result["updated_at"] = api_ov.get("updated_at")

            result.setdefault("currency", "USD")
            result.setdefault("source", "catalog")
            result["matched_prefix"] = prefix
            return result

    def fx_info(self) -> dict[str, Any]:
        with self._lock:
            return deepcopy(self._fx)

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "fx": deepcopy(self._fx),
                "last_sync_at": self._last_sync_at,
                "sources": deepcopy(self._sync_status),
                "catalog_models": len(self._catalog),
                "live_docs_models": len(self._live_docs),
                "live_api_models": len(self._live_api),
            }

    async def refresh_all(self, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
        """Refresh official Markdown pricing docs + ECB EUR/USD rate concurrently."""
        own_client = client is None
        http = client or httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": "ModelArkStudio/1.0 (pricing-sync)"},
        )
        now = _now_iso()

        async def fetch_text(url: str) -> str:
            resp = await http.get(url)
            resp.raise_for_status()
            return resp.text

        async def sync_kling() -> tuple[str, dict[str, dict[str, Any]]]:
            v_md, i_md = await asyncio.gather(
                fetch_text(KLING_VIDEO_PRICING_URL),
                fetch_text(KLING_IMAGE_PRICING_URL),
            )
            merged = {**parse_kling_video_pricing_md(v_md), **parse_kling_image_pricing_md(i_md)}
            return "kling", merged

        async def sync_meta() -> tuple[str, dict[str, dict[str, Any]]]:
            return "meta", parse_meta_pricing_md(await fetch_text(META_PRICING_URL))

        async def sync_google() -> tuple[str, dict[str, dict[str, Any]]]:
            return "google", parse_google_pricing_md(await fetch_text(GOOGLE_PRICING_URL))

        async def sync_openai() -> tuple[str, dict[str, dict[str, Any]]]:
            return "openai", parse_openai_pricing_md(await fetch_text(OPENAI_PRICING_URL))

        async def sync_byteplus() -> tuple[str, dict[str, dict[str, Any]]]:
            return "modelark", parse_byteplus_pricing_html(await fetch_text(BYTEPLUS_PRICING_URL))

        async def sync_fx() -> dict[str, Any] | None:
            resp = await http.get(FX_FRANKFURTER_URL)
            resp.raise_for_status()
            body = resp.json()
            rate = float((body.get("rates") or {}).get("EUR", 0))
            if 0.3 < rate < 3.0:
                return {
                    "base": "USD",
                    "target": "EUR",
                    "rate": round(rate, 5),
                    "date": body.get("date"),
                    "source": "live_ecb",
                    "updated_at": now,
                }
            return None

        try:
            tasks = [
                sync_kling(),
                sync_meta(),
                sync_google(),
                sync_openai(),
                sync_byteplus(),
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            fx_res = await asyncio.gather(sync_fx(), return_exceptions=True)
        finally:
            if own_client:
                await http.aclose()

        provider_names = ("kling", "meta", "google", "openai", "modelark")
        with self._lock:
            for name, res in zip(provider_names, results, strict=True):
                if isinstance(res, Exception):
                    logger.warning("Live pricing sync for %s failed: %s", name, res)
                    self._sync_status[name] = {
                        "status": "fallback",
                        "error": f"{type(res).__name__}: {res}",
                        "updated_at": now,
                    }
                    continue
                _, parsed = res
                if not parsed:
                    logger.warning("Live pricing sync for %s returned 0 parsed models", name)
                    self._sync_status[name] = {
                        "status": "fallback",
                        "models": 0,
                        "updated_at": now,
                    }
                    continue
                for model_id, entry in parsed.items():
                    entry["source"] = "live_docs"
                    entry["updated_at"] = now
                    self._live_docs[model_id] = entry
                self._sync_status[name] = {
                    "status": "ok",
                    "source": "live_docs",
                    "models": len(parsed),
                    "updated_at": now,
                }

            fx_val = fx_res[0]
            if isinstance(fx_val, dict):
                self._fx = fx_val
            elif isinstance(fx_val, Exception):
                logger.warning("Live ECB FX rate fetch failed: %s", fx_val)

            self._last_sync_at = now

        self._save_cache()
        return self.summary()
