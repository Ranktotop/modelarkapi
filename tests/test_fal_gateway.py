"""Tests for generic gateway routing and the fal.ai Kling video & image gateway."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings
from modelark_proxy.credentials import fal_check
from modelark_proxy.providers.base import parse_model_route, strip_model_namespace

FAL_VIDEO_URL = "https://v3.fal.media/files/kling45-out.mp4"
FAL_IMAGE_URL = "https://v3.fal.media/files/kling-img.png"
VIDEO_BYTES = b"\x00\x00\x00\x20ftypisomfal-kling-video"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PNG_URI = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()


def make_settings(
    tmp_path: Path, *, kling_key: str = "", fal_key: str = "fal-test-key"
) -> Settings:
    return Settings(
        proxy_api_key=None,
        require_proxy_api_key=False,
        kling_api_key=kling_key,
        fal_api_key=fal_key,
        public_base_url="https://proxy.example.com",
        media_dir=tmp_path / "media",
        asset_job_db=tmp_path / "asset-jobs.db",
        provider_job_db=tmp_path / "provider-jobs.db",
        output_dir=tmp_path / "outputs",
        vault_db=tmp_path / "vault.db",
        provider_status_min_interval_seconds=0,
        live_pricing_enabled=False,
    )


def test_parse_model_route():
    assert parse_model_route("kling-4.5-preview") == (None, "kling-4.5-preview")
    assert parse_model_route("openai/kling-4.5-preview") == (None, "kling-4.5-preview")
    assert parse_model_route("fal/kling-4.5-preview") == ("fal", "kling-4.5-preview")
    assert parse_model_route("openai/fal/kling-4.5-preview") == ("fal", "kling-4.5-preview")
    assert parse_model_route("direct/kling-4.5-preview") == ("direct", "kling-4.5-preview")
    assert parse_model_route("openai/direct/kling-4.5-preview") == ("direct", "kling-4.5-preview")
    assert strip_model_namespace("openai/fal/kling-4.5-preview") == "kling-4.5-preview"


async def test_fal_credential_check_valid_invalid_and_unreachable():
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Key valid-key"
        assert request.url.path == "/v1/models/pricing"
        return httpx.Response(200, json={"prices": []})

    def bad_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid API key"}})

    def down_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="service unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        res = await fal_check(Settings(fal_api_key="valid-key"), client)()
        assert res == [("api_key", None, False)]

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_handler)) as client:
        res = await fal_check(Settings(fal_api_key="bad-key"), client)()
        assert res[0][1] is not None and res[0][2] is False

    async with httpx.AsyncClient(transport=httpx.MockTransport(down_handler)) as client:
        res = await fal_check(Settings(fal_api_key="valid-key"), client)()
        assert res[0][1] is not None and res[0][2] is True


async def test_fal_fallback_when_no_direct_kling_key_and_kling_45_draft_flow(tmp_path: Path):
    seen: list[tuple[str, str, dict[str, Any] | None]] = []
    req_counter = 0

    def fal_handler(request: httpx.Request) -> httpx.Response:
        nonlocal req_counter
        if request.url.host == "v3.fal.media":
            return httpx.Response(
                200, content=VIDEO_BYTES, headers={"content-type": "video/mp4"}
            )
        assert request.headers["authorization"] == "Key fal-test-key"
        body = json.loads(request.content.decode()) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "POST":
            req_counter += 1
            rid = f"fal-req-{req_counter}"
            base = f"https://queue.fal.run{request.url.path}"
            return httpx.Response(
                200,
                json={
                    "status": "IN_QUEUE",
                    "request_id": rid,
                    "status_url": f"{base}/requests/{rid}/status",
                    "response_url": f"{base}/requests/{rid}",
                    "cancel_url": f"{base}/requests/{rid}/cancel",
                },
            )
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"status": "COMPLETED"})
        if "/draft-to-video/" in request.url.path:
            return httpx.Response(
                200,
                json={"video": {"url": FAL_VIDEO_URL, "content_type": "video/mp4"}},
            )
        return httpx.Response(
            200,
            json={
                "video": {"url": FAL_VIDEO_URL, "content_type": "video/mp4"},
                "draft_id": "fal-draft-abc123",
                "draft_expires_at": "2027-01-04T00:00:00Z",
            },
        )

    app = create_app(
        make_settings(tmp_path, kling_key="", fal_key="fal-test-key"),
        fal_transport=httpx.MockTransport(fal_handler),
        validate_startup_credentials=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        models_resp = await client.get("/v1/models")
        assert models_resp.status_code == 200
        models = {m["id"]: m for m in models_resp.json()["data"]}
        assert "kling-4.5-preview" in models
        k45 = models["kling-4.5-preview"]
        assert k45["owned_by"] == "kling"
        assert k45["capabilities"]["backend"] == "fal"
        assert k45["routing"]["default_route"] == "fal"
        assert k45["routing"]["available_routes"] == ["fal"]

        # 1) Create 480p Draft via automatic fal.ai fallback (no KLING_API_KEY configured)
        draft_create = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "prompt": "A fox leaping across snow",
                "seconds": 8,
                "resolution": "480p",
                "aspect_ratio": "adaptive",
            },
        )
        assert draft_create.status_code == 200, draft_create.text
        draft_id = draft_create.json()["id"]
        assert seen[0] == (
            "POST",
            "/kling/v4.5-preview/text-to-video",
            {
                "prompt": "A fox leaping across snow",
                "resolution": "480p",
                "duration": 8,
                "aspect_ratio": "auto",
            },
        )

        # Poll draft until completed -> exposes draft_id + draft_expires_at
        polled = await client.get(f"/v1/videos/{draft_id}")
        assert polled.status_code == 200
        pjson = polled.json()
        assert pjson["status"] == "completed"
        assert pjson["outputs"][0]["kling_video_id"] == "fal-draft-abc123"
        assert isinstance(pjson["outputs"][0]["draft_expires_at"], int)

        # Download content from OutputStore
        dl = await client.get(f"/v1/videos/{draft_id}/content")
        assert dl.status_code == 200
        assert dl.content == VIDEO_BYTES

        # 2) Promote 480p draft -> 1080p Final Cut via fal.ai draft-to-video
        final_create = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "draft_task_id": draft_id,
                "resolution": "1080p",
            },
        )
        assert final_create.status_code == 200, final_create.text
        assert (
            "POST",
            "/kling/v4.5-preview/draft-to-video",
            {"draft_id": "fal-draft-abc123"},
        ) in seen

        # 3) Image-to-video + First/Last Frame on Kling 4.5 Preview
        i2v_create = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "task": "first_last_frame",
                "prompt": "Camera glides forward",
                "seconds": "auto",
                "resolution": "1080p",
                "references": [
                    {"type": "image", "url": PNG_URI, "role": "first_frame"},
                    {"type": "image", "url": PNG_URI, "role": "last_frame"},
                ],
            },
        )
        assert i2v_create.status_code == 200, i2v_create.text
        i2v_call = [c for c in seen if c[1] == "/kling/v4.5-preview/image-to-video"]
        assert len(i2v_call) == 1
        assert i2v_call[0][2]["start_image_url"].startswith("data:image/png;base64,")
        assert i2v_call[0][2]["end_image_url"].startswith("data:image/png;base64,")
        assert "duration" not in i2v_call[0][2]


async def test_direct_is_default_and_fal_selectable_when_both_configured(tmp_path: Path):
    direct_calls: list[str] = []
    fal_calls: list[str] = []

    def kling_handler(request: httpx.Request) -> httpx.Response:
        direct_calls.append(request.url.path)
        return httpx.Response(
            200,
            json={"code": 0, "message": "SUCCEED", "data": {"id": "kling-direct-1"}},
        )

    def fal_handler(request: httpx.Request) -> httpx.Response:
        fal_calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "status": "IN_QUEUE",
                "request_id": "fal-req-explicit",
                "status_url": f"https://queue.fal.run{request.url.path}/requests/fal-req-explicit/status",
                "response_url": f"https://queue.fal.run{request.url.path}/requests/fal-req-explicit",
            },
        )

    app = create_app(
        make_settings(tmp_path, kling_key="direct-kling-key", fal_key="fal-test-key"),
        kling_transport=httpx.MockTransport(kling_handler),
        fal_transport=httpx.MockTransport(fal_handler),
        validate_startup_credentials=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # /v1/models deduplicates models and exposes both routes with direct as default
        models_resp = await client.get("/v1/models")
        assert models_resp.status_code == 200
        model_list = models_resp.json()["data"]
        k45_entries = [m for m in model_list if m["id"] == "kling-4.5-preview"]
        assert len(k45_entries) == 1
        assert k45_entries[0]["routing"]["default_route"] == "direct"
        assert k45_entries[0]["routing"]["available_routes"] == ["direct", "fal"]

        # Default request (no route) -> goes to Direct Kling
        r_default = await client.post(
            "/v1/videos",
            json={"model": "kling-4.5-preview", "prompt": "Direct default test", "seconds": 5},
        )
        assert r_default.status_code == 200
        assert len(direct_calls) == 1
        assert len(fal_calls) == 0

        # Explicit route field -> goes to fal.ai
        r_route = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "route": "fal",
                "prompt": "Explicit fal route",
                "seconds": 5,
            },
        )
        assert r_route.status_code == 200
        assert len(fal_calls) == 1
        assert fal_calls[0] == "/kling/v4.5-preview/text-to-video"

        # Explicit namespace prefix (LiteLLM compatible) -> goes to fal.ai
        r_ns = await client.post(
            "/v1/videos",
            json={
                "model": "openai/fal/kling-3.0",
                "prompt": "Namespace fal route",
                "seconds": 5,
                "resolution": "1080p",
            },
        )
        assert r_ns.status_code == 200
        assert fal_calls[-1] == "/fal-ai/kling-video/v3/pro/text-to-video"

        # LiteLLM export with include_routes=true emits fal route entry
        cfg_resp = await client.get("/v1/litellm/config?format=json&include_routes=true")
        assert cfg_resp.status_code == 200
        exported = cfg_resp.json()["model_list"]
        assert any(
            item["litellm_params"]["model"] == "openai/fal/kling-4.5-preview"
            for item in exported
        )


async def test_kling_images_via_fal_fallback_and_explicit_route(tmp_path: Path):
    seen_paths: list[str] = []

    def img_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "v3.fal.media":
            return httpx.Response(200, content=PNG_BYTES, headers={"content-type": "image/png"})
        seen_paths.append(request.url.path)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "status": "IN_QUEUE",
                    "request_id": "img-req-1",
                    "status_url": f"https://queue.fal.run{request.url.path}/requests/img-req-1/status",
                    "response_url": f"https://queue.fal.run{request.url.path}/requests/img-req-1",
                },
            )
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"status": "COMPLETED"})
        return httpx.Response(
            200,
            json={"images": [{"url": FAL_IMAGE_URL, "content_type": "image/png"}]},
        )

    app = create_app(
        make_settings(tmp_path, kling_key="", fal_key="fal-test-key"),
        fal_transport=httpx.MockTransport(img_handler),
        image_transport=httpx.MockTransport(img_handler),
        validate_startup_credentials=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        models_resp = await client.get("/v1/models")
        models = {m["id"]: m for m in models_resp.json()["data"]}
        assert "kling-image-v3" in models
        assert models["kling-image-v3"]["routing"]["default_route"] == "fal"

        res = await client.post(
            "/v1/images",
            json={
                "model": "kling-image-v3",
                "prompt": "A minimalist mountain cabin at dawn",
                "aspect_ratio": "16:9",
                "resolution": "2K",
            },
        )
        assert res.status_code == 200, res.text
        job = res.json()
        assert job["status"] == "completed"
        assert job["provider"] == "fal"
        assert "/fal-ai/kling-image/v3/text-to-image" in seen_paths


async def test_fal_kling_other_models_and_cancel_on_delete(tmp_path: Path):
    seen: list[tuple[str, str, dict[str, Any] | None]] = []

    def fal_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "status": "IN_QUEUE",
                    "request_id": "req-1",
                    "status_url": f"https://queue.fal.run{request.url.path}/requests/req-1/status",
                    "response_url": f"https://queue.fal.run{request.url.path}/requests/req-1",
                    "cancel_url": f"https://queue.fal.run{request.url.path}/requests/req-1/cancel",
                },
            )
        return httpx.Response(200, json={"status": "CANCELLED"})

    app = create_app(
        make_settings(tmp_path, kling_key="", fal_key="fal-test-key"),
        fal_transport=httpx.MockTransport(fal_handler),
        validate_startup_credentials=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Kling 2.5 Turbo first+last frame uses image_url + tail_image_url
        r25 = await client.post(
            "/v1/videos",
            json={
                "model": "kling-2.5-turbo",
                "task": "first_last_frame",
                "prompt": "Smooth morph",
                "seconds": 5,
                "resolution": "1080p",
                "references": [
                    {"type": "image", "url": PNG_URI, "role": "first_frame"},
                    {"type": "image", "url": PNG_URI, "role": "last_frame"},
                ],
            },
        )
        assert r25.status_code == 200, r25.text
        assert seen[-1][1] == "/fal-ai/kling-video/v2.5-turbo/pro/image-to-video"
        assert seen[-1][2]["image_url"].startswith("data:image/png;base64,")
        assert seen[-1][2]["tail_image_url"].startswith("data:image/png;base64,")

        # Deleting a queued fal job calls fal's cancel_url
        vid = r25.json()["id"]
        d = await client.delete(f"/v1/videos/{vid}")
        assert d.status_code == 200
        assert any(m == "PUT" and p.endswith("/cancel") for m, p, _ in seen)

        # Kling 3.0 Omni edit -> fal-ai/kling-video/o3/pro/video-to-video/edit
        ro3 = await client.post(
            "/v1/videos",
            json={
                "model": "kling-3.0-omni",
                "task": "edit",
                "prompt": "Make the sky golden hour",
                "resolution": "1080p",
                "references": [
                    {
                        "type": "video",
                        "url": "https://cdn.example.com/clip.mp4",
                        "role": "base_video",
                    }
                ],
            },
        )
        assert ro3.status_code == 200, ro3.text
        assert seen[-1][1] == "/fal-ai/kling-video/o3/pro/video-to-video/edit"
        assert seen[-1][2]["video_url"] == "https://cdn.example.com/clip.mp4"

        # Kling 2.6 motion_control -> fal-ai/kling-video/v2.6/pro/motion-control
        rmc = await client.post(
            "/v1/videos",
            json={
                "model": "kling-2.6",
                "task": "motion_control",
                "resolution": "1080p",
                "references": [
                    {"type": "image", "url": PNG_URI, "role": "subject"},
                    {
                        "type": "video",
                        "url": "https://cdn.example.com/dance.mp4",
                        "role": "motion",
                    },
                ],
            },
        )
        assert rmc.status_code == 200, rmc.text
        assert seen[-1][1] == "/fal-ai/kling-video/v2.6/pro/motion-control"
        assert seen[-1][2]["video_url"] == "https://cdn.example.com/dance.mp4"


async def test_auto_gateway_fallback_on_kling_insufficient_quota_toggle_and_safety(
    tmp_path: Path,
):
    kling_mode = "quota"
    fal_calls: list[str] = []

    def kling_handler(_: httpx.Request) -> httpx.Response:
        if kling_mode == "quota":
            return httpx.Response(
                429,
                json={"code": 1102, "message": "Account balance not enough / insufficient quota"},
            )
        return httpx.Response(
            400,
            json={"code": 1300, "message": "Content policy violation"},
        )

    def fal_handler(request: httpx.Request) -> httpx.Response:
        fal_calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "status": "IN_QUEUE",
                "request_id": "fal-fallback-1",
                "status_url": f"https://queue.fal.run{request.url.path}/requests/fal-fallback-1/status",
                "response_url": f"https://queue.fal.run{request.url.path}/requests/fal-fallback-1",
            },
        )

    app = create_app(
        make_settings(tmp_path, kling_key="direct-kling-key", fal_key="fal-test-key"),
        kling_transport=httpx.MockTransport(kling_handler),
        fal_transport=httpx.MockTransport(fal_handler),
        validate_startup_credentials=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Default setting is enabled -> auto fallback triggers on Kling 1102 billing error
        r_cfg = await client.get("/v1/vault/settings/routing")
        assert r_cfg.status_code == 200
        assert r_cfg.json()["auto_gateway_fallback"] is True

        r_auto = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "route": "auto",
                "prompt": "Fallback test prompt",
                "seconds": 5,
                "watermark": True,
                "provider_options": {"kling": {"prompt_mode": "director"}},
            },
        )
        assert r_auto.status_code == 200, r_auto.text
        body = r_auto.json()
        assert body["route"] == "fal"
        assert body["metadata"]["fallback_from"] == "kling"
        assert body["metadata"]["fallback_reason"] == "billing"
        assert len(fal_calls) == 1

        # Explicit route="direct" NEVER falls back
        r_direct = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "route": "direct",
                "prompt": "Strict direct",
                "seconds": 5,
            },
        )
        assert r_direct.status_code == 402
        assert len(fal_calls) == 1

        # Non-billing content_policy error NEVER falls back
        kling_mode = "content"
        r_content = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "prompt": "Blocked prompt",
                "seconds": 5,
            },
        )
        assert r_content.status_code == 400
        assert len(fal_calls) == 1

        # Disable auto_gateway_fallback -> quota error is returned directly without fallback
        kling_mode = "quota"
        r_off = await client.put(
            "/v1/vault/settings/routing",
            json={"auto_gateway_fallback": False},
        )
        assert r_off.status_code == 200
        assert r_off.json()["auto_gateway_fallback"] is False

        r_no_fb = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "prompt": "Should fail when fallback disabled",
                "seconds": 5,
            },
        )
        assert r_no_fb.status_code == 402
        assert len(fal_calls) == 1


