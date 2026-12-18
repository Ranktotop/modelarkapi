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


def test_german_detection_ignores_verbatim_quotes():
    from modelark_proxy.prompt_optimizer import _looks_german_outside_quotes

    # English descriptive text with verbatim German on-image text & dialogue -> NOT German
    en_with_quotes = (
        'Commercial product photography of a wooden cafe sign reading "Frischer Kaffee" '
        'in warm morning light while a barista says in German: "Willkommen in meinem Studio".'
    )
    assert _looks_german_outside_quotes(en_with_quotes) is False

    # German descriptive text -> detected as German
    de_prompt = (
        'Ein modernes Café-Schild aus warmem Holz mit der Aufschrift „Frischer Kaffee“ '
        'im sanften Morgenlicht und ruhiger Stimmung.'
    )
    assert _looks_german_outside_quotes(de_prompt) is True


@pytest.mark.asyncio
async def test_prompt_optimizer_retries_translation_if_en_slips_into_german(tmp_path: Path):
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            # Simulate LLM ignoring EN rule and returning German
            reply = {
                "optimized_prompt": (
                    'Ein modernes Café-Schild aus warmem Holz mit der Aufschrift „Frischer Kaffee“ '
                    'im sanften Morgenlicht und hochwertiger Produktfotografie.'
                ),
                "summary": "Licht und Typografie ergänzt.",
            }
        else:
            # Second pass translates descriptive text to English while preserving German sign text
            reply = {
                "optimized_prompt": (
                    'A modern wooden cafe sign reading "Frischer Kaffee" in warm morning light, '
                    "high-end product photography."
                )
            }
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(reply)}}]},
        )

    settings = Settings(
        openai_api_key="sk-test-openai",
        provider_job_db=tmp_path / "jobs.db",
        asset_job_db=tmp_path / "assets.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(
        settings,
        image_transport=httpx.MockTransport(handler),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        res = await client.post(
            "/v1/prompts/optimize",
            json={
                "prompt": 'Ein Café-Schild mit der Aufschrift "Frischer Kaffee"',
                "model": "gemini-nano-banana-3",
                "modality": "image",
                "task": "text_to_image",
                "target_language": "en",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert len(calls) == 2
        assert '"Frischer Kaffee"' in data["optimized_prompt"]
        assert "wooden cafe sign" in data["optimized_prompt"]
        assert "NEVER TRANSLATE" in calls[0]["messages"][0]["content"]
        assert "REQUIRED OUTPUT LANGUAGE" in calls[0]["messages"][1]["content"]
