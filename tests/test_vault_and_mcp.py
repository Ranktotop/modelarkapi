from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest

from modelark_proxy.app import create_app
from modelark_proxy.config import Settings
from modelark_proxy.vault import VaultStore


def _meta_transport(captured: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"object": "list", "data": [{"id": "muse-video-2.0"}]},
            )
        if request.method == "GET" and request.url.path.endswith("/videos"):
            return httpx.Response(200, json={"object": "list", "data": []})
        if request.method == "POST" and request.url.path.endswith("/videos"):
            return httpx.Response(
                200,
                json={
                    "id": "meta-job-1",
                    "object": "video",
                    "status": "queued",
                    "model": "muse-video-2.0",
                    "created_at": 1700000000,
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_vault_encryption_at_rest_and_cost_isolation(tmp_path: Path):
    captured: list[httpx.Request] = []
    settings = Settings(
        proxy_api_key="a" * 36,
        require_proxy_api_key=True,
        vault_master_key="m" * 40,
        meta_api_key="env-owner-secret-key",
        provider_job_db=tmp_path / "provider-jobs.db",
        asset_job_db=tmp_path / "asset-jobs.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(
        settings,
        meta_transport=_meta_transport(captured),
        validate_startup_credentials=False,
    )
    server_hdr = {"Authorization": f"Bearer {settings.proxy_api_key}"}

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        # Bootstrap admin (allow_env_fallback=True)
        boot = await client.post(
            "/v1/internal/vault/bootstrap-admin",
            headers=server_hdr,
            json={"username": "marc", "password": "super-secret-password"},
        )
        assert boot.status_code == 200
        admin = boot.json()["user"]
        assert admin["role"] == "admin"
        assert admin["allow_env_fallback"] is True

        # Admin creates a guest user (default allow_env_fallback=False -> zero cost to owner!)
        guest_resp = await client.post(
            "/v1/vault/users",
            headers={**server_hdr, "X-Studio-User-Id": admin["id"]},
            json={"username": "guest1", "password": "guest-password-123"},
        )
        assert guest_resp.status_code == 200
        guest = guest_resp.json()
        assert guest["role"] == "user"
        assert guest["allow_env_fallback"] is False

        # Guest sees ZERO models because owner's ENV key is strictly isolated!
        guest_models = await client.get(
            "/v1/models",
            headers={**server_hdr, "X-Studio-User-Id": guest["id"]},
        )
        assert guest_models.status_code == 200
        assert guest_models.json()["data"] == []

        # Guest cannot create a video using owner's ENV key
        denied_create = await client.post(
            "/v1/videos",
            headers={**server_hdr, "X-Studio-User-Id": guest["id"]},
            json={"model": "muse-video-2.0", "prompt": "test"},
        )
        assert denied_create.status_code == 404

        # Admin still sees ENV Meta model via allow_env_fallback=True
        admin_models = await client.get(
            "/v1/models",
            headers={**server_hdr, "X-Studio-User-Id": admin["id"]},
        )
        assert admin_models.status_code == 200
        assert any(m["id"] == "muse-video-2.0" for m in admin_models.json()["data"])

        # Guest stores their OWN Meta API key in encrypted vault
        saved = await client.put(
            "/v1/vault/providers/meta",
            headers={**server_hdr, "X-Studio-User-Id": guest["id"]},
            json={"fields": {"meta_api_key": "guest-own-meta-key-9876"}},
        )
        assert saved.status_code == 200
        assert saved.json()["source"] == "user"
        assert "guest-own-meta-key-9876" not in json.dumps(saved.json())
        assert "9876" in saved.json()["hint"]

        # Verify SQLite DB contains NO plaintext secret!
        raw_db_bytes = (tmp_path / "vault.db").read_bytes()
        assert b"guest-own-meta-key-9876" not in raw_db_bytes

        # Guest runs free read-only credential test -> hits upstream with GUEST's key!
        captured.clear()
        tested = await client.post(
            "/v1/vault/providers/meta/test",
            headers={**server_hdr, "X-Studio-User-Id": guest["id"]},
        )
        assert tested.status_code == 200
        assert tested.json()["status"] == "valid"
        assert captured
        assert all(
            req.headers["authorization"] == "Bearer guest-own-meta-key-9876"
            for req in captured
        )

        # Guest now sees Meta model and creates video billed to GUEST's key!
        guest_models2 = await client.get(
            "/v1/models",
            headers={**server_hdr, "X-Studio-User-Id": guest["id"]},
        )
        assert any(m["id"] == "muse-video-2.0" for m in guest_models2.json()["data"])

        captured.clear()
        created = await client.post(
            "/v1/videos",
            headers={**server_hdr, "X-Studio-User-Id": guest["id"]},
            json={"model": "muse-video-2.0", "prompt": "a neon street"},
        )
        assert created.status_code == 200
        assert any(
            req.method == "POST"
            and req.headers["authorization"] == "Bearer guest-own-meta-key-9876"
            for req in captured
        )

        # Non-admin guest cannot access admin user management
        forbidden = await client.get(
            "/v1/vault/users",
            headers={**server_hdr, "X-Studio-User-Id": guest["id"]},
        )
        assert forbidden.status_code == 403


@pytest.mark.asyncio
async def test_user_tokens_scopes_and_mcp_server(tmp_path: Path):
    captured: list[httpx.Request] = []
    settings = Settings(
        proxy_api_key="b" * 36,
        require_proxy_api_key=True,
        vault_master_key="k" * 40,
        provider_job_db=tmp_path / "provider-jobs.db",
        asset_job_db=tmp_path / "asset-jobs.db",
        media_dir=tmp_path / "media",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(
        settings,
        meta_transport=_meta_transport(captured),
        validate_startup_credentials=False,
    )
    server_hdr = {"Authorization": f"Bearer {settings.proxy_api_key}"}

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://proxy"
        ) as client,
    ):
        boot = await client.post(
            "/v1/internal/vault/bootstrap-admin",
            headers=server_hdr,
            json={"username": "alice", "password": "alice-password-123"},
        )
        uid = boot.json()["user"]["id"]
        await client.put(
            "/v1/vault/providers/meta",
            headers={**server_hdr, "X-Studio-User-Id": uid},
            json={"fields": {"meta_api_key": "alice-meta-key-5555"}},
        )

        # Create REST-only token
        rest_tok = (
            await client.post(
                "/v1/vault/tokens",
                headers={**server_hdr, "X-Studio-User-Id": uid},
                json={"name": "REST only", "scopes": ["rest"]},
            )
        ).json()
        assert rest_tok["token"].startswith("msk_")

        # Create MCP-only token
        mcp_tok = (
            await client.post(
                "/v1/vault/tokens",
                headers={**server_hdr, "X-Studio-User-Id": uid},
                json={"name": "MCP only", "scopes": ["mcp"]},
            )
        ).json()
        assert mcp_tok["token"].startswith("msk_")

        # REST-only works on /v1/models, rejected on /mcp (403)
        assert (
            await client.get(
                "/v1/models", headers={"Authorization": f"Bearer {rest_tok['token']}"}
            )
        ).status_code == 200
        assert (
            await client.post(
                "/mcp",
                headers={"Authorization": f"Bearer {rest_tok['token']}"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
        ).status_code == 403

        # MCP-only rejected on /v1/models (403), works on /mcp!
        assert (
            await client.get(
                "/v1/models", headers={"Authorization": f"Bearer {mcp_tok['token']}"}
            )
        ).status_code == 403

        mcp_hdr = {"Authorization": f"Bearer {mcp_tok['token']}"}
        init = await client.post(
            "/mcp",
            headers=mcp_hdr,
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert init.status_code == 200
        assert init.json()["result"]["serverInfo"]["name"] == "modelark-ai-studio"

        tools = await client.post(
            "/mcp",
            headers=mcp_hdr,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        tool_names = [t["name"] for t in tools.json()["result"]["tools"]]
        assert {"list_models", "get_prompt_guide", "create_video", "get_video_status"}.issubset(
            tool_names
        )

        # Call list_models over MCP -> returns Alice's Meta model
        listed = await client.post(
            "/mcp",
            headers=mcp_hdr,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_models", "arguments": {}},
            },
        )
        payload = json.loads(listed.json()["result"]["content"][0]["text"])
        assert any(m["id"] == "muse-video-2.0" for m in payload["models"])

        # Call get_prompt_guide over MCP
        guide = await client.post(
            "/mcp",
            headers=mcp_hdr,
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "get_prompt_guide",
                    "arguments": {"model_or_guide": "muse-video-2.0"},
                },
            },
        )
        assert "Muse Video" in guide.json()["result"]["content"][0]["text"]

        # Revoke MCP token -> immediate 401
        rev = await client.delete(
            f"/v1/vault/tokens/{mcp_tok['id']}",
            headers={**server_hdr, "X-Studio-User-Id": uid},
        )
        assert rev.status_code == 200
        assert (
            await client.post(
                "/mcp",
                headers=mcp_hdr,
                json={"jsonrpc": "2.0", "id": 5, "method": "ping"},
            )
        ).status_code == 401


def test_vault_aad_prevents_ciphertext_swap(tmp_path: Path):
    settings = Settings(
        vault_master_key="z" * 40,
        provider_job_db=tmp_path / "jobs.db",
    )
    vault = VaultStore(settings)
    u1 = vault.create_user("user1", "password-1111")
    u2 = vault.create_user("user2", "password-2222")
    vault.set_provider_credentials(u1["id"], "meta", {"meta_api_key": "secret-u1"})
    vault.set_provider_credentials(u2["id"], "meta", {"meta_api_key": "secret-u2"})

    # Directly transplant u1's ciphertext onto u2 in SQLite -> AAD check must fail!
    conn = sqlite3.connect(tmp_path / "vault.db")
    row = conn.execute(
        "SELECT ciphertext, nonce FROM provider_credentials WHERE user_id = ?",
        (u1["id"],),
    ).fetchone()
    conn.execute(
        "UPDATE provider_credentials SET ciphertext = ?, nonce = ? WHERE user_id = ?",
        (row[0], row[1], u2["id"]),
    )
    conn.commit()
    conn.close()

    with pytest.raises(Exception):
        vault.build_effective_settings(u2["id"])
    vault.close()


@pytest.mark.asyncio
async def test_retention_settings_admin_override_and_env_fallback(tmp_path: Path):
    master_key = "master-key-" + "x" * 32
    settings = Settings(
        proxy_api_key=master_key,
        require_proxy_api_key=True,
        vault_master_key="r" * 40,
        media_dir=tmp_path / "refs",
        media_ttl_seconds=86_400,
        provider_job_db=tmp_path / "provider-jobs.db",
        provider_job_ttl_seconds=172_800,
        asset_job_db=tmp_path / "asset-jobs.db",
        output_dir=tmp_path / "outputs",
    )
    app = create_app(settings, validate_startup_credentials=False)
    server_hdr = {"Authorization": f"Bearer {master_key}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. Default state falls back to ENV
        res = await client.get("/v1/vault/settings/retention", headers=server_hdr)
        assert res.status_code == 200
        body = res.json()
        assert body["media_source"] == "env"
        assert body["reference_source"] == "env"
        assert body["media_retention_override_hours"] is None
        assert body["effective_proxy_job_hours"] == 48
        assert body["effective_reference_hours"] == 24

        # Create a regular user and a job to verify live recalculation + RBAC
        u_resp = await client.post(
            "/v1/vault/users",
            headers=server_hdr,
            json={"username": "bob", "password": "bob-password-123", "role": "user"},
        )
        assert u_resp.status_code == 200
        bob_id = u_resp.json()["id"]

        job = app.state.provider_jobs.create("meta", "muse-video-2.0", "text_to_video", {})
        original_exp = job["expires_at"]

        # Non-admin can read, but cannot update
        bob_hdr = {**server_hdr, "X-Studio-User-Id": bob_id}
        assert (await client.get("/v1/vault/settings/retention", headers=bob_hdr)).status_code == 200
        assert (
            await client.put(
                "/v1/vault/settings/retention",
                headers=bob_hdr,
                json={"media_retention_hours": 168},
            )
        ).status_code == 403

        # Validation bounds
        bad = await client.put(
            "/v1/vault/settings/retention",
            headers=server_hdr,
            json={"media_retention_hours": 0},
        )
        assert bad.status_code == 400

        # 2. Admin sets UI override to 7 days (168h) and references to 72h
        upd = await client.put(
            "/v1/vault/settings/retention",
            headers=server_hdr,
            json={"media_retention_hours": 168, "reference_retention_hours": 72},
        )
        assert upd.status_code == 200
        ub = upd.json()
        assert ub["media_source"] == "ui"
        assert ub["reference_source"] == "ui"
        assert ub["effective_proxy_job_hours"] == 168
        assert ub["effective_reference_hours"] == 72
        assert app.state.provider_jobs.ttl_seconds == 168 * 3600
        assert app.state.media.ttl_seconds == 72 * 3600
        recalculated = app.state.provider_jobs.get(job["id"])
        assert recalculated is not None
        assert recalculated["expires_at"] > original_exp

        # 3. Reset back to ENV fallback via null
        rst = await client.put(
            "/v1/vault/settings/retention",
            headers=server_hdr,
            json={"media_retention_hours": None, "reference_retention_hours": None},
        )
        assert rst.status_code == 200
        rb = rst.json()
        assert rb["media_source"] == "env"
        assert rb["reference_source"] == "env"
        assert rb["effective_proxy_job_hours"] == 48
        assert rb["effective_reference_hours"] == 24
        assert app.state.provider_jobs.ttl_seconds == 172_800
        assert app.state.media.ttl_seconds == 86_400


def test_vault_providers_include_signup_urls(tmp_path: Path):
    settings = Settings(
        vault_db=tmp_path / "vault.db",
        vault_master_key="m" * 40,
    )
    vault = VaultStore(settings)
    try:
        admin = vault.bootstrap_admin("admin", "super-secret-password")
        providers = vault.list_user_providers(admin["id"])
        assert len(providers) == 7
        by_id = {entry["id"]: entry for entry in providers}
        assert by_id["fal"]["kind"] == "gateway"
        assert by_id["kling"]["kind"] == "direct"
        for entry in providers:
            url = entry.get("signup_url")
            assert isinstance(url, str) and url.startswith("https://"), (
                f"Provider {entry['id']} missing valid signup_url: {url!r}"
            )
    finally:
        vault.close()
