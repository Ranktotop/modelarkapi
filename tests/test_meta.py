"""Meta Model API (Muse Video 2) provider tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings
from modelark_proxy.ids import decode_video_id
from modelark_proxy.providers import provider_name_for
from modelark_proxy.providers.meta import meta_capabilities, meta_error

PNG_HEADER = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
MP4_HEADER = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
WAV_HEADER = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "meta_api_key": "LLM_1234567890_testsecret",
        "meta_base_url": "https://api.meta.ai/v1",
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
        ("muse-video-2.0", "meta"),
        ("openai/muse-video-2.0", "meta"),
        ("meta/muse-video-2.0", "meta"),
    ],
)
def test_muse_video_models_route_to_meta(model: str, provider: str):
    assert provider_name_for(model) == provider


def test_muse_video_capabilities_match_documented_limits():
    caps = meta_capabilities("muse-video-2.0").to_dict()
    assert caps["provider"] == "meta"
    assert caps["family"] == "muse-video-2.0"
    assert caps["launch_stage"] == "ga"
    assert caps["prompt"]["max_chars"] == 32_000
    assert caps["prompt"]["required"] is True
    assert caps["continuation"] == "video_extension"
    assert caps["parameters"]["resolution"]["values"] == ["720p"]
    assert caps["parameters"]["resolution"]["default"] == "720p"
    assert caps["parameters"]["seconds"]["values"][0] == 4
    assert caps["parameters"]["seconds"]["values"][-1] == 30
    assert caps["parameters"]["seconds"]["default"] == 10
    assert caps["parameters"]["aspect_ratio"]["values"] == [
        "16:9",
        "9:16",
        "4:3",
        "3:4",
        "1:1",
        "21:9",
    ]
    assert set(caps["tasks"]) == {
        "text_to_video",
        "image_to_video",
        "reference_to_video",
        "edit",
        "extend",
    }
    assert "first_last_frame" not in caps["tasks"]
    assert "generate_audio" not in caps["parameters"]
    assert "watermark" not in caps["parameters"]
    assert "seed" not in caps["parameters"]
    assert caps["provider_options"] == ["safety_identifier", "moderation"]


@pytest.mark.parametrize(
    ("status", "body", "expected_status", "expected_code"),
    [
        (
            401,
            {"error": {"type": "authentication_error", "code": "invalid_api_key", "message": "Unauthorized"}},
            503,
            "upstream_credentials_invalid",
        ),
        (
            402,
            {"error": {"type": "billing_error", "code": "billing_not_configured", "message": "Billing issue"}},
            402,
            "billing",
        ),
        (
            400,
            {"error": {"type": "invalid_request_error", "code": "content_policy_violation", "message": "Blocked"}},
            400,
            "content_policy",
        ),
        (
            429,
            {"error": {"type": "rate_limit_error", "code": "rate_limit_exceeded", "message": "Slow down"}},
            429,
            "rate_limited",
        ),
        (
            404,
            {"error": {"type": "invalid_request_error", "code": "model_not_found", "message": "No model"}},
            404,
            "model_unavailable",
        ),
        (
            404,
            {"error": {"type": "invalid_request_error", "code": "video_not_found", "message": "Missing video"}},
            404,
            "not_found",
        ),
        (
            403,
            {"error": {"type": "invalid_request_error", "code": "user_blocked", "message": "Blocked user"}},
            403,
            "upstream_forbidden",
        ),
        (
            413,
            {"error": {"type": "invalid_request_error", "code": "payload_too_large", "message": "Too big"}},
            413,
            "invalid_request",
        ),
        (
            400,
            {"error": {"type": "invalid_request_error", "code": None, "param": "duration", "message": "Bad duration"}},
            400,
            "invalid_request",
        ),
        (
            503,
            {"error": {"type": "server_error", "code": "service_overloaded", "message": "Busy"}},
            502,
            "upstream_error",
        ),
    ],
)
def test_meta_error_mapping(
    status: int, body: dict[str, Any], expected_status: int, expected_code: str
):
    err = meta_error(status, body)
    assert err.status == expected_status
    assert err.code == expected_code


async def test_unified_create_poll_download_fallback_and_delete(tmp_path: Path):
    seen_requests: list[tuple[str, str, dict[str, str], dict[str, Any] | None]] = []
    poll_states = iter(
        [
            {"id": "video_meta_1", "status": "queued", "progress": 0, "seconds": "6", "size": "1280x720"},
            {"id": "video_meta_1", "status": "in_progress", "progress": 0, "seconds": "6", "size": "1280x720"},
            {
                "id": "video_meta_1",
                "status": "completed",
                "progress": 100,
                "seconds": "6",
                "size": "1280x720",
            },
        ]
    )

    def upstream(request: httpx.Request) -> httpx.Response:
        body = (
            json.loads(request.content.decode())
            if request.content and request.headers.get("content-type", "").startswith("application/json")
            else None
        )
        seen_requests.append(
            (request.method, str(request.url), dict(request.headers), body)
        )
        if request.url.path == "/v1/videos" and request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "type": "video",
                    "id": "video_meta_1",
                    "object": "video",
                    "model": "muse-video-2.0",
                    "status": "queued",
                    "progress": 0,
                    "created_at": 1797465600,
                    "size": "1280x720",
                    "seconds": "6",
                },
            )
        if request.url.path == "/v1/videos/video_meta_1" and request.method == "GET":
            return httpx.Response(200, json=next(poll_states))
        if request.url.path == "/v1/videos/video_meta_1/content":
            return httpx.Response(
                200,
                content=b"ftypmp42-meta-video-bytes",
                headers={"content-type": "video/mp4"},
            )
        return httpx.Response(404, json={"error": {"code": "not_found", "message": "nope"}})

    settings = make_settings(tmp_path)
    app = create_app(
        settings,
        meta_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        created = await client.post(
            "/v1/videos",
            json={
                "model": "muse-video-2.0",
                "prompt": "A lighthouse keeper climbs spiral stairs at dawn.",
                "seconds": 6,
                "aspect_ratio": "16:9",
                "resolution": "720p",
                "provider_options": {
                    "meta": {"safety_identifier": "user-hash-42", "moderation": "auto"}
                },
            },
        )
        assert created.status_code == 200, created.text
        vid = created.json()["id"]

        # Verify upstream JSON payload & auth header
        method, url, headers, payload = seen_requests[0]
        assert method == "POST"
        assert url == "https://api.meta.ai/v1/videos"
        assert headers["authorization"] == "Bearer LLM_1234567890_testsecret"
        assert payload == {
            "model": "muse-video-2.0",
            "prompt": "A lighthouse keeper climbs spiral stairs at dawn.",
            "duration": 6,
            "ratio": "16:9",
            "resolution": "720p",
            "safety_identifier": "user-hash-42",
            "moderation": "auto",
        }

        r1 = await client.get(f"/v1/videos/{vid}")
        assert r1.json()["status"] == "queued"
        r2 = await client.get(f"/v1/videos/{vid}")
        assert r2.json()["status"] == "in_progress"
        r3 = await client.get(f"/v1/videos/{vid}")
        body3 = r3.json()
        assert body3["status"] == "completed"
        assert body3["progress"] == 100

        # Download served from local OutputStore
        dl = await client.get(f"/v1/videos/{vid}/content")
        assert dl.status_code == 200
        assert dl.content == b"ftypmp42-meta-video-bytes"

        # Last-frame endpoint is unsupported
        lf = await client.get(f"/v1/videos/{vid}/last-frame")
        assert lf.status_code == 404

        # Even if local output file is removed, fallback streams directly from Meta
        for p in (tmp_path / "outputs").rglob("*"):
            if p.is_file():
                p.unlink()
        dl_fallback = await client.get(f"/v1/videos/{vid}/content")
        assert dl_fallback.status_code == 200
        assert dl_fallback.content == b"ftypmp42-meta-video-bytes"

        # Delete removes local job cleanly
        deleted = await client.delete(f"/v1/videos/{vid}")
        assert deleted.status_code == 200
        after = await client.get(f"/v1/videos/{vid}")
        assert after.status_code == 404


async def test_references_upload_via_files_api_and_reuse_meta_video_id(tmp_path: Path):
    created_payloads: list[dict[str, Any]] = []
    file_uploads: list[tuple[str, bytes]] = []
    upload_counter = 0

    def upstream(request: httpx.Request) -> httpx.Response:
        nonlocal upload_counter
        if request.url.path == "/v1/files" and request.method == "POST":
            upload_counter += 1
            file_uploads.append((request.headers.get("content-type", ""), request.content))
            return httpx.Response(
                200,
                json={
                    "id": f"file-meta-{upload_counter}",
                    "object": "file",
                    "bytes": len(request.content),
                    "created_at": 1797465600,
                    "filename": "reference.png",
                    "purpose": "user_data",
                    "status": "uploaded",
                },
            )
        if request.url.path == "/v1/videos" and request.method == "POST":
            payload = json.loads(request.content.decode())
            created_payloads.append(payload)
            idx = len(created_payloads)
            return httpx.Response(
                200,
                json={
                    "type": "video",
                    "id": f"video_meta_{idx}",
                    "object": "video",
                    "model": "muse-video-2.0",
                    "status": "queued",
                    "progress": 0,
                    "seconds": str(payload.get("duration", 10)),
                    "size": "1280x720",
                },
            )
        if request.url.path == "/v1/videos/video_meta_1" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": "video_meta_1",
                    "status": "completed",
                    "progress": 100,
                    "seconds": "8",
                    "size": "1280x720",
                },
            )
        if request.url.path == "/v1/videos/video_meta_1/content":
            return httpx.Response(200, content=MP4_HEADER, headers={"content-type": "video/mp4"})
        return httpx.Response(404)

    app = create_app(
        make_settings(tmp_path),
        meta_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        # Upload local image + audio into proxy MediaStore
        up_img = await client.post(
            "/v1/media/references",
            files={"files": ("cat.png", PNG_HEADER, "image/png")},
        )
        assert up_img.status_code == 200, up_img.text
        img_id = up_img.json()["data"][0]["id"]

        up_aud = await client.post(
            "/v1/media/references",
            files={"files": ("voice.wav", WAV_HEADER, "audio/wav")},
        )
        assert up_aud.status_code == 200, up_aud.text
        aud_id = up_aud.json()["data"][0]["id"]

        # 1) Reference-to-video mixing uploaded upload_id, own media url, and external https URL
        aud_url = up_aud.json()["data"][0]["url"]
        res1 = await client.post(
            "/v1/videos",
            json={
                "model": "muse-video-2.0",
                "task": "reference_to_video",
                "prompt": "The cat from @Image1 visits @Image2 and speaks with @Audio1.",
                "seconds": 8,
                "references": [
                    {"type": "image", "role": "reference", "upload_id": img_id},
                    {"type": "image", "role": "reference", "url": "https://cdn.example.com/bar.png"},
                    {"type": "audio", "role": "reference", "url": aud_url},
                ],
            },
        )
        assert res1.status_code == 200, res1.text
        vid1 = res1.json()["id"]
        assert len(file_uploads) == 2
        # Verify purpose + expires_after sent before file part
        for _, raw_body in file_uploads:
            assert b'name="purpose"' in raw_body
            assert b"user_data" in raw_body
            assert b'name="expires_after[anchor]"' in raw_body
            assert b"created_at" in raw_body
            assert b'name="expires_after[seconds]"' in raw_body
            assert raw_body.index(b'name="purpose"') < raw_body.index(b'name="file"')
        assert created_payloads[0]["reference_images"] == [
            {"file_id": "file-meta-1"},
            {"image_url": "https://cdn.example.com/bar.png"},
        ]
        assert created_payloads[0]["reference_audios"] == [{"file_id": "file-meta-2"}]

        # Complete job 1 so it can be continued via video_id without re-uploading
        poll1 = await client.get(f"/v1/videos/{vid1}")
        assert poll1.json()["status"] == "completed"

        # 2) Extend using previous completed Meta job -> sends previous_video.video_id directly!
        res2 = await client.post(
            "/v1/videos",
            json={
                "model": "muse-video-2.0",
                "task": "extend",
                "prompt": "Continue from the previous video as the cook enters.",
                "seconds": 6,
                "references": [
                    {"type": "video", "role": "base_video", "task_id": vid1},
                    {"type": "image", "role": "reference", "url": "https://cdn.example.com/cook.png"},
                ],
            },
        )
        assert res2.status_code == 200, res2.text
        assert created_payloads[1]["previous_video"] == {"video_id": "video_meta_1"}
        assert created_payloads[1]["reference_images"] == [
            {"image_url": "https://cdn.example.com/cook.png"}
        ]
        assert "reference_videos" not in created_payloads[1]

        # 3) Edit puts base_video first in reference_videos
        res3 = await client.post(
            "/v1/videos",
            json={
                "model": "muse-video-2.0",
                "task": "edit",
                "prompt": "Restyle @Video1 in watercolor.",
                "seconds": 8,
                "references": [
                    {"type": "video", "role": "reference", "url": "https://cdn.example.com/motion.mp4"},
                    {"type": "video", "role": "base_video", "task_id": vid1},
                ],
            },
        )
        assert res3.status_code == 200, res3.text
        assert created_payloads[2]["reference_videos"] == [
            {"video_id": "video_meta_1"},
            {"video_url": "https://cdn.example.com/motion.mp4"},
        ]


async def test_failed_job_preserves_error_details(tmp_path: Path):
    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/videos" and request.method == "POST":
            return httpx.Response(200, json={"id": "video_fail_1", "status": "queued"})
        if request.url.path == "/v1/videos/video_fail_1":
            return httpx.Response(
                200,
                json={
                    "id": "video_fail_1",
                    "status": "failed",
                    "error": {
                        "code": "content_policy_violation",
                        "message": "Blocked by safety policy",
                        "retryable": False,
                        "block_reasons": [
                            {"rule": "known_entity", "content_type": "known_character"}
                        ],
                    },
                },
            )
        return httpx.Response(404)

    app = create_app(
        make_settings(tmp_path),
        meta_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        created = await client.post(
            "/v1/videos",
            json={"model": "muse-video-2.0", "prompt": "Blocked prompt"},
        )
        vid = created.json()["id"]
        polled = await client.get(f"/v1/videos/{vid}")
        body = polled.json()
        assert body["status"] == "failed"
        assert body["error"]["code"] == "content_policy_violation"
        assert "Blocked by safety policy" in body["error"]["message"]


async def test_validation_rejects_invalid_params_and_provider_options(tmp_path: Path):
    app = create_app(
        make_settings(tmp_path),
        meta_transport=httpx.MockTransport(lambda req: httpx.Response(500)),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        # Unsupported resolution (only 720p)
        bad_res = await client.post(
            "/v1/videos",
            json={"model": "muse-video-2.0", "prompt": "hi", "resolution": "1080p"},
        )
        assert bad_res.status_code == 400

        # Unsupported duration (< 4)
        bad_dur = await client.post(
            "/v1/videos",
            json={"model": "muse-video-2.0", "prompt": "hi", "seconds": 2},
        )
        assert bad_dur.status_code == 400

        # Unknown provider_options.meta key
        bad_opt = await client.post(
            "/v1/videos",
            json={
                "model": "muse-video-2.0",
                "prompt": "hi",
                "provider_options": {"meta": {"unknown_flag": True}},
            },
        )
        assert bad_opt.status_code == 400

        # Overly long safety_identifier (> 64 chars)
        bad_sid = await client.post(
            "/v1/videos",
            json={
                "model": "muse-video-2.0",
                "prompt": "hi",
                "provider_options": {"meta": {"safety_identifier": "x" * 65}},
            },
        )
        assert bad_sid.status_code == 400


async def test_native_routes_and_litellm_and_health_checks(tmp_path: Path):
    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={"data": [{"id": "muse-video-2.0", "object": "model", "owned_by": "meta"}]},
            )
        if request.url.path == "/v1/videos" and request.method == "GET":
            return httpx.Response(
                200, json={"object": "list", "data": [], "has_more": False, "cursor": None}
            )
        if request.url.path == "/v1/videos" and request.method == "POST":
            return httpx.Response(
                200,
                json={"id": "video_native_1", "status": "queued", "model": "muse-video-2.0"},
            )
        if request.url.path == "/v1/files/file-123" and request.method == "DELETE":
            return httpx.Response(200, json={"id": "file-123", "deleted": True})
        return httpx.Response(404)

    app = create_app(
        make_settings(tmp_path),
        meta_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=True,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["providers"]["meta"]["status"] == "valid"

        models = await client.get("/v1/models")
        ids = [m["id"] for m in models.json()["data"]]
        assert "muse-video-2.0" in ids

        litellm = await client.get("/v1/litellm/config")
        assert litellm.status_code == 200
        assert "muse-video-2.0" in litellm.text
        assert "0.08" in litellm.text

        # Native POST registers a proxy job
        nat_create = await client.post(
            "/v1/providers/meta/videos",
            json={"model": "muse-video-2.0", "prompt": "Native test"},
        )
        assert nat_create.status_code == 200
        assert nat_create.json()["id"] == "video_native_1"
        assert decode_video_id(nat_create.json()["proxy"]["id"]).startswith("vid-meta-")

        # Native GET with /v1 prefix also works
        nat_list = await client.get("/v1/providers/meta/v1/videos?limit=1")
        assert nat_list.status_code == 200
        assert nat_list.json()["object"] == "list"

        # Native DELETE allowed for /files/{id}, disallowed for /videos/{id}
        nat_del_file = await client.delete("/v1/providers/meta/files/file-123")
        assert nat_del_file.status_code == 200
        assert nat_del_file.json()["deleted"] is True

        nat_del_vid = await client.delete("/v1/providers/meta/videos/video_native_1")
        assert nat_del_vid.status_code == 405

        # Blocked non-allowlisted path
        nat_bad = await client.get("/v1/providers/meta/secret/path")
        assert nat_bad.status_code == 404


async def test_credential_check_marks_invalid_when_rejected(tmp_path: Path):
    def rejected(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"error": {"type": "authentication_error", "code": "invalid_api_key", "message": "Bad key"}},
        )

    app = create_app(
        make_settings(tmp_path),
        meta_transport=httpx.MockTransport(rejected),
        validate_startup_credentials=True,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        health = await client.get("/health")
        assert health.json()["providers"]["meta"]["status"] == "invalid"
