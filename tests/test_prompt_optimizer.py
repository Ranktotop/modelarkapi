from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings


def _optimizer_transport(captured: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        url = str(request.url)
        if url.endswith("/chat/completions"):
            body = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "optimized_prompt": f"Optimized by {body['model']}: neon rain street",
                                        "summary": "Kameraführung und Lichtstimmung ergänzt.",
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        if ":generateContent" in url:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "optimized_prompt": "Optimized by gemini-4-hydrogen: neon rain street",
                                                "summary": "Struktur nach Guide geschärft.",
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_prompt_optimizer_uses_openai_gpt6_luna_primarily(tmp_path: Path):
    captured: list[httpx.Request] = []
    settings = Settings(
        openai_api_key="sk-test-openai",
        gemini_api_key="gem-test-fallback",
        provider_job_db=tmp_path / "jobs.db",
        asset_job_db=tmp_path / "assets.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(
        settings,
        image_transport=_optimizer_transport(captured),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        status = (await client.get("/v1/prompts/optimizer-status")).json()
        assert status == {"available": True, "provider": "openai", "model": "gpt-6-luna"}

        res = await client.post(
            "/v1/prompts/optimize",
            json={
                "prompt": "eine regnerische straße bei nacht",
                "model": "happywan",
                "modality": "video",
                "task": "text_to_video",
                "target_language": "en",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["provider"] == "openai"
        assert data["llm_model"] == "gpt-6-luna"
        assert data["guide_id"] == "happywan"
        assert data["target_language"] == "en"
        assert "gpt-6-luna" in data["optimized_prompt"]
        # Ensure the HappyWan guide and English instruction were sent to OpenAI
        sent = json.loads(captured[0].content)
        assert sent["model"] == "gpt-6-luna"
        assert "HappyWan" in sent["messages"][1]["content"]
        assert "English" in sent["messages"][0]["content"]


@pytest.mark.asyncio
async def test_prompt_optimizer_falls_back_to_gemini_4_hydrogen(tmp_path: Path):
    captured: list[httpx.Request] = []
    settings = Settings(
        gemini_api_key="gem-only-key",
        provider_job_db=tmp_path / "jobs.db",
        asset_job_db=tmp_path / "assets.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(
        settings,
        image_transport=_optimizer_transport(captured),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        status = (await client.get("/v1/prompts/optimizer-status")).json()
        assert status == {
            "available": True,
            "provider": "google",
            "model": "gemini-4-hydrogen",
        }

        res = await client.post(
            "/v1/prompts/optimize",
            json={
                "prompt": "kaffeetasse auf dunklem stein",
                "model": "muse-image-2.0",
                "modality": "image",
                "task": "text_to_image",
                "target_language": "keep",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["provider"] == "google"
        assert data["llm_model"] == "gemini-4-hydrogen"
        assert data["guide_id"] == "muse_image"
        assert "gemini-4-hydrogen:generateContent" in str(captured[0].url)


@pytest.mark.asyncio
async def test_prompt_optimizer_requires_openai_or_gemini_key(tmp_path: Path):
    settings = Settings(
        provider_job_db=tmp_path / "jobs.db",
        asset_job_db=tmp_path / "assets.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(settings, validate_startup_credentials=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        assert (await client.get("/v1/prompts/optimizer-status")).json()["available"] is False
        res = await client.post(
            "/v1/prompts/optimize",
            json={"prompt": "test", "model": "happywan"},
        )
        assert res.status_code == 400
