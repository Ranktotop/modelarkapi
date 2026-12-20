from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings
from modelark_proxy.pricing import (
    LivePricingStore,
    parse_alibaba_models_pricing,
    parse_byteplus_pricing_html,
    parse_google_pricing_md,
    parse_kling_image_pricing_md,
    parse_kling_video_pricing_md,
    parse_meta_pricing_md,
    parse_openai_pricing_md,
)

REPO_PRICES = Path(__file__).resolve().parents[1] / "model_prices.yaml"


def test_catalog_covers_all_six_providers(tmp_path: Path):
    store = LivePricingStore(REPO_PRICES, cache_path=tmp_path / "cache.json")
    expected = {
        "dreamina-seedance-2-5-260628": "video_tokens",
        "dola-seedream-5-5-261028": "per_image_matrix",
        "veo-3.1-generate-001": "per_second_matrix",
        "gemini-omni-1.2-flash": "per_second_matrix",
        "gemini-nano-banana-3": "per_image_matrix",
        "kling-4.5-preview": "per_second_matrix",
        "kling-3.0-omni": "per_second_matrix",
        "kling-effects": "per_request",
        "kling-image-v3-omni": "per_image_matrix",
        "happywan": "video_io_seconds",
        "happywan-prime": "video_io_seconds",
        "muse-video-2.0": "video_io_seconds",
        "muse-image-2.0": "per_image_matrix",
        "gpt-image-2.6-sunburst": "per_image_matrix",
        "gpt-image-2.6-flare": "per_image_matrix",
    }
    for model_id, billing_mode in expected.items():
        pricing = store.for_model(model_id)
        assert pricing is not None, f"Missing pricing for {model_id}"
        assert pricing["billing_mode"] == billing_mode
        assert pricing["base_rate"] > 0
        assert pricing["source"] == "catalog"


def test_parse_kling_video_and_image_markdown():
    video_md = """
| Model | Features | Billing Type | Price (480p) | Price (720p) | Price (1080p) | Price (4K) |
| --- | --- | --- | --- | --- | --- | --- |
| Kling 4.5 Preview | No Input Video | Per second | 0.31 Units ($0.049) /s | - | 1.25 Units ($0.197) /s | - |
| Kling 4.5 Preview | Draft to Video | Per second | - | - | 1.25 Units ($0.197) /s | - |
| Kling 3.0 | No Native Audio | Per second | - | 0.6 Units ($0.084) /s | 0.8 Units ($0.112) /s | 3.0 Units ($0.42) /s |
| Kling 3.0 | With Native Audio | Per second | - | 0.9 Units ($0.126) /s | 1.2 Units ($0.168) /s | 3.0 Units ($0.42) /s |
| Kling 3.0 Omni | With Reference Video Input x No Native Audio | Per second | - | 0.9 Units ($0.126) /s | 1.2 Units ($0.168) /s | - |
| Lip Sync | Lip Sync | Per 5 seconds | - | 0.5 Units ($0.07) /5s | - | - |
| Audio Generation | Video to Audio | Per request | - | 0.25 Units ($0.035) /call | - | - |
"""
    parsed = parse_kling_video_pricing_md(video_md)
    assert parsed["kling-4.5-preview"]["rates"]["480p"] == 0.049
    assert parsed["kling-4.5-preview"]["rates"]["1080p:draft_upgrade"] == 0.197
    assert parsed["kling-3.0"]["rates"]["720p:no_audio"] == 0.084
    assert parsed["kling-3.0"]["rates"]["1080p:audio"] == 0.168
    assert parsed["kling-3.0-omni"]["rates"]["720p:video_input"] == 0.126
    assert parsed["kling-lip-sync"]["rates"]["720p"] == 0.014
    assert parsed["kling-video-to-audio"]["request_rate"] == 0.035

    image_md = """
| Model | Features | Formula | Input | Len | Resolution | Output |
| --- | --- | --- | --- | --- | --- | --- |
| Kling Image 3.0 Omni | Text-to-Image | flat | - | - | 1K、2K | 8 Units ($0.028) / image |
| Kling Image 3.0 Omni | Text-to-Image | flat | - | - | 4K | 16 Units ($0.056) / image |
"""
    img_parsed = parse_kling_image_pricing_md(image_md)
    assert img_parsed["kling-image-v3-omni"]["image_rates"]["1k"] == 0.028
    assert img_parsed["kling-image-v3-omni"]["image_rates"]["2k"] == 0.028
    assert img_parsed["kling-image-v3-omni"]["image_rates"]["4k"] == 0.056


