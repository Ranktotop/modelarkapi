"""Kling 4.5 Preview tests (T2V, I2V, First+Last Frame, Draft-to-Video)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from kling_helpers import strip_external

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings
from modelark_proxy.providers.kling.models import canonical_model, kling_capabilities

RESULT_URL = "https://v1-kling.klingai.com/result/kling45.mp4"
VIDEO = b"\x00\x00\x00\x20ftypisomkling45-video"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PNG_URI = "data:image/png;base64," + base64.b64encode(PNG).decode()
PNG_B64 = base64.b64encode(PNG).decode()


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        proxy_api_key=None,
        require_proxy_api_key=False,
        kling_api_key="kling-key",
        media_dir=tmp_path / "media",
        asset_job_db=tmp_path / "asset-jobs.db",
        provider_job_db=tmp_path / "provider-jobs.db",
        output_dir=tmp_path / "outputs",
        provider_status_min_interval_seconds=0,
    )


@pytest.mark.parametrize(
    "alias",
    ["kling-4.5-preview", "kling-4.5", "kling-v4-5", "kling-v4-5-preview"],
)
def test_kling_45_aliases(alias: str):
    assert canonical_model(alias) == "kling-4.5-preview"


def test_kling_45_capabilities_match_documented_specs():
    caps = kling_capabilities("kling-4.5-preview").to_dict()
    assert caps["provider"] == "kling"
    assert caps["family"] == "kling-4.5-preview"
    assert caps["launch_stage"] == "preview"
    assert caps["prompt"]["max_chars"] == 52_000
    assert caps["parameters"]["resolution"]["values"] == ["480p", "1080p"]
    assert caps["parameters"]["resolution"]["default"] == "1080p"
    assert caps["parameters"]["seconds"]["values"][0] == "auto"
    assert caps["parameters"]["seconds"]["values"][1] == 3
    assert caps["parameters"]["seconds"]["values"][-1] == 45
    assert caps["parameters"]["seconds"]["default"] == 5
    assert caps["parameters"]["aspect_ratio"]["values"] == [
        "adaptive",
        "21:9",
        "16:9",
        "4:3",
        "1:1",
        "3:4",
        "9:16",
    ]
    assert caps["parameters"]["aspect_ratio"]["default"] == "adaptive"
    assert "quality" not in caps["parameters"]
    assert "negative_prompt" not in caps["parameters"]
    assert "generate_audio" not in caps["parameters"]
    assert set(caps["tasks"]) == {"text_to_video", "image_to_video", "first_last_frame"}
    assert caps["tasks"]["image_to_video"]["prompt_required"] is True
    assert caps["tasks"]["first_last_frame"]["prompt_required"] is True
    assert caps["features"] == {"watermark": True, "draft": True}
    assert caps["provider_options"] == ["prompt_mode"]
    assert caps["native_fields"] == ["draft_task_id"]


async def test_kling_45_t2v_i2v_first_last_and_draft_to_video(tmp_path: Path):
    seen: list[tuple[str, str, dict[str, Any] | None]] = []
    task_counter = 0

    def upstream(request: httpx.Request) -> httpx.Response:
        nonlocal task_counter
        if request.url.host == "v1-kling.klingai.com":
            return httpx.Response(200, content=VIDEO, headers={"content-type": "video/mp4"})
        body = json.loads(request.content.decode()) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "POST":
            task_counter += 1
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "SUCCEED",
                    "data": {"id": f"k45-task-{task_counter}", "status": "submitted"},
                },
            )
        if request.url.path == "/tasks":
            tid = request.url.params.get("task_ids", "")
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "SUCCEED",
                    "data": [
                        {
                            "id": tid,
                            "status": "succeeded",
                            "outputs": [
                                {
                                    "type": "video",
                                    "id": f"draft-video-{tid}",
                                    "url": RESULT_URL,
                                    "duration": "10",
                                    "expires_at": 1798500000000,
                                }
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(404)

    app = create_app(
        make_settings(tmp_path),
        kling_transport=httpx.MockTransport(upstream),
        validate_startup_credentials=False,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        # 1) T2V with 480p draft + auto duration + adaptive ratio + prompt_mode
        r1 = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5",
                "prompt": "Generate a 10-second 21:9 cinematic sunset over alpine peaks.",
                "resolution": "480p",
                "seconds": "auto",
                "aspect_ratio": "adaptive",
                "provider_options": {"kling": {"prompt_mode": "director"}},
            },
        )
        assert r1.status_code == 200, r1.text
        draft_vid = r1.json()["id"]
        method, path, payload = seen[0]
        assert (method, path) == ("POST", "/text-to-video/kling-4.5-preview")
        assert strip_external(payload) == {
            "prompt": "Generate a 10-second 21:9 cinematic sunset over alpine peaks.",
            "settings": {
                "resolution": "480p",
                "aspect_ratio": "adaptive",
                "prompt_mode": "director",
            },
        }

        # Poll draft to completion so kling_video_id is captured
        polled = await client.get(f"/v1/videos/{draft_vid}")
        assert polled.json()["status"] == "completed"

        # 2) Draft-to-Video: convert 480p draft to 1080p final cut via draft_task_id
        r2 = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "draft_task_id": draft_vid,
                "resolution": "1080p",
                "watermark": True,
            },
        )
        assert r2.status_code == 200, r2.text
        post_draft = [x for x in seen if x[0] == "POST"][1]
        assert post_draft[1] == "/draft-to-video/kling-4.5-preview"
        assert strip_external(post_draft[2]) == {
            "draft_id": "draft-video-k45-task-1",
            "settings": {"resolution": "1080p"},
            "options": {"watermark_info": {"enabled": True}},
        }

        # 3) First + Last frame I2V sends both frames in contents[] without aspect_ratio
        r3 = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "prompt": "Smooth camera push transitioning from start to closing pose.",
                "seconds": 15,
                "resolution": "1080p",
                "references": [
                    {"type": "image", "role": "first_frame", "url": PNG_URI},
                    {"type": "image", "role": "last_frame", "url": "https://cdn.example.com/end.png"},
                ],
            },
        )
        assert r3.status_code == 200, r3.text
        post_i2v = [x for x in seen if x[0] == "POST"][2]
        assert post_i2v[1] == "/image-to-video/kling-4.5-preview"
        assert strip_external(post_i2v[2]) == {
            "contents": [
                {
                    "type": "prompt",
                    "text": "Smooth camera push transitioning from start to closing pose.",
                },
                {"type": "first_frame", "url": PNG_B64},
                {"type": "last_frame", "url": "https://cdn.example.com/end.png"},
            ],
            "settings": {"resolution": "1080p", "duration": 15},
        }

        # 4) Validation checks: 720p rejected, draft with prompt rejected, bad prompt_mode rejected
        bad_res = await client.post(
            "/v1/videos",
            json={"model": "kling-4.5-preview", "prompt": "hi", "resolution": "720p"},
        )
        assert bad_res.status_code == 400

        bad_draft = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "draft_task_id": draft_vid,
                "prompt": "not allowed",
            },
        )
        assert bad_draft.status_code == 400

        bad_pm = await client.post(
            "/v1/videos",
            json={
                "model": "kling-4.5-preview",
                "prompt": "hi",
                "provider_options": {"kling": {"prompt_mode": "invalid"}},
            },
        )
        assert bad_pm.status_code == 400

        # 5) Native /draft-to-video/ route allowed and registers proxy job
        nat = await client.post(
            "/v1/providers/kling/draft-to-video/kling-4.5-preview",
            json={"draft_id": "959936926239691806", "settings": {"resolution": "1080p"}},
        )
        assert nat.status_code == 200
        assert "proxy" in nat.json()
