from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings

FAKE_PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"
FAKE_PNG_B64 = base64.b64encode(FAKE_PNG).decode("ascii")


def _fake_image_transport(captured: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        url = str(request.url)
        # Google Nano Banana generateContent
        if ":generateContent" in url:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "inlineData": {
                                            "mimeType": "image/png",
                                            "data": FAKE_PNG_B64,
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        # Meta Muse Image 2 & OpenAI GPT Image 2.6 & BytePlus Seedream
        if "/images/generations" in url or "/images/edits" in url:
            if "api-singapore.klingai.com" in url:
                if request.method == "POST":
                    return httpx.Response(
                        200, json={"code": 0, "data": {"task_id": "kimg-123"}}
                    )
                if request.method == "GET" and url.endswith("/kimg-123"):
                    return httpx.Response(
                        200,
                        json={
                            "code": 0,
                            "data": {
                                "task_status": "succeed",
                                "task_result": {
                                    "images": [{"url": "https://cdn.klingai.com/out.png"}]
                                },
                            },
                        },
                    )
            return httpx.Response(
                200,
                json={"created": 1700000000, "data": [{"b64_json": FAKE_PNG_B64}]},
            )
        if "cdn.klingai.com/out.png" in url:
            return httpx.Response(200, content=FAKE_PNG, headers={"content-type": "image/png"})
        return httpx.Response(404, json={"error": "not_found"})

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_all_five_image_providers_catalog_guides_and_litellm(tmp_path: Path):
    captured: list[httpx.Request] = []
    settings = Settings(
        ark_api_key="ark-key",
        gemini_api_key="gem-key",
        google_veo_backend="gemini",
        google_omni_backend="gemini",
        meta_api_key="meta-key",
        kling_api_key="kling-key",
        openai_api_key="openai-key",
        provider_job_db=tmp_path / "provider-jobs.db",
        asset_job_db=tmp_path / "asset-jobs.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(
        settings,
        image_transport=_fake_image_transport(captured),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        models = (await client.get("/v1/models")).json()["data"]
        image_models = {
            m["id"]: m
            for m in models
            if "image" in ((m.get("capabilities") or {}).get("modalities") or [])
        }
        expected = {
            "gemini-nano-banana-3": "/v1/prompt-guides/nano_banana",
            "gemini-nano-banana-2.1": "/v1/prompt-guides/nano_banana",
            "dola-seedream-5-5-261028": "/v1/prompt-guides/seedream",
            "muse-image-2.0": "/v1/prompt-guides/muse_image",
            "kling-image-v3": "/v1/prompt-guides/kling_image",
            "kling-image-v3-omni": "/v1/prompt-guides/kling_image",
            "gpt-image-2.6-sunburst": "/v1/prompt-guides/gpt_image",
            "gpt-image-2.6-flare": "/v1/prompt-guides/gpt_image",
        }
        for mid, expected_guide in expected.items():
            assert mid in image_models, f"Missing image model {mid}"
            assert image_models[mid]["links"]["prompt_guide"] == expected_guide
            slug = expected_guide.rsplit("/", 1)[-1]
            guide_resp = await client.get(f"/v1/prompt-guides/{slug}")
            assert guide_resp.status_code == 200
            assert len(guide_resp.text) > 500

        # LiteLLM export classifies image models as image_generation with output_cost_per_image
        litellm = (await client.get("/v1/litellm/config", params={"format": "json"})).json()
        by_model = {e["litellm_params"]["model"]: e for e in litellm["model_list"]}
        nb = by_model["openai/gemini-nano-banana-3"]
        assert nb["model_info"]["mode"] == "image_generation"
        assert nb["litellm_params"]["output_cost_per_image"] == pytest.approx(0.04)
        gpt = by_model["openai/gpt-image-2.6-sunburst"]
        assert gpt["model_info"]["mode"] == "image_generation"
        assert gpt["litellm_params"]["output_cost_per_image"] == pytest.approx(0.06)


@pytest.mark.asyncio
async def test_unified_and_openai_image_generation_and_mcp(tmp_path: Path):
    captured: list[httpx.Request] = []
    settings = Settings(
        ark_api_key="ark-key",
        gemini_api_key="gem-key",
        google_veo_backend="gemini",
        google_omni_backend="gemini",
        meta_api_key="meta-key",
        kling_api_key="kling-key",
        openai_api_key="openai-key",
        provider_job_db=tmp_path / "provider-jobs.db",
        asset_job_db=tmp_path / "asset-jobs.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(
        settings,
        image_transport=_fake_image_transport(captured),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        # 1. Google Nano Banana 3 via /v1/images (reuses GEMINI_API_KEY)
        r = await client.post(
            "/v1/images",
            json={
                "model": "gemini-nano-banana-3",
                "prompt": "Minimalist glass studio",
                "aspect_ratio": "16:9",
                "resolution": "2K",
            },
        )
        assert r.status_code == 200
        job = r.json()
        assert job["id"].startswith("img-google-")
        assert job["status"] == "completed"
        assert any(req.headers.get("x-goog-api-key") == "gem-key" for req in captured)

        # Fetch stored PNG content & verify image jobs stay out of /v1/videos
        img_bytes = await client.get(f"/v1/images/{job['id']}/content")
        assert img_bytes.status_code == 200
        assert img_bytes.content == FAKE_PNG
        videos = (await client.get("/v1/videos")).json()["data"]
        assert all(not v["id"].startswith("img-") for v in videos)

        # 2. Meta Muse Image 2 via OpenAI-compatible /v1/images/generations
        captured.clear()
        gen = await client.post(
            "/v1/images/generations",
            json={"model": "muse-image-2.0", "prompt": "Lisbon bookstore", "aspect_ratio": "3:2"},
        )
        assert gen.status_code == 200
        assert gen.json()["data"][0]["b64_json"] == FAKE_PNG_B64
        meta_body = json.loads(captured[0].content)
        assert "aspect_ratio" not in meta_body
        assert meta_body["size"] == "2048x1344"

        # 3. OpenAI GPT Image 2.6 Sunburst with quality + transparent background + edit
        gpt = await client.post(
            "/v1/images/edits",
            json={
                "model": "gpt-image-2.6-sunburst",
                "prompt": "Make background transparent",
                "quality": "high",
                "background": "transparent",
                "reference_urls": [f"data:image/png;base64,{FAKE_PNG_B64}"],
            },
        )
        assert gpt.status_code == 200
        assert gpt.json()["data"][0]["b64_json"] == FAKE_PNG_B64

        # 4. BytePlus Seedream 5.5 via /v1/images
        sr = await client.post(
            "/v1/images",
            json={"model": "dola-seedream-5-5-261028", "prompt": "Espresso machine studio"},
        )
        assert sr.status_code == 200
        assert sr.json()["provider"] == "modelark"

        # 5. MCP create_image & list_images
        mcp_create = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "create_image",
                    "arguments": {
                        "model": "gpt-image-2.6-flare",
                        "prompt": "Neon geometric icon",
                    },
                },
            },
        )
        assert mcp_create.status_code == 200
        mcp_job = json.loads(mcp_create.json()["result"]["content"][0]["text"])
        assert mcp_job["id"].startswith("img-openai-")
        assert mcp_job["status"] == "completed"

        # Delete cleans up cleanly
        deleted = await client.delete(f"/v1/images/{job['id']}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert (await client.get(f"/v1/images/{job['id']}")).status_code == 404