def test_parse_meta_google_openai_byteplus_and_alibaba():
    meta_md = """
### Muse Image
| Model | Usage | Price |
| --- | --- | --- |
| `muse-image-2.0` | Generated image | $0.01 per image |

### Muse Video
| Usage | Price |
| --- | --- |
| Generated video | $0.08 per second |
| Input video | $0.08 per second |
"""
    meta = parse_meta_pricing_md(meta_md)
    assert meta["muse-video-2.0"]["output_rates"]["720p"] == 0.08
    assert meta["muse-video-2.0"]["input_video_rates"]["720p"] == 0.08
    assert meta["muse-image-2.0"]["image_rates"]["default"] == 0.01

    google_md = """
## Gemini Omni 1.2 Flash {#gemini-omni-1.2-flash}
approximately $0.07 per second ($0.023/s for 360p; $0.104/s for 1080p; $0.209/s for 4K).

## Gemini Nano Banana 3 {#gemini-nano-banana-3}
Standard
Input price: $1.50 (text/image/video)
Output price: Equivalent to $0.0336 per 1K image, $0.0504 per 2K image, $0.113 per 4K image, and $0.3402 per 8K image.

## Gemini 3 Pro Image {#gemini-3-pro-image}
Standard
Input price: $2.00 (text/image), equivalent to $0.0011 per image*
Output price: Equivalent to $0.134 per 1K/2K image and $0.24 per 4K image
"""
    google = parse_google_pricing_md(google_md)
    assert google["gemini-omni-1.2-flash"]["rates"]["1080p"] == 0.104
    assert google["gemini-omni-1.2-flash"]["rates"]["4k"] == 0.209
    assert google["gemini-nano-banana-3"]["image_rates"]["4k"] == 0.113
    assert google["gemini-nano-banana-3"]["image_rates"]["8k"] == 0.3402
    assert google["gemini-3-pro-image"]["image_rates"]["2k"] == 0.134
    assert google["gemini-3-pro-image"]["input_image_rate"] == 0.0011

    openai_md = """
| gpt-image-2.6-sunburst | Image | $16.00 | $60.00 | $4.00 |
| gpt-image-2.6-flare | Image | $8.00 | $30.00 | $2.00 |
"""
    oai = parse_openai_pricing_md(openai_md)
    assert oai["gpt-image-2.6-sunburst"]["token_output_rate_per_1m"] == 60.0
    assert oai["gpt-image-2.6-sunburst"]["token_input_image_rate_per_1m"] == 16.0

    bp_md = """
**Input without video**
|dreamina\\-seedance\\-2\\-5\\-260628 |$10.70 |$10.70 |$11.70 |$4.70 |Not supported |
**Input with video**
|dreamina\\-seedance\\-2\\-5\\-260628 |$6.40 |$6.40 |$7.00 |$2.90 |Not supported |
### Billing rules
|`dola-seedream-5-5-261028` |$0.008 |tier1: $0.020 tier2: $0.035 tier3: $0.079 |
"""
    bp_html = '{"MDContent":' + json.dumps(bp_md) + "}"
    bp = parse_byteplus_pricing_html(bp_html)
    assert bp["dreamina-seedance-2-5"]["token_rates_per_1m"]["1080p"] == 11.70
    assert bp["dreamina-seedance-2-5"]["token_rates_per_1m_with_video"]["720p"] == 6.40
    assert bp["dola-seedream-5-5"]["image_rates"]["4k"] == 0.079
    assert bp["dola-seedream-5-5"]["input_image_rate"] == 0.008

    alibaba_payload = {
        "output": {
            "models": [
                {
                    "model": "happywan",
                    "pricing": [
                        {"resolution": "480P", "input_price": 0.041256, "output_price": 0.041256},
                        {"resolution": "720P", "input_price": 0.082513, "output_price": 0.082513},
                        {"resolution": "1080P", "input_price": 0.165025, "output_price": 0.165025},
                    ],
                }
            ]
        }
    }
    ali = parse_alibaba_models_pricing(alibaba_payload)
    assert ali["happywan"]["output_rates"]["1080p"] == 0.165025
    assert ali["happywan"]["input_video_rates"]["480p"] == 0.041256


