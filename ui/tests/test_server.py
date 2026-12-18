from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from server import UISettings, _SuccessfulHealthCheckFilter, create_app


def _access_record(path: str, status_code: int) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1234", "GET", path, "1.1", status_code),
        None,
    )


def test_access_log_filter_hides_only_successful_health_checks():
    access_filter = _SuccessfulHealthCheckFilter()

    assert access_filter.filter(_access_record("/health", 200)) is False
    assert access_filter.filter(_access_record("/health?full=true", 204)) is False
    assert access_filter.filter(_access_record("/health", 500)) is True
    assert access_filter.filter(_access_record("/api/session", 200)) is True


@pytest.fixture
def ui_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> UISettings:
    monkeypatch.setenv("UI_AUTH_DISABLED", "true")
    settings = UISettings()
    settings.proxy_url = "https://proxy.example/v1"
    settings.proxy_key = "proxy-test"
    settings.password = ""
    settings.auth_disabled = True
    settings.session_secret = ""
    settings.cookie_secure = False
    settings.db_path = tmp_path / "ui.db"
    settings.poll_interval_seconds = 3600
    settings.cleanup_interval_seconds = 3600
    settings.job_ttl_seconds = 86_400
    return settings


def proxy_transport(captured: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        path = request.url.path
        if request.method == "GET" and path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {
                            "id": "dreamina-seedance-2-0-260128",
                            "object": "model",
                            "name": "Seedance 2.0",
                            "capabilities": {
                                "resolutions": ["480p", "720p", "1080p", "4k"],
                                "ratios": ["adaptive", "16:9"],
                                "durations": [-1, 4, 5],
                                "defaults": {
                                    "resolution": "720p",
                                    "ratio": "adaptive",
                                    "duration": 5,
                                },
                            },
                        },
                        {
                            "id": "dreamina-seedance-2-0-fast-260128",
                            "object": "model",
                            "name": "Seedance 2.0 Fast",
                            "capabilities": {
                                "resolutions": ["480p", "720p"],
                                "ratios": ["adaptive", "16:9"],
                                "durations": [-1, 4, 5],
                                "defaults": {
                                    "resolution": "720p",
                                    "ratio": "adaptive",
                                    "duration": 5,
                                },
                            },
                        },
                    ],
                },
            )
        if request.method == "POST" and path.endswith("/videos"):
            return httpx.Response(
                200,
                json={
                    "id": "cgt-ui-1",
                    "status": "queued",
                    "created_at": 100,
                    "model": "seedance",
                },
            )
        if request.method == "GET" and path.endswith("/videos/cgt-ui-1"):
            return httpx.Response(
                200,
                json={
                    "id": "cgt-ui-1",
                    "status": "completed",
                    "created_at": 100,
                    "last_frame_available": True,
                },
            )
        if request.method == "GET" and path.endswith("/content"):
            return httpx.Response(
                200, content=b"video-data", headers={"content-type": "video/mp4"}
            )
        if request.method == "DELETE":
            return httpx.Response(200, json={"id": "cgt-ui-1", "status": "failed"})
        return httpx.Response(404, json={"error": "not_found"})

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_ui_config_exposes_proxy_model_options(ui_settings: UISettings):
    app = create_app(
        ui_settings,
        proxy_transport=proxy_transport([]),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        response = await client.get("/api/config")

    assert response.status_code == 200
    config = response.json()
    assert [model["label"] for model in config["models"]] == [
        "Seedance 2.0",
        "Seedance 2.0 Fast",
    ]
    assert config["models"][0]["capabilities"]["resolutions"] == [
        "480p",
        "720p",
        "1080p",
        "4k",
    ]


@pytest.mark.asyncio
async def test_ui_config_preserves_proxy_credential_error(ui_settings: UISettings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={
                "error": {
                    "message": "ModelArk credentials are currently invalid: "
                    "ARK_API_KEY was rejected with HTTP 401",
                    "code": "upstream_credentials_invalid",
                }
            },
        )

    app = create_app(
        ui_settings,
        proxy_transport=httpx.MockTransport(handler),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        response = await client.get("/api/config")

    assert response.status_code == 503
    assert "ARK_API_KEY" in response.json()["detail"]


@pytest.mark.asyncio
async def test_ui_creates_tracks_and_streams_job(ui_settings: UISettings):
    captured: list[httpx.Request] = []
    app = create_app(
        ui_settings,
        proxy_transport=proxy_transport(captured),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        created = await client.post(
            "/api/videos",
            headers={"X-UI-Request": "1"},
            json={
                "model": "seedance",
                "ui_mode": "text",
                "prompt": "A small test scene",
                "duration": 4,
            },
        )
        assert created.status_code == 200
        assert created.json()["provider"]["status"] == "queued"

        status = await client.get("/api/videos/cgt-ui-1")
        assert status.json()["provider"]["status"] == "completed"

        jobs = await client.get("/api/videos")
        assert jobs.json()["data"][0]["prompt"] == "A small test scene"

        content = await client.get("/api/videos/cgt-ui-1/content")
        assert content.content == b"video-data"
        assert content.headers["content-type"].startswith("video/mp4")

    assert captured[0].headers["authorization"] == "Bearer proxy-test"


@pytest.mark.asyncio
async def test_ui_health_reports_the_baked_image_version(
    ui_settings: UISettings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("APP_VERSION", "0.0.42")
    app = create_app(
        ui_settings,
        proxy_transport=proxy_transport([]),
        static_dir=Path("/does-not-exist"),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://studio"
    ) as client:
        health = await client.get("/health")

    assert health.json() == {"status": "ok", "version": "0.0.42"}


@pytest.mark.asyncio
async def test_ui_keeps_ui_only_fields_out_of_the_proxy_request(
    ui_settings: UISettings,
):
    captured: list[httpx.Request] = []
    app = create_app(
        ui_settings,
        proxy_transport=proxy_transport(captured),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        await client.post(
            "/api/videos",
            headers={"X-UI-Request": "1"},
            json={
                "model": "seedance",
                "ui_mode": "multimodal",
                "ui_references": [{"filename": "clip.mp4", "kind": "video"}],
                "prompt": "A small test scene",
            },
        )
        jobs = await client.get("/api/videos")

    video_req = next(req for req in captured if req.method == "POST" and req.url.path.endswith("/videos"))
    upstream = json.loads(video_req.content)
    assert "ui_mode" not in upstream
    assert "ui_references" not in upstream
    assert upstream["prompt"] == "A small test scene"

    stored = jobs.json()["data"][0]["request"]
    assert stored["ui_mode"] == "multimodal"
    assert stored["ui_references"] == [{"filename": "clip.mp4", "kind": "video"}]


@pytest.mark.asyncio
async def test_ui_rejects_unauthenticated_api_calls(
    ui_settings: UISettings, tmp_path: Path
):
    ui_settings.password = "correct horse battery staple"
    ui_settings.username = "studio-owner"
    ui_settings.auth_disabled = False
    ui_settings.session_secret = "x" * 32
    ui_settings.db_path = tmp_path / "authenticated.db"
    app = create_app(
        ui_settings,
        proxy_transport=proxy_transport([]),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        denied = await client.get("/api/videos")
        assert denied.status_code == 401

        bad_login = await client.post(
            "/api/login", json={"username": "studio-owner", "password": "wrong"}
        )
        assert bad_login.status_code == 401

        login = await client.post(
            "/api/login",
            json={
                "username": "studio-owner",
                "password": "correct horse battery staple",
            },
        )
        assert login.status_code == 200
        assert "httponly" in login.headers["set-cookie"].lower()

        allowed = await client.get("/api/videos")
        assert allowed.status_code == 200
        assert allowed.headers["x-frame-options"] == "DENY"
        assert allowed.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_ui_rate_limits_failed_logins(ui_settings: UISettings, tmp_path: Path):
    ui_settings.username = "studio-owner"
    ui_settings.password = "correct horse battery staple"
    ui_settings.auth_disabled = False
    ui_settings.session_secret = "x" * 32
    ui_settings.login_max_attempts = 3
    ui_settings.login_window_seconds = 900
    ui_settings.db_path = tmp_path / "rate-limited.db"
    app = create_app(
        ui_settings,
        proxy_transport=proxy_transport([]),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        for _ in range(3):
            denied = await client.post(
                "/api/login", json={"username": "studio-owner", "password": "wrong"}
            )
            assert denied.status_code == 401
        limited = await client.post(
            "/api/login",
            json={
                "username": "studio-owner",
                "password": "correct horse battery staple",
            },
        )
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0


@pytest.mark.asyncio
async def test_ui_accepts_many_parallel_job_submissions(ui_settings: UISettings):
    active = 0
    max_active = 0
    counter = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, max_active, counter
        if request.method != "POST":
            return httpx.Response(404, json={"error": "not_found"})
        counter += 1
        task_number = counter
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.05)
        active -= 1
        return httpx.Response(
            200,
            json={
                "id": f"cgt-ui-parallel-{task_number}",
                "status": "queued",
                "created_at": 100 + task_number,
            },
        )

    app = create_app(
        ui_settings,
        proxy_transport=httpx.MockTransport(handler),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        responses = await asyncio.gather(
            *(
                client.post(
                    "/api/videos",
                    headers={"X-UI-Request": "1"},
                    json={
                        "model": "seedance",
                        "ui_mode": "text",
                        "prompt": f"Parallel UI scene {index}",
                        "duration": 4,
                    },
                )
                for index in range(24)
            )
        )
        jobs = await client.get("/api/videos")

    assert all(response.status_code == 200 for response in responses)
    assert len(jobs.json()["data"]) == 24
    assert max_active >= 12


@pytest.mark.asyncio
async def test_background_status_polling_is_bounded_and_parallel(
    ui_settings: UISettings,
):
    active_status = 0
    max_active_status = 0
    counter = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active_status, max_active_status, counter
        if request.method == "POST":
            counter += 1
            return httpx.Response(
                200,
                json={
                    "id": f"cgt-poll-{counter}",
                    "status": "queued",
                    "created_at": 100 + counter,
                },
            )
        if request.method == "GET":
            active_status += 1
            max_active_status = max(max_active_status, active_status)
            await asyncio.sleep(0.04)
            active_status -= 1
            return httpx.Response(
                200,
                json={
                    "id": request.url.path.rsplit("/", 1)[-1],
                    "status": "completed",
                    "created_at": 100,
                },
            )
        return httpx.Response(200, json={"status": "failed"})

    ui_settings.poll_interval_seconds = 1
    ui_settings.poll_concurrency = 8
    app = create_app(
        ui_settings,
        proxy_transport=httpx.MockTransport(handler),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        await asyncio.gather(
            *(
                client.post(
                    "/api/videos",
                    headers={"X-UI-Request": "1"},
                    json={
                        "model": "seedance",
                        "ui_mode": "text",
                        "prompt": f"Polling scene {index}",
                    },
                )
                for index in range(18)
            )
        )
        await asyncio.sleep(1.2)
        jobs = (await client.get("/api/videos")).json()["data"]

    assert max_active_status == 8
    assert all(job["provider"]["status"] == "completed" for job in jobs)


@pytest.mark.asyncio
async def test_ui_tracks_litellm_style_video_ids(ui_settings: UISettings):
    # Proxy IDs are base64 and may end in "=" padding.
    video_id = "video_bGl0ZWxsbTpjdXN0b21fbGxtX3Byb3ZpZGVyOm9wZW5haTttb2RlbF9pZDpzZWVkYW5jZTt2aWRlb19pZDpjZ3QtMQ=="
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        status = "queued" if request.method == "POST" else "completed"
        return httpx.Response(
            200, json={"id": video_id, "status": status, "created_at": 100}
        )

    app = create_app(
        ui_settings,
        proxy_transport=httpx.MockTransport(handler),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        created = await client.post(
            "/api/videos",
            headers={"X-UI-Request": "1"},
            json={"model": "seedance", "ui_mode": "text", "prompt": "Scene"},
        )
        status = await client.get(f"/api/videos/{quote(video_id, safe='')}")
        jobs = await client.get("/api/videos")

    assert created.json()["id"] == video_id
    assert status.json()["provider"]["status"] == "completed"
    assert jobs.json()["data"][0]["id"] == video_id
    assert captured[-1].url.path == f"/v1/videos/{video_id}"


@pytest.mark.asyncio
async def test_ui_exposes_prompt_guides(ui_settings: UISettings):
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {
                            "id": "veo-3.1-generate-001",
                            "name": "Veo 3.1",
                            "capabilities": {},
                            "links": {"prompt_guide": "/v1/prompt-guides/veo_3_1"},
                        },
                        {"id": "kling-3.0", "name": "Kling 3.0", "capabilities": {}},
                    ],
                },
            )
        if request.url.path.endswith("/prompt-guides/veo_3_1"):
            return httpx.Response(
                200,
                json={"id": "veo_3_1", "title": "Veo 3.1 Guide", "markdown": "# Veo"},
            )
        return httpx.Response(404, json={"error": {"message": "missing"}})

    app = create_app(
        ui_settings,
        proxy_transport=httpx.MockTransport(handler),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        config = await client.get("/api/config")
        guide = await client.get("/api/prompt-guides/veo_3_1")
        missing = await client.get("/api/prompt-guides/unknown")

    assert [m["prompt_guide"] for m in config.json()["models"]] == ["veo_3_1", None]
    assert guide.json() == {"id": "veo_3_1", "title": "Veo 3.1 Guide", "markdown": "# Veo"}
    assert captured[-2].headers["accept"] == "application/json"
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_ui_exposes_the_litellm_export(ui_settings: UISettings):
    captured: list[httpx.Request] = []
    responses = [
        httpx.Response(200, text="model_list:\n- model_name: veo_31_api\n"),
        httpx.Response(401, json={"error": {"message": "Invalid proxy key"}}),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/litellm/config"):
            captured.append(request)
            return responses.pop(0)
        return httpx.Response(200, json={"object": "list", "data": []})

    app = create_app(
        ui_settings,
        proxy_transport=httpx.MockTransport(handler),
        static_dir=Path("/does-not-exist"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as client,
    ):
        export = await client.get("/api/litellm-config")
        failed = await client.get("/api/litellm-config")

    assert export.json() == {"yaml": "model_list:\n- model_name: veo_31_api\n"}
    assert captured[0].url.params["format"] == "yaml"
    assert failed.status_code == 401
    assert failed.json()["error"]["message"] == "Invalid proxy key"


@pytest.mark.asyncio
async def test_ui_forwards_assets_effects_and_content_variants(ui_settings: UISettings):
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        path = request.url.path
        if path.endswith("/content"):
            return httpx.Response(200, content=b"mp3", headers={"content-type": "audio/mpeg"})
        if path.endswith("/providers/kling/effects"):
            return httpx.Response(200, json={"object": "list", "data": [{"id": "hug_pro", "images": 2}]})
        if path.endswith("/assets") and request.method == "POST":
            return httpx.Response(200, json={"id": "asset-kling-element-task-E1", "status": "processing"})
        if path.endswith("/assets"):
            return httpx.Response(200, json={"object": "list", "data": [{"id": "asset-kling-voice-1"}]})
        if request.method == "DELETE":
            return httpx.Response(200, json={"id": "asset-kling-voice-1", "deleted": True})
        return httpx.Response(200, json={"id": "asset-kling-voice-1", "status": "ready"})

    app = create_app(ui_settings, proxy_transport=httpx.MockTransport(handler), static_dir=Path("/does-not-exist"))
    headers = {"X-UI-Request": "1"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://studio") as client,
    ):
        audio = await client.get("/api/videos/vid-1/content", params={"variant": "audio", "format": "wav", "output": 1})
        effects = await client.get("/api/kling/effects")
        listed = await client.get("/api/assets", params={"type": "voice", "scope": "preset"})
        created = await client.post("/api/assets", headers=headers, json={"provider": "kling", "type": "element"})
        fetched = await client.get("/api/assets/asset-kling-voice-1")
        deleted = await client.delete("/api/assets/asset-kling-voice-1", headers=headers)

    assert audio.content == b"mp3"
    content_call = next(r for r in captured if r.url.path.endswith("/content"))
    assert dict(content_call.url.params) == {"variant": "audio", "format": "wav", "output": "1"}
    assert effects.json()["data"][0]["id"] == "hug_pro"
    list_call = next(r for r in captured if r.url.path.endswith("/assets") and r.method == "GET")
    assert dict(list_call.url.params) == {"provider": "kling", "type": "voice", "scope": "preset"}
    assert listed.json()["data"][0]["id"] == "asset-kling-voice-1"
    assert created.json()["status"] == "processing"
    assert fetched.json()["status"] == "ready"
    assert deleted.json()["deleted"] is True


@pytest.mark.asyncio
async def test_image_routes_stay_isolated_from_video_feed(ui_settings: UISettings):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path.endswith("/videos"):
            return httpx.Response(200, json={"id": "vid-1", "status": "queued"})
        if request.method == "POST" and path.endswith("/images"):
            return httpx.Response(200, json={"id": "img-1", "status": "completed"})
        if request.method == "GET" and path.endswith("/images/img-1/content"):
            return httpx.Response(200, content=b"\x89PNG-fake", headers={"content-type": "image/png"})
        if request.method == "DELETE" and path.endswith("/images/img-1"):
            return httpx.Response(200, json={"id": "img-1", "deleted": True})
        return httpx.Response(404)

    app = create_app(ui_settings, proxy_transport=httpx.MockTransport(handler), static_dir=Path("/does-not-exist"))
    headers = {"X-UI-Request": "1"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://studio") as client,
    ):
        v = await client.post("/api/videos", headers=headers, json={"model": "happywan", "prompt": "a video"})
        i = await client.post("/api/images", headers=headers, json={"model": "muse-image-2.0", "prompt": "a photo"})
        assert v.status_code == 200
        assert i.status_code == 200
        assert i.json()["modality"] == "image"

        videos = (await client.get("/api/videos")).json()["data"]
        images = (await client.get("/api/images")).json()["data"]
        assert [item["id"] for item in videos] == ["vid-1"]
        assert [item["id"] for item in images] == ["img-1"]

        png = await client.get("/api/images/img-1/content")
        assert png.status_code == 200
        assert png.content == b"\x89PNG-fake"

        removed = await client.delete("/api/images/img-1", headers=headers)
        assert removed.status_code == 200
        assert (await client.get("/api/images")).json()["data"] == []


@pytest.mark.asyncio
async def test_pwa_manifest_and_service_worker_headers(
    ui_settings: UISettings, tmp_path: Path
):
    static = tmp_path / "static"
    static.mkdir()
    (static / "manifest.webmanifest").write_text('{"name":"AI Studio"}', encoding="utf-8")
    (static / "sw.js").write_text("self.addEventListener('fetch', () => {});", encoding="utf-8")

    ui_settings.password = "correct horse battery staple"
    ui_settings.username = "studio-owner"
    ui_settings.auth_disabled = False
    ui_settings.session_secret = "x" * 32
    ui_settings.db_path = tmp_path / "pwa.db"
    app = create_app(ui_settings, proxy_transport=proxy_transport([]), static_dir=static)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://studio") as client,
    ):
        manifest = await client.get("/manifest.webmanifest")
        sw = await client.get("/sw.js")

    assert manifest.status_code == 200
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert manifest.headers["cache-control"] == "no-cache"
    assert sw.status_code == 200
    assert sw.headers["cache-control"] == "no-cache, no-store, must-revalidate"
    assert sw.headers["service-worker-allowed"] == "/"
    assert "worker-src 'self'" in sw.headers["content-security-policy"]
    assert "manifest-src 'self'" in sw.headers["content-security-policy"]


@pytest.mark.asyncio
async def test_multi_user_job_isolation_and_vault_proxy(
    ui_settings: UISettings, tmp_path: Path
):
    from modelark_proxy.app import create_app as create_proxy_app
    from modelark_proxy.config import Settings as ProxySettings

    def meta_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": [{"id": "muse-video-2.0"}]})
        if request.method == "POST" and request.url.path.endswith("/videos"):
            return httpx.Response(
                200,
                json={"id": "meta-vid-admin", "object": "video", "status": "completed", "model": "muse-video-2.0"},
            )
        return httpx.Response(200, json={"object": "list", "data": []})

    proxy_settings = ProxySettings(
        proxy_api_key="p" * 36,
        require_proxy_api_key=True,
        vault_master_key="v" * 40,
        meta_api_key="admin-env-meta-key",
        provider_job_db=tmp_path / "proxy-jobs.db",
        asset_job_db=tmp_path / "asset-jobs.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    proxy_app = create_proxy_app(
        proxy_settings,
        meta_transport=httpx.MockTransport(meta_handler),
        validate_startup_credentials=False,
    )

    ui_settings.proxy_url = "http://proxy/v1"
    ui_settings.proxy_key = proxy_settings.proxy_api_key
    ui_settings.username = "owner"
    ui_settings.password = "owner-super-secret-password"
    ui_settings.auth_disabled = False
    ui_settings.session_secret = "s" * 40
    ui_settings.cookie_secure = False
    ui_settings.db_path = tmp_path / "multi-ui.db"

    ui_app = create_app(
        ui_settings,
        proxy_transport=httpx.ASGITransport(app=proxy_app),
        static_dir=Path("/does-not-exist"),
    )
    csrf = {"X-UI-Request": "1"}

    async with (
        proxy_app.router.lifespan_context(proxy_app),
        ui_app.router.lifespan_context(ui_app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=ui_app), base_url="http://studio") as admin_client,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=ui_app), base_url="http://studio") as guest_client,
    ):
        # Owner logs in & creates guest user (cost-isolated by default)
        r = await admin_client.post(
            "/api/login",
            json={"username": "owner", "password": "owner-super-secret-password"},
        )
        assert r.status_code == 200
        assert r.json()["user"]["role"] == "admin"

        # Owner creates a video job
        v = await admin_client.post(
            "/api/videos",
            headers=csrf,
            json={"model": "muse-video-2.0", "prompt": "owner clip"},
        )
        assert v.status_code == 200
        owner_vid_id = v.json()["id"]

        # Owner creates guest account
        g_create = await admin_client.post(
            "/api/admin/users",
            headers=csrf,
            json={"username": "gast", "password": "gast-password-123"},
        )
        assert g_create.status_code == 200
        assert g_create.json()["allow_env_fallback"] is False

        # Guest logs in
        g_login = await guest_client.post(
            "/api/login",
            json={"username": "gast", "password": "gast-password-123"},
        )
        assert g_login.status_code == 200
        assert g_login.json()["user"]["role"] == "user"

        # Guest sees ZERO models (owner's ENV key isolated) and ZERO jobs (owner's video isolated)
        assert (await guest_client.get("/api/config")).json()["models"] == []
        assert (await guest_client.get("/api/videos")).json()["data"] == []
        assert (await guest_client.get(f"/api/videos/{owner_vid_id}/content")).status_code == 404
        assert (await guest_client.get("/api/admin/users")).status_code == 403

        # Guest saves their own Meta key via UI Settings -> immediately unlocks Meta model!
        saved = await guest_client.put(
            "/api/settings/providers/meta",
            headers=csrf,
            json={"fields": {"meta_api_key": "gast-own-meta-key"}},
        )
        assert saved.status_code == 200
        assert any(
            m["id"] == "muse-video-2.0"
            for m in (await guest_client.get("/api/config")).json()["models"]
        )

        # Guest creates their own REST+MCP token
        tok = await guest_client.post(
            "/api/settings/tokens",
            headers=csrf,
            json={"name": "Mein MCP", "scopes": ["rest", "mcp"]},
        )
        assert tok.status_code == 200
        assert tok.json()["token"].startswith("msk_")
