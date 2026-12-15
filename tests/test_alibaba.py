"""Alibaba Cloud Model Studio (HappyWan) provider tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings
from modelark_proxy.providers import provider_name_for
from modelark_proxy.providers.alibaba import alibaba_capabilities, alibaba_error


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "alibaba_api_key": "sk-alibaba-test",
        "alibaba_workspace_id": "ws-testworkspace",
        "alibaba_region": "eu-central-1",
        "proxy_api_key": None,
        "require_proxy_api_key": False,
        "public_base_url": "https://proxy.example.com",
        "media_dir": tmp_path / "media",
        "asset_job_db": tmp_path / "asset-jobs.db",
        "provider_job_db": tmp_path / "provider-jobs.db",
        "output_dir": tmp_path / "outputs",
        "provider_status_min_interval_seconds": 0.0,
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.parametrize(
    ("model", "provider"),
    [
        ("happywan", "alibaba"),
        ("happywan-prime", "alibaba"),
        ("openai/happywan", "alibaba"),
        ("alibaba/happywan-prime", "alibaba"),
    ],
)
def test_happywan_models_route_to_alibaba(model: str, provider: str):
    assert provider_name_for(model) == provider


def test_alibaba_base_url_resolution(tmp_path: Path):
    regional = make_settings(tmp_path)
    assert (
        regional.alibaba_resolved_base_url
        == "https://ws-testworkspace.eu-central-1.maas.aliyuncs.com"
    )
    override = make_settings(
        tmp_path, alibaba_base_url="https://custom.maas.aliyuncs.com/"
    )
    assert override.alibaba_resolved_base_url == "https://custom.maas.aliyuncs.com"


def test_happywan_capabilities_match_documented_limits():
    caps = alibaba_capabilities("happywan").to_dict()
    assert caps["provider"] == "alibaba"
    assert caps["family"] == "happywan"
    assert caps["launch_stage"] == "ga"
    assert caps["prompt"]["max_chars"] == 25_000
    assert caps["continuation"] == "video_extension"
    assert caps["parameters"]["resolution"]["values"] == ["480p", "720p", "1080p"]
    assert caps["parameters"]["seconds"]["values"][0] == "auto"
    assert caps["parameters"]["seconds"]["values"][1] == 2
    assert caps["parameters"]["seconds"]["values"][-1] == 45
    assert set(caps["tasks"]) == {
        "text_to_video",
        "image_to_video",
        "first_last_frame",
        "reference_to_video",
        "edit",
        "extend",
    }
    assert "seed" not in caps["parameters"]
    assert "negative_prompt" not in caps["parameters"]
    assert "enhance_prompt" not in caps["parameters"]


@pytest.mark.parametrize(
    ("status", "body", "expected_status", "expected_code"),
    [
        (401, {"code": "InvalidApiKey", "message": "bad key"}, 503, "upstream_credentials_invalid"),
        (400, {"code": "Arrearage", "message": "unpaid"}, 402, "billing"),
        (400, {"code": "DataInspectionFailed", "message": "unsafe"}, 400, "content_policy"),
        (429, {"code": "Throttling.RateQuota", "message": "slow down"}, 429, "rate_limited"),
        (404, {"code": "ModelNotFound", "message": "missing"}, 404, "model_unavailable"),
        (403, {"code": "AccessDenied", "message": "denied"}, 403, "upstream_forbidden"),
        (400, {"code": "BadRequest.IllegalEndpoint", "message": "bad ws"}, 400, "invalid_request"),
        (500, {"message": "boom"}, 502, "upstream_error"),
    ],
)
def test_alibaba_error_mapping(
    status: int, body: dict[str, Any], expected_status: int, expected_code: str
):
    err = alibaba_error(status, body)
    assert err.status == expected_status
    assert err.code == expected_code


async def test_unified_create_poll_download_and_delete(tmp_path: Path):
    seen_requests: list[tuple[str, str, dict[str, str], dict[str, Any] | None]] = []
    poll_states = iter(
        [
            {"task_id": "ali-task-1", "task_status": "PENDING"},
            {"task_id": "ali-task-1", "task_status": "RUNNING"},
            {
                "task_id": "ali-task-1",
                "task_status": "SUCCEEDED",
                "video_url": "https://dashscope-result-eu.oss-eu-central-1.aliyuncs.com/out/clip.mp4",
            },
        ]
    )

    def upstream(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else None
        seen_requests.append(
            (request.method, str(request.url), dict(request.headers), body)
        )
        if request.url.host.endswith(".oss-eu-central-1.aliyuncs.com"):
            return httpx.Response(
                200, content=b"ftypmp42-fake-video-bytes", headers={"content-type": "video/mp4"}
            )
        if request.url.path == "/api/v1/services/aigc/video-generation/video-synthesis":
            return httpx.Response(
                200,
                json={
                    "request_id": "req-create",
                    "output": {"task_id": "ali-task-1", "task_status": "PENDING"},
                },
            )
        if request.url.path == "/api/v1/tasks/ali-task-1":
            state = next(poll_states)
            payload: dict[str, Any] = {"request_id": "req-poll", "output": state}
            if state["task_status"] == "SUCCEEDED":
                payload["usage"] = {
                    "video_count": 1,
                    "duration": 8.0,
                    "input_video_duration": 0.0,
                    "output_video_duration": 8.0,
                    "fps": 24,
                    "SR": 1080,
                    "ratio": "16:9",
                    "output_format": "mp4",
                }
            return httpx.Response(200, json=payload)
        return httpx.Response(404, json={"code": "NotFound", "message": "not found"})

    app = create_app(
        make_settings(tmp_path),
        alibaba_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        models = await client.get("/v1/models")
        assert models.status_code == 200
        model_ids = [m["id"] for m in models.json()["data"]]
        assert model_ids == ["happywan", "happywan-prime"]
        assert models.json()["data"][0]["links"]["prompt_guide"] == "/v1/prompt-guides/happywan"

        created = await client.post(
            "/v1/videos",
            json={
                "model": "happywan-prime",
                "prompt": "A cinematic shot of a sailboat at dusk",
                "seconds": 8,
                "resolution": "1080p",
                "aspect_ratio": "16:9",
                "generate_audio": True,
                "watermark": False,
                "output_format": "mp4",
            },
        )
        assert created.status_code == 200
        video_id = created.json()["id"]
        assert created.json()["status"] == "queued"

        # Verify upstream create call
        method, url, headers, payload = seen_requests[0]
        assert method == "POST"
        assert (
            url
            == "https://ws-testworkspace.eu-central-1.maas.aliyuncs.com"
            "/api/v1/services/aigc/video-generation/video-synthesis"
        )
        assert headers["authorization"] == "Bearer sk-alibaba-test"
        assert headers["x-dashscope-async"] == "enable"
        assert payload == {
            "model": "happywan-prime",
            "input": {"prompt": "A cinematic shot of a sailboat at dusk"},
            "parameters": {
                "reference_task_type": "auto",
                "resolution": "1080P",
                "ratio": "16:9",
                "duration": 8,
                "audio": True,
                "watermark": False,
                "output_format": "mp4",
            },
        }

        # Poll PENDING -> RUNNING -> SUCCEEDED
        r1 = await client.get(f"/v1/videos/{video_id}")
        assert r1.json()["status"] == "queued"
        r2 = await client.get(f"/v1/videos/{video_id}")
        assert r2.json()["status"] == "in_progress"
        r3 = await client.get(f"/v1/videos/{video_id}")
        assert r3.json()["status"] == "completed"
        assert r3.json()["usage"]["output_video_duration"] == 8.0

        # Download content from local OutputStore
        content = await client.get(f"/v1/videos/{video_id}/content")
        assert content.status_code == 200
        assert content.headers["content-type"] == "video/mp4"
        assert content.content == b"ftypmp42-fake-video-bytes"

        # Last frame unsupported
        last_frame = await client.get(f"/v1/videos/{video_id}/last_frame")
        assert last_frame.status_code == 404

        # List includes the job
        listing = await client.get("/v1/videos", params={"provider": "alibaba"})
        assert listing.status_code == 200
        assert [item["id"] for item in listing.json()["data"]] == [video_id]

        # Delete removes job cleanly
        deleted = await client.delete(f"/v1/videos/{video_id}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True


async def test_references_edit_extend_and_constraints(tmp_path: Path):
    captured: list[dict[str, Any]] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            captured.append(json.loads(request.content.decode()))
            return httpx.Response(
                200,
                json={"output": {"task_id": f"ali-task-{len(captured)}", "task_status": "PENDING"}},
            )
        return httpx.Response(404)

    app = create_app(
        make_settings(tmp_path),
        alibaba_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # 1. Edit places base_video first as Video 1 and forces adaptive + auto (-1)
        edit_resp = await client.post(
            "/v1/videos",
            json={
                "model": "happywan",
                "task": "edit",
                "prompt": "Replace mug in Video 1 with Image 1",
                "aspect_ratio": "adaptive",
                "seconds": "auto",
                "references": [
                    {"type": "image", "url": "https://cdn.example.com/bottle.png"},
                    {
                        "type": "video",
                        "role": "base_video",
                        "url": "https://cdn.example.com/base.mp4",
                    },
                ],
            },
        )
        assert edit_resp.status_code == 200
        assert captured[0]["parameters"]["reference_task_type"] == "edit"
        assert captured[0]["parameters"]["ratio"] == "adaptive"
        assert captured[0]["parameters"]["duration"] == -1
        assert captured[0]["input"]["media"] == [
            {"type": "reference_video", "url": "https://cdn.example.com/base.mp4"},
            {"type": "reference_image", "url": "https://cdn.example.com/bottle.png"},
        ]

        # 2. Edit with non-adaptive ratio is rejected in strict mode
        bad_edit = await client.post(
            "/v1/videos",
            json={
                "model": "happywan",
                "task": "edit",
                "prompt": "Edit",
                "aspect_ratio": "16:9",
                "references": [
                    {
                        "type": "video",
                        "role": "base_video",
                        "url": "https://cdn.example.com/base.mp4",
                    }
                ],
            },
        )
        assert bad_edit.status_code == 400

        # 3. Extend allows only base_video and forces adaptive ratio
        extend_resp = await client.post(
            "/v1/videos",
            json={
                "model": "happywan",
                "task": "extend",
                "seconds": 10,
                "aspect_ratio": "adaptive",
                "references": [
                    {
                        "type": "video",
                        "role": "base_video",
                        "url": "https://cdn.example.com/clip.mp4",
                    }
                ],
            },
        )
        assert extend_resp.status_code == 200
        assert captured[1]["parameters"]["reference_task_type"] == "extend"
        assert captured[1]["parameters"]["duration"] == 10

        # 4. Mixing first_frame and reference_image is rejected
        mixed = await client.post(
            "/v1/videos",
            json={
                "model": "happywan",
                "task": "image_to_video",
                "prompt": "Mix",
                "references": [
                    {
                        "type": "image",
                        "role": "first_frame",
                        "url": "https://cdn.example.com/a.png",
                    },
                    {
                        "type": "image",
                        "role": "reference",
                        "url": "https://cdn.example.com/b.png",
                    },
                ],
            },
        )
        assert mixed.status_code == 400

        # 5. Unsupported parameters (seed, negative_prompt) are rejected
        bad_param = await client.post(
            "/v1/videos",
            json={"model": "happywan", "prompt": "Hello", "seed": 42},
        )
        assert bad_param.status_code == 400


async def test_unknown_task_status_and_delete_cancel(tmp_path: Path):
    canceled: list[str] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/services/aigc/video-generation/video-synthesis":
            return httpx.Response(
                200, json={"output": {"task_id": "ali-exp-1", "task_status": "PENDING"}}
            )
        if request.url.path == "/api/v1/tasks/ali-exp-1":
            # Verified live in eu-central-1: HTTP 200 with task_status UNKNOWN
            return httpx.Response(
                200,
                json={
                    "request_id": "req-unknown",
                    "output": {"task_id": "ali-exp-1", "task_status": "UNKNOWN"},
                },
            )
        if request.url.path == "/api/v1/tasks/ali-exp-1/cancel":
            canceled.append(request.url.path)
            return httpx.Response(200, json={"request_id": "req-cancel", "output": {}})
        return httpx.Response(404)

    app = create_app(
        make_settings(tmp_path),
        alibaba_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # Delete while queued calls best-effort cancel
        c1 = await client.post("/v1/videos", json={"model": "happywan", "prompt": "a"})
        d1 = await client.delete(f"/v1/videos/{c1.json()['id']}")
        assert d1.status_code == 200
        assert canceled == ["/api/v1/tasks/ali-exp-1/cancel"]

        # Polling UNKNOWN marks failed with task_expired
        c2 = await client.post("/v1/videos", json={"model": "happywan", "prompt": "b"})
        polled = await client.get(f"/v1/videos/{c2.json()['id']}")
        assert polled.json()["status"] == "failed"
        assert polled.json()["error"]["code"] == "task_expired"


async def test_native_alibaba_routes_register_jobs_and_reject_unknown_paths(
    tmp_path: Path,
):
    seen_headers: dict[str, str] = {}

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/services/aigc/video-generation/video-synthesis":
            seen_headers.update(dict(request.headers))
            return httpx.Response(
                200,
                json={
                    "request_id": "req-nat",
                    "output": {"task_id": "ali-native-1", "task_status": "PENDING"},
                },
            )
        if request.url.path == "/api/v1/tasks":
            return httpx.Response(200, json={"page_no": 1, "total_page": 0})
        return httpx.Response(404)

    app = create_app(
        make_settings(tmp_path),
        alibaba_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        resp = await client.post(
            "/v1/providers/alibaba/api/v1/services/aigc/video-generation/video-synthesis",
            json={"model": "happywan", "input": {"prompt": "Native test"}},
        )
        assert resp.status_code == 200
        assert seen_headers.get("x-dashscope-async") == "enable"
        body = resp.json()
        assert body["output"]["task_id"] == "ali-native-1"
        assert body["proxy"]["status_url"].startswith("/v1/videos/")

        tasks_list = await client.get("/v1/providers/alibaba/api/v1/tasks")
        assert tasks_list.status_code == 200

        blocked = await client.post(
            "/v1/providers/alibaba/api/v1/services/aigc/text-generation/generation",
            json={"model": "qwen-max"},
        )
        assert blocked.status_code == 404


async def test_alibaba_credential_healthcheck(tmp_path: Path):
    def ok_upstream(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/models"
        assert request.url.params["providers"] == "happywan"
        return httpx.Response(
            200,
            json={"code": None, "message": None, "success": True, "output": {"total": 2, "models": []}},
        )

    app_ok = create_app(
        make_settings(tmp_path),
        alibaba_transport=httpx.MockTransport(ok_upstream),
        validate_startup_credentials=True,
    )
    async with (
        app_ok.router.lifespan_context(app_ok),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_ok), base_url="http://test"
        ) as client,
    ):
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["providers"]["alibaba"]["status"] == "valid"

    def bad_ws_upstream(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "code": "BadRequest.IllegalEndpoint",
                "message": "Workspace endpoint is invalid.",
            },
        )

    app_bad = create_app(
        make_settings(tmp_path),
        alibaba_transport=httpx.MockTransport(bad_ws_upstream),
        validate_startup_credentials=True,
    )
    async with (
        app_bad.router.lifespan_context(app_bad),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_bad), base_url="http://test"
        ) as client,
    ):
        health = await client.get("/health")
        assert health.json()["providers"]["alibaba"]["status"] == "invalid"
        assert "BadRequest.IllegalEndpoint" in health.json()["providers"]["alibaba"]["message"]


async def test_image_base64_fallback_without_public_base_url(tmp_path: Path):
    captured: list[dict[str, Any]] = []
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            captured.append(json.loads(request.content.decode()))
            return httpx.Response(
                200, json={"output": {"task_id": "ali-b64-1", "task_status": "PENDING"}}
            )
        return httpx.Response(404)

    settings = make_settings(tmp_path, public_base_url=None)
    app = create_app(
        settings,
        alibaba_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # Put a PNG directly into MediaStore to simulate an upload_id
        media_dir = settings.media_dir
        media_dir.mkdir(parents=True, exist_ok=True)
        (media_dir / "sample.png").write_bytes(png_bytes)

        ok = await client.post(
            "/v1/videos",
            json={
                "model": "happywan",
                "task": "image_to_video",
                "references": [{"type": "image", "role": "first_frame", "upload_id": "sample.png"}],
            },
        )
        assert ok.status_code == 200
        assert captured[0]["input"]["media"][0]["type"] == "first_frame"
        assert captured[0]["input"]["media"][0]["url"].startswith("data:image/png;base64,")

        # Video upload without PUBLIC_BASE_URL fails cleanly
        (media_dir / "sample.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
        fail = await client.post(
            "/v1/videos",
            json={
                "model": "happywan",
                "task": "extend",
                "references": [{"type": "video", "role": "base_video", "upload_id": "sample.mp4"}],
            },
        )
        assert fail.status_code == 400
        assert fail.json()["error"]["code"] == "public_base_url_required"