@pytest.mark.asyncio
async def test_live_pricing_refresh_fallback_scaling_and_cache(tmp_path: Path):
    cache_file = tmp_path / "pricing-cache.json"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "frankfurter.dev" in url:
            return httpx.Response(200, json={"base": "USD", "date": "2026-12-20", "rates": {"EUR": 0.91}})
        if "dev.meta.ai" in url:
            return httpx.Response(
                200,
                text="### Muse Video\n| Generated video | $0.09 per second |\n| Input video | $0.07 per second |\n",
            )
        if "developers.openai.com" in url:
            # Double token price -> scales gpt-image-2.6-sunburst proportionally!
            return httpx.Response(
                200,
                text="| gpt-image-2.6-sunburst | Image | $16.00 | $60.00 | $4.00 |\n",
            )
        # Simulate temporary upstream outage for other providers -> safe fallback to catalog
        return httpx.Response(503, text="Service Unavailable")

    store = LivePricingStore(REPO_PRICES, cache_path=cache_file)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary = await store.refresh_all(client)

    assert summary["fx"]["rate"] == 0.91
    assert summary["fx"]["source"] == "live_ecb"
    assert summary["sources"]["meta"]["status"] == "ok"
    assert summary["sources"]["kling"]["status"] == "fallback"

    # Live doc updated Meta
    meta_p = store.for_model("muse-video-2.0")
    assert meta_p is not None
    assert meta_p["source"] == "live_docs"
    assert meta_p["output_rates"]["720p"] == 0.09
    assert meta_p["input_video_rates"]["720p"] == 0.07

    # OpenAI token price doubled -> medium quality scaled 0.045 -> 0.090
    oai_p = store.for_model("gpt-image-2.6-sunburst")
    assert oai_p is not None
    assert oai_p["source"] == "live_docs"
    assert oai_p["image_rates"]["medium"] == 0.09
    assert oai_p["input_image_rate"] == 0.008

    # Failed Kling fetch stayed intact from catalog fallback!
    kling_p = store.for_model("kling-4.5-preview")
    assert kling_p is not None
    assert kling_p["source"] == "catalog"
    assert kling_p["rates"]["1080p"] == 0.197

    # Alibaba live API wins over catalog
    updated_count = store.apply_alibaba_live_models(
        {
            "output": {
                "models": [
                    {
                        "model": "happywan",
                        "pricing": [{"resolution": "720P", "output_price": 0.079, "input_price": 0.079}],
                    }
                ]
            }
        }
    )
    assert updated_count == 1
    assert store.for_model("happywan")["source"] == "live_api"
    assert store.for_model("happywan")["output_rates"]["720p"] == 0.079

    # Reload from disk cache preserves live values and FX
    reloaded = LivePricingStore(REPO_PRICES, cache_path=cache_file)
    assert reloaded.fx_info()["rate"] == 0.91
    assert reloaded.for_model("muse-video-2.0")["output_rates"]["720p"] == 0.09
    assert reloaded.for_model("happywan")["source"] == "live_api"


@pytest.mark.asyncio
async def test_models_and_pricing_endpoints_expose_pricing(tmp_path: Path):
    settings = Settings(
        meta_api_key="test-meta-key",
        provider_job_db=tmp_path / "provider-jobs.db",
        asset_job_db=tmp_path / "asset-jobs.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
        model_prices_file=REPO_PRICES,
        live_pricing_enabled=False,
    )
    app = create_app(settings, validate_startup_credentials=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        models_resp = await client.get("/v1/models")
        assert models_resp.status_code == 200
        models = models_resp.json()["data"]
        muse = next(m for m in models if m["id"] == "muse-video-2.0")
        assert muse["pricing"]["billing_mode"] == "video_io_seconds"
        assert muse["pricing"]["output_rates"]["720p"] == 0.08

        pricing_resp = await client.get("/v1/pricing")
        assert pricing_resp.status_code == 200
        body = pricing_resp.json()
        assert body["fx"]["target"] == "EUR"
        assert body["catalog_models"] >= 30
