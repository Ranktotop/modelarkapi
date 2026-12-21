from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import secrets
import sqlite3
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import UploadFile

TERMINAL_STATUSES = {"completed", "failed"}
mimetypes.add_type("application/manifest+json", ".webmanifest")


class _SuccessfulHealthCheckFilter(logging.Filter):
    """Hide successful health probes while preserving failed requests."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 5:
            return True
        path = str(args[2]).split("?", 1)[0]
        try:
            status_code = int(args[4])
        except (TypeError, ValueError):
            return True
        return path != "/health" or status_code >= 400


logging.getLogger("uvicorn.access").addFilter(_SuccessfulHealthCheckFilter())


class UISettings:
    def __init__(self) -> None:
        self.proxy_url = os.getenv(
            "MODELARK_PROXY_URL", "http://modelark-video-proxy:8080/v1"
        ).rstrip("/")
        self.proxy_key = os.getenv(
            "MODELARK_PROXY_API_KEY", os.getenv("PROXY_API_KEY", "")
        )
        self.password = os.getenv("UI_PASSWORD", "")
        self.username = os.getenv("UI_USERNAME", "")
        self.auth_disabled = os.getenv("UI_AUTH_DISABLED", "false").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self.session_secret = os.getenv("UI_SESSION_SECRET", "")
        self.cookie_secure = os.getenv("UI_COOKIE_SECURE", "true").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self.job_ttl_seconds = int(os.getenv("UI_JOB_TTL_SECONDS", "86400"))
        self.cleanup_interval_seconds = int(
            os.getenv("UI_CLEANUP_INTERVAL_SECONDS", "900")
        )
        self.poll_interval_seconds = int(os.getenv("UI_POLL_INTERVAL_SECONDS", "10"))
        self.poll_concurrency = int(os.getenv("UI_POLL_CONCURRENCY", "20"))
        self.max_proxy_connections = int(os.getenv("UI_MAX_PROXY_CONNECTIONS", "100"))
        self.session_ttl_seconds = int(os.getenv("UI_SESSION_TTL_SECONDS", "43200"))
        self.login_max_attempts = int(os.getenv("UI_LOGIN_MAX_ATTEMPTS", "5"))
        self.login_window_seconds = int(os.getenv("UI_LOGIN_WINDOW_SECONDS", "900"))
        self.db_path = Path(os.getenv("UI_DB_PATH", "./data/ui/ui.db"))
        if (not self.username or not self.password) and not self.auth_disabled:
            raise RuntimeError(
                "UI_USERNAME and UI_PASSWORD are required unless "
                "UI_AUTH_DISABLED=true is explicitly set"
            )
        if self.password and len(self.password) < 16:
            raise RuntimeError("UI_PASSWORD must contain at least 16 characters")
        if self.password and len(self.session_secret) < 32:
            raise RuntimeError(
                "UI_SESSION_SECRET must contain at least 32 characters when UI_PASSWORD is set"
            )
        if self.login_max_attempts < 1 or self.login_window_seconds < 1:
            raise RuntimeError("UI login rate-limit values must be positive")

    @property
    def session_cookie_name(self) -> str:
        return "__Host-seedance_session" if self.cookie_secure else "seedance_session"


class LoginRateLimiter:
    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.failures: dict[str, deque[float]] = {}
        self.global_failures: deque[float] = deque()
        self.lock = RLock()

    def _prune(self, values: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while values and values[0] <= cutoff:
            values.popleft()

    def retry_after(self, client: str) -> int | None:
        now = time.monotonic()
        with self.lock:
            values = self.failures.setdefault(client, deque())
            self._prune(values, now)
            self._prune(self.global_failures, now)
            blocked = len(values) >= self.max_attempts
            globally_blocked = len(self.global_failures) >= self.max_attempts * 20
            relevant = self.global_failures if globally_blocked else values
            if not blocked and not globally_blocked:
                return None
            return max(1, int(self.window_seconds - (now - relevant[0])))

    def failure(self, client: str) -> None:
        now = time.monotonic()
        with self.lock:
            values = self.failures.setdefault(client, deque())
            self._prune(values, now)
            self._prune(self.global_failures, now)
            values.append(now)
            self.global_failures.append(now)

    def success(self, client: str) -> None:
        with self.lock:
            self.failures.pop(client, None)


class JobStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = RLock()
        with self.lock, self.connection:
            self.connection.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    model TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    terminal_at INTEGER,
                    expires_at INTEGER,
                    owner_id TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cols = {
                row["name"]
                for row in self.connection.execute("PRAGMA table_info(jobs)").fetchall()
            }
            if "owner_id" not in cols:
                self.connection.execute(
                    "ALTER TABLE jobs ADD COLUMN owner_id TEXT NOT NULL DEFAULT ''"
                )

    @staticmethod
    def _serialize(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        request = json.loads(result.pop("request_json"))
        result["request"] = request
        result["provider"] = json.loads(result.pop("response_json"))
        result["modality"] = str(request.get("ui_modality") or "video")
        return result

    def add(
        self,
        task: dict[str, Any],
        request_data: dict[str, Any],
        *,
        owner_id: str = "",
    ) -> dict[str, Any]:
        now = int(time.time())
        task_id = str(task["id"])
        with self.lock, self.connection:
            self.connection.execute(
                """
                INSERT OR REPLACE INTO jobs
                    (id, status, prompt, model, mode, request_json, response_json,
                     created_at, updated_at, terminal_at, expires_at, owner_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)
                """,
                (
                    task_id,
                    str(task.get("status", "queued")),
                    str(request_data.get("prompt", "")),
                    str(request_data.get("model", "")),
                    str(request_data.get("ui_mode", "text")),
                    json.dumps(request_data, separators=(",", ":")),
                    json.dumps(task, separators=(",", ":")),
                    int(task.get("created_at") or now),
                    now,
                    owner_id,
                ),
            )
        return self.get(task_id) or {}

    def update(self, task_id: str, task: dict[str, Any], ttl: int) -> None:
        now = int(time.time())
        status = str(task.get("status", "queued"))
        terminal_at = now if status in TERMINAL_STATUSES else None
        with self.lock, self.connection:
            current = self.connection.execute(
                "SELECT terminal_at FROM jobs WHERE id = ?", (task_id,)
            ).fetchone()
            if not current:
                return
            terminal_at = current["terminal_at"] or terminal_at
            expires_at = terminal_at + ttl if terminal_at else None
            self.connection.execute(
                """
                UPDATE jobs SET status = ?, response_json = ?, updated_at = ?,
                    terminal_at = ?, expires_at = ? WHERE id = ?
                """,
                (
                    status,
                    json.dumps(task, separators=(",", ":")),
                    now,
                    terminal_at,
                    expires_at,
                    task_id,
                ),
            )

    def recalculate_expiration(self, ttl: int) -> None:
        with self.lock, self.connection:
            self.connection.execute(
                "UPDATE jobs SET expires_at = terminal_at + ? WHERE terminal_at IS NOT NULL",
                (int(ttl),),
            )

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM jobs WHERE id = ?", (task_id,)
            ).fetchone()
        return self._serialize(row) if row else None

    def list(
        self,
        modality: str | None = None,
        *,
        owner_id: str | None = None,
        include_unowned: bool = False,
    ) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC"
            ).fetchall()
        items = [self._serialize(row) for row in rows]
        if owner_id:
            items = [
                item
                for item in items
                if item.get("owner_id") == owner_id
                or (include_unowned and not item.get("owner_id"))
            ]
        if modality is None:
            return items
        return [item for item in items if item.get("modality") == modality]

    def can_access(
        self, task_id: str, owner_id: str, *, include_unowned: bool = False
    ) -> bool:
        if not owner_id:
            return True
        job = self.get(task_id)
        if job is None:
            return True
        job_owner = str(job.get("owner_id") or "")
        return job_owner == owner_id or (include_unowned and not job_owner)

    def active_jobs(self) -> list[tuple[str, str, str]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT id, owner_id, request_json FROM jobs WHERE terminal_at IS NULL"
            ).fetchall()
        result: list[tuple[str, str, str]] = []
        for row in rows:
            req = json.loads(row["request_json"])
            modality = str(req.get("ui_modality") or "video")
            result.append((str(row["id"]), str(row["owner_id"] or ""), modality))
        return result

    def expired_jobs(self, now: int) -> list[tuple[str, str, str]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT id, owner_id, request_json FROM jobs WHERE expires_at IS NOT NULL AND expires_at <= ?",
                (now,),
            ).fetchall()
        result: list[tuple[str, str, str]] = []
        for row in rows:
            req = json.loads(row["request_json"])
            modality = str(req.get("ui_modality") or "video")
            result.append((str(row["id"]), str(row["owner_id"] or ""), modality))
        return result

    def active_ids(self) -> list[str]:
        return [task_id for task_id, _, _ in self.active_jobs()]

    def expired_ids(self, now: int) -> list[str]:
        return [task_id for task_id, _, _ in self.expired_jobs(now)]

    def delete(self, task_id: str) -> None:
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM jobs WHERE id = ?", (task_id,))

    def close(self) -> None:
        with self.lock:
            self.connection.close()


def _session_token(
    settings: UISettings,
    *,
    user_id: str = "",
    username: str | None = None,
    role: str = "admin",
) -> str:
    expires = int(time.time()) + settings.session_ttl_seconds
    data = {
        "uid": user_id,
        "u": username or settings.username,
        "r": role,
        "exp": expires,
        "n": secrets.token_urlsafe(8),
    }
    encoded_payload = (
        base64.urlsafe_b64encode(
            json.dumps(data, separators=(",", ":")).encode("utf-8")
        )
        .decode("ascii")
        .rstrip("=")
    )
    payload = f"v2.{encoded_payload}"
    signature = hmac.new(
        settings.session_secret.encode(), payload.encode(), hashlib.sha256
    ).digest()
    encoded_sig = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return f"{payload}.{encoded_sig}"


def _parse_session(token: str | None, settings: UISettings) -> dict[str, Any] | None:
    if settings.auth_disabled:
        return {"id": "", "username": settings.username or "dev", "role": "admin"}
    if not token:
        return None
    if token.startswith("v2."):
        try:
            _, encoded_payload, supplied = token.split(".", 2)
            payload = f"v2.{encoded_payload}"
            signature = hmac.new(
                settings.session_secret.encode(), payload.encode(), hashlib.sha256
            ).digest()
            expected = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
            if not hmac.compare_digest(supplied, expected):
                return None
            pad = "=" * (-len(encoded_payload) % 4)
            data = json.loads(base64.urlsafe_b64decode(encoded_payload + pad).decode("utf-8"))
            if int(data.get("exp", 0)) <= int(time.time()):
                return None
            return {
                "id": str(data.get("uid") or ""),
                "username": str(data.get("u") or ""),
                "role": str(data.get("r") or "user"),
            }
        except Exception:
            return None
    # Legacy v1 cookie compatibility
    try:
        expires_text, nonce, identity, supplied = token.split(".", 3)
        if int(expires_text) <= int(time.time()):
            return None
        expected_identity = hashlib.sha256(settings.username.encode()).hexdigest()[:16]
        if not hmac.compare_digest(identity, expected_identity):
            return None
        payload = f"{expires_text}.{nonce}.{identity}"
        signature = hmac.new(
            settings.session_secret.encode(), payload.encode(), hashlib.sha256
        ).digest()
        expected = base64.urlsafe_b64encode(signature).decode().rstrip("=")
        if not hmac.compare_digest(supplied, expected):
            return None
        return {"id": "", "username": settings.username, "role": "admin"}
    except (TypeError, ValueError):
        return None


def _valid_session(token: str | None, settings: UISettings) -> bool:
    return _parse_session(token, settings) is not None


def _guide_id(model: dict[str, Any]) -> str | None:
    link = (model.get("links") or {}).get("prompt_guide")
    return link.rstrip("/").rsplit("/", 1)[-1] if isinstance(link, str) and link else None


def create_app(
    settings: UISettings | None = None,
    *,
    proxy_transport: httpx.AsyncBaseTransport | None = None,
    static_dir: Path | None = None,
) -> FastAPI:
    settings = settings or UISettings()
    store = JobStore(settings.db_path)
    login_limiter = LoginRateLimiter(
        settings.login_max_attempts, settings.login_window_seconds
    )
    headers = {"Authorization": f"Bearer {settings.proxy_key}"}
    proxy = httpx.AsyncClient(
        base_url=settings.proxy_url,
        headers=headers,
        timeout=60,
        limits=httpx.Limits(
            max_connections=settings.max_proxy_connections,
            max_keepalive_connections=min(settings.max_proxy_connections, 20),
        ),
        transport=proxy_transport,
    )

    bootstrapped_admin: dict[str, Any] = {}

    async def ensure_admin_bootstrapped() -> dict[str, Any] | None:
        if bootstrapped_admin.get("id"):
            return bootstrapped_admin
        if not settings.username or not settings.password:
            return None
        try:
            st, body = await proxy_json(
                "POST",
                "/internal/vault/bootstrap-admin",
                json={"username": settings.username, "password": settings.password},
            )
            if st < 400 and isinstance(body.get("user"), dict):
                bootstrapped_admin.update(body["user"])
                return bootstrapped_admin
        except httpx.HTTPError:
            pass
        return None

    def _user_headers(request: Request | None = None, owner_id: str = "") -> dict[str, str]:
        uid = owner_id
        if not uid and request is not None:
            user = getattr(request.state, "user", None)
            if isinstance(user, dict):
                uid = str(user.get("id") or "")
        return {"X-Studio-User-Id": uid} if uid else {}

    async def proxy_json(
        method: str, path: str, **kwargs: Any
    ) -> tuple[int, dict[str, Any]]:
        response = await proxy.request(method, path, **kwargs)
        try:
            body = response.json()
        except ValueError:
            body = {"error": {"message": response.text or "Proxy returned no JSON"}}
        return response.status_code, body

    async def proxy_user_json(
        request: Request, method: str, path: str, **kwargs: Any
    ) -> tuple[int, dict[str, Any]]:
        hdrs = {**_user_headers(request), **(kwargs.pop("headers", None) or {})}
        return await proxy_json(method, path, headers=hdrs or None, **kwargs)

    retention_state: dict[str, Any] = {
        "media_retention_override_hours": None,
        "reference_retention_override_hours": None,
        "proxy_job_env_hours": 48,
        "reference_env_hours": 24,
        "min_hours": 1,
        "max_hours": 8760,
    }

    def effective_job_ttl_seconds() -> int:
        override = retention_state.get("media_retention_override_hours")
        if isinstance(override, int) and override >= 1:
            return override * 3600
        return settings.job_ttl_seconds

    def build_retention_response(proxy_payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if isinstance(proxy_payload, dict):
            retention_state.update(proxy_payload)
        ui_env_hours = max(1, round(settings.job_ttl_seconds / 3600))
        override_media = retention_state.get("media_retention_override_hours")
        override_ref = retention_state.get("reference_retention_override_hours")
        ref_env_hours = int(retention_state.get("reference_env_hours") or 24)
        effective_media_hours = (
            int(override_media) if isinstance(override_media, int) and override_media >= 1 else ui_env_hours
        )
        effective_ref_hours = (
            int(override_ref) if isinstance(override_ref, int) and override_ref >= 1 else ref_env_hours
        )
        return {
            "media_retention_hours": effective_media_hours,
            "media_retention_override_hours": override_media,
            "media_env_hours": ui_env_hours,
            "proxy_job_env_hours": int(retention_state.get("proxy_job_env_hours") or 48),
            "media_source": "ui" if override_media is not None else "env",
            "reference_retention_hours": effective_ref_hours,
            "reference_retention_override_hours": override_ref,
            "reference_env_hours": ref_env_hours,
            "reference_source": "ui" if override_ref is not None else "env",
            "effective_job_ttl_seconds": effective_job_ttl_seconds(),
            "min_hours": int(retention_state.get("min_hours") or 1),
            "max_hours": int(retention_state.get("max_hours") or 8760),
        }

    async def sync_retention() -> dict[str, Any]:
        try:
            status, body = await proxy_json("GET", "/vault/settings/retention")
            if status == 200 and isinstance(body, dict):
                return build_retention_response(body)
        except httpx.HTTPError:
            pass
        return build_retention_response()

    async def refresh_jobs() -> None:
        semaphore = asyncio.Semaphore(settings.poll_concurrency)

        async def refresh_one(task_id: str, owner_id: str, modality: str) -> None:
            try:
                async with semaphore:
                    endpoint = "images" if modality == "image" else "videos"
                    status, body = await proxy_json(
                        "GET",
                        f"/{endpoint}/{quote(task_id, safe='')}",
                        headers=_user_headers(owner_id=owner_id) or None,
                    )
                    if status < 400:
                        store.update(task_id, body, effective_job_ttl_seconds())
            except httpx.HTTPError:
                pass

        await asyncio.gather(
            *(
                refresh_one(task_id, owner_id, modality)
                for task_id, owner_id, modality in store.active_jobs()
            )
        )

    async def cleanup_jobs() -> None:
        async def delete_one(task_id: str, owner_id: str, modality: str) -> None:
            endpoint = "images" if modality == "image" else "videos"
            with suppress(httpx.HTTPError):
                await proxy_json(
                    "DELETE",
                    f"/{endpoint}/{quote(task_id, safe='')}",
                    headers=_user_headers(owner_id=owner_id) or None,
                )
            store.delete(task_id)

        await asyncio.gather(
            *(
                delete_one(task_id, owner_id, modality)
                for task_id, owner_id, modality in store.expired_jobs(int(time.time()))
            )
        )

    async def maintenance_loop() -> None:
        poll_elapsed = settings.poll_interval_seconds
        while True:
            if poll_elapsed >= settings.poll_interval_seconds:
                await refresh_jobs()
                poll_elapsed = 0
            await cleanup_jobs()
            sleep_for = min(
                settings.poll_interval_seconds, settings.cleanup_interval_seconds
            )
            await asyncio.sleep(sleep_for)
            poll_elapsed += sleep_for

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await ensure_admin_bootstrapped()
        await sync_retention()
        await refresh_jobs()
        await cleanup_jobs()
        task = asyncio.create_task(maintenance_loop())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            await proxy.aclose()
            store.close()

    app = FastAPI(title="AI Video Studio UI", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.store = store
    app.state.proxy = proxy
    app.state.login_limiter = login_limiter

    @app.exception_handler(httpx.HTTPError)
    async def upstream_unavailable(_: Request, exc: httpx.HTTPError) -> JSONResponse:
        return JSONResponse(
            {"error": {"message": f"ModelArk proxy is unavailable: {exc}"}},
            status_code=502,
        )

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        path = request.url.path
        public_api = path in {"/api/login", "/api/session", "/health"}
        parsed_user = _parse_session(
            request.cookies.get(settings.session_cookie_name), settings
        )
        # Upgrade legacy v1 cookie or auth_disabled session to bootstrapped admin uid when available
        if parsed_user is not None and not parsed_user.get("id") and bootstrapped_admin.get("id"):
            parsed_user = {
                "id": bootstrapped_admin["id"],
                "username": bootstrapped_admin["username"],
                "role": bootstrapped_admin["role"],
            }
        request.state.user = parsed_user
        if path.startswith("/api/") and not public_api:
            if parsed_user is None:
                return JSONResponse(
                    {"error": "authentication_required"}, status_code=401
                )
            if request.method not in {"GET", "HEAD", "OPTIONS"} and (
                request.headers.get("x-ui-request") != "1"
            ):
                return JSONResponse({"error": "csrf_check_failed"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'; object-src 'none'; script-src 'self'; "
            "worker-src 'self'; manifest-src 'self'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "media-src 'self' blob:; connect-src 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=()"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path == "/sw.js":
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Service-Worker-Allowed"] = "/"
        elif request.url.path == "/manifest.webmanifest":
            response.headers["Cache-Control"] = "no-cache"
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": os.environ.get("APP_VERSION", "dev")}

    @app.get("/api/session")
    async def session(request: Request) -> dict[str, Any]:
        user = getattr(request.state, "user", None)
        return {
            "authenticated": user is not None,
            "required": not settings.auth_disabled,
            "user": user,
        }

    @app.post("/api/login")
    async def login(request: Request) -> JSONResponse:
        client = request.client.host if request.client else "unknown"
        retry_after = login_limiter.retry_after(client)
        if retry_after is not None:
            return JSONResponse(
                {"error": "too_many_login_attempts"},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        try:
            content_length = int(request.headers.get("content-length", "0") or 0)
        except ValueError:
            return JSONResponse({"error": "invalid_content_length"}, status_code=400)
        if content_length > 4096:
            return JSONResponse({"error": "request_too_large"}, status_code=413)
        try:
            data = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            login_limiter.failure(client)
            return JSONResponse({"error": "invalid_credentials"}, status_code=401)
        username = str(data.get("username", "")) if isinstance(data, dict) else ""
        password = str(data.get("password", "")) if isinstance(data, dict) else ""

        authenticated_user: dict[str, Any] | None = None
        if settings.auth_disabled:
            authenticated_user = {"id": "", "username": username or "dev", "role": "admin"}
        else:
            await ensure_admin_bootstrapped()
            vault_checked = False
            try:
                st, body = await proxy_json(
                    "POST",
                    "/internal/vault/authenticate",
                    json={"username": username, "password": password},
                )
                if st == 200 and isinstance(body.get("user"), dict):
                    authenticated_user = body["user"]
                    vault_checked = True
                elif st == 401:
                    vault_checked = True
            except httpx.HTTPError:
                pass
            if not vault_checked:
                # Fallback when vault endpoint is absent (e.g. mocked proxy unit tests)
                username_valid = hmac.compare_digest(username, settings.username)
                password_valid = hmac.compare_digest(password, settings.password)
                if username_valid and password_valid:
                    authenticated_user = {
                        "id": "",
                        "username": settings.username,
                        "role": "admin",
                    }
        if authenticated_user is None:
            login_limiter.failure(client)
            return JSONResponse({"error": "invalid_credentials"}, status_code=401)

        login_limiter.success(client)
        response = JSONResponse({"authenticated": True, "user": authenticated_user})
        if not settings.auth_disabled:
            response.set_cookie(
                settings.session_cookie_name,
                _session_token(
                    settings,
                    user_id=str(authenticated_user.get("id") or ""),
                    username=str(authenticated_user.get("username") or settings.username),
                    role=str(authenticated_user.get("role") or "user"),
                ),
                max_age=settings.session_ttl_seconds,
                httponly=True,
                secure=settings.cookie_secure,
                samesite="strict",
                path="/",
            )
        return response

    @app.delete("/api/session")
    async def logout() -> JSONResponse:
        response = JSONResponse({"authenticated": False})
        response.delete_cookie(
            settings.session_cookie_name,
            path="/",
            secure=settings.cookie_secure,
            httponly=True,
            samesite="strict",
        )
        return response

    def _owner_context(request: Request) -> tuple[str, bool]:
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict):
            return "", True
        uid = str(user.get("id") or "")
        is_admin = user.get("role") == "admin"
        return uid, is_admin

    def _require_admin_user(request: Request) -> dict[str, Any]:
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict) or user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Admin rights required")
        return user

    @app.get("/api/config")
    async def config(request: Request) -> dict[str, Any]:
        status, model_response = await proxy_user_json(request, "GET", "/models")
        if status >= 400:
            error = model_response.get("error", model_response)
            message = error.get("message") if isinstance(error, dict) else error
            raise HTTPException(
                status_code=status,
                detail=f"Model discovery failed: {message or 'unknown proxy error'}",
            )
        models = model_response.get("data", [])
        if not isinstance(models, list):
            raise HTTPException(
                status_code=502, detail="Model discovery returned no model list"
            )
        selectable_models = [
            {
                "id": str(model["id"]),
                "label": str(model.get("name") or model["id"]),
                "capabilities": model.get("capabilities", {}),
                "prompt_guide": _guide_id(model),
                "virtual": bool(model.get("virtual", False)),
                "pricing": model.get("pricing"),
                "routing": model.get("routing"),
            }
            for model in models
            if isinstance(model, dict) and model.get("id")
        ]
        opt_status: dict[str, Any] = {"available": False, "provider": None, "model": None}
        try:
            opt_st, opt_body = await proxy_user_json(
                request, "GET", "/prompts/optimizer-status"
            )
            if opt_st == 200 and isinstance(opt_body, dict):
                opt_status = opt_body
        except httpx.HTTPError:
            pass
        pricing_meta: dict[str, Any] | None = None
        try:
            pr_st, pr_body = await proxy_json("GET", "/pricing")
            if pr_st == 200 and isinstance(pr_body, dict):
                pricing_meta = pr_body
        except httpx.HTTPError:
            pass
        retention = await sync_retention()
        auto_gateway_fallback = True
        try:
            rt_st, rt_body = await proxy_user_json(request, "GET", "/vault/settings/routing")
            if rt_st == 200 and isinstance(rt_body, dict) and "auto_gateway_fallback" in rt_body:
                auto_gateway_fallback = bool(rt_body["auto_gateway_fallback"])
        except httpx.HTTPError:
            pass
        return {
            "models": selectable_models,
            "job_ttl_seconds": retention["effective_job_ttl_seconds"],
            "retention": retention,
            "auto_gateway_fallback": auto_gateway_fallback,
            "prompt_optimizer": opt_status,
            "pricing_fx": (pricing_meta or {}).get("fx"),
            "pricing_meta": pricing_meta,
        }

    @app.post("/api/prompts/optimize")
    async def optimize_prompt(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "POST", "/prompts/optimize", json=await request.json(), timeout=65
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/prompt-guides/{guide_id}")
    async def prompt_guide(guide_id: str) -> JSONResponse:
        status, body = await proxy_json(
            "GET",
            f"/prompt-guides/{quote(guide_id, safe='')}",
            headers={"accept": "application/json"},
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/litellm-config")
    async def litellm_config(request: Request) -> JSONResponse:
        response = await proxy.get(
            "/litellm/config",
            params={"format": "yaml"},
            headers=_user_headers(request) or None,
        )
        if response.is_error:
            try:
                body = response.json()
            except ValueError:
                body = {"error": {"message": response.text or "LiteLLM export failed"}}
            return JSONResponse(body, status_code=response.status_code)
        return JSONResponse({"yaml": response.text})

    # --- Per-User Settings, Encrypted Provider Keys, REST/MCP Tokens & Admin ---

    @app.get("/api/settings/me")
    async def settings_me(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(request, "GET", "/vault/me")
        return JSONResponse(body, status_code=status)

    @app.post("/api/settings/password")
    async def settings_password(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "POST", "/vault/me/password", json=await request.json()
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/settings/providers")
    async def settings_list_providers(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(request, "GET", "/vault/providers")
        return JSONResponse(body, status_code=status)

    @app.put("/api/settings/providers/{provider}")
    async def settings_set_provider(provider: str, request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request,
            "PUT",
            f"/vault/providers/{quote(provider, safe='')}",
            json=await request.json(),
        )
        return JSONResponse(body, status_code=status)

    @app.delete("/api/settings/providers/{provider}")
    async def settings_delete_provider(provider: str, request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "DELETE", f"/vault/providers/{quote(provider, safe='')}"
        )
        return JSONResponse(body, status_code=status)

    @app.post("/api/settings/providers/{provider}/test")
    async def settings_test_provider(provider: str, request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "POST", f"/vault/providers/{quote(provider, safe='')}/test"
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/settings/tokens")
    async def settings_list_tokens(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(request, "GET", "/vault/tokens")
        return JSONResponse(body, status_code=status)

    @app.post("/api/settings/tokens")
    async def settings_create_token(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "POST", "/vault/tokens", json=await request.json()
        )
        return JSONResponse(body, status_code=status)

    @app.delete("/api/settings/tokens/{token_id}")
    async def settings_revoke_token(token_id: str, request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "DELETE", f"/vault/tokens/{quote(token_id, safe='')}"
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/admin/users")
    async def admin_list_users(request: Request) -> JSONResponse:
        _require_admin_user(request)
        status, body = await proxy_user_json(request, "GET", "/vault/users")
        return JSONResponse(body, status_code=status)

    @app.post("/api/admin/users")
    async def admin_create_user(request: Request) -> JSONResponse:
        _require_admin_user(request)
        status, body = await proxy_user_json(
            request, "POST", "/vault/users", json=await request.json()
        )
        return JSONResponse(body, status_code=status)

    @app.patch("/api/admin/users/{user_id}")
    async def admin_update_user(user_id: str, request: Request) -> JSONResponse:
        _require_admin_user(request)
        status, body = await proxy_user_json(
            request,
            "PATCH",
            f"/vault/users/{quote(user_id, safe='')}",
            json=await request.json(),
        )
        return JSONResponse(body, status_code=status)

    @app.delete("/api/admin/users/{user_id}")
    async def admin_delete_user(user_id: str, request: Request) -> JSONResponse:
        _require_admin_user(request)
        status, body = await proxy_user_json(
            request, "DELETE", f"/vault/users/{quote(user_id, safe='')}"
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/settings/retention")
    async def settings_get_retention(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(request, "GET", "/vault/settings/retention")
        if status == 200 and isinstance(body, dict):
            return JSONResponse(build_retention_response(body), status_code=200)
        return JSONResponse(body, status_code=status)

    @app.get("/api/settings/routing")
    async def settings_get_routing(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(request, "GET", "/vault/settings/routing")
        return JSONResponse(body, status_code=status)

    @app.put("/api/settings/routing")
    async def settings_put_routing(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "PUT", "/vault/settings/routing", json=await request.json()
        )
        return JSONResponse(body, status_code=status)

    @app.put("/api/admin/settings/retention")
    async def admin_update_retention(request: Request) -> JSONResponse:
        _require_admin_user(request)
        status, body = await proxy_user_json(
            request, "PUT", "/vault/settings/retention", json=await request.json()
        )
        if status == 200 and isinstance(body, dict):
            merged = build_retention_response(body)
            store.recalculate_expiration(merged["effective_job_ttl_seconds"])
            return JSONResponse(merged, status_code=200)
        return JSONResponse(body, status_code=status)

    @app.post("/api/references")
    async def upload_references(request: Request) -> JSONResponse:
        form = await request.form()
        uploads = [
            value for _, value in form.multi_items() if isinstance(value, UploadFile)
        ]
        if not uploads:
            raise HTTPException(status_code=400, detail="No files supplied")
        files = []
        for upload in uploads:
            upload.file.seek(0)
            files.append(
                (
                    "files",
                    (
                        upload.filename or "reference",
                        upload.file,
                        upload.content_type or "application/octet-stream",
                    ),
                )
            )
        status, body = await proxy_json(
            "POST", "/media/references", files=files, timeout=600
        )
        if status < 400 and isinstance(body, dict) and isinstance(body.get("data"), list):
            for item in body["data"]:
                if isinstance(item, dict) and item.get("id"):
                    item["preview_url"] = f"/api/references/{quote(str(item['id']), safe='')}"
        return JSONResponse(body, status_code=status)

    @app.get("/api/references/{reference_id}")
    async def get_reference(reference_id: str):
        url = f"/media/references/{quote(reference_id, safe='')}"
        req = proxy.build_request("GET", url)
        response = await proxy.send(req, stream=True)
        if response.is_error:
            content = await response.aread()
            await response.aclose()
            try:
                body = json.loads(content)
            except ValueError:
                body = {"error": "reference_not_found"}
            return JSONResponse(body, status_code=response.status_code)

        async def stream() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    yield chunk
            finally:
                await response.aclose()

        content_type = response.headers.get("content-type") or "application/octet-stream"
        return StreamingResponse(
            stream(),
            media_type=content_type,
            headers={"Cache-Control": "private, max-age=300"},
        )

    @app.delete("/api/references/{reference_id}")
    async def delete_reference(reference_id: str) -> JSONResponse:
        status, body = await proxy_json(
            "DELETE", f"/media/references/{quote(reference_id, safe='')}"
        )
        return JSONResponse(body, status_code=status)

    @app.post("/api/videos")
    async def create_video(request: Request) -> JSONResponse:
        data = await request.json()
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="JSON object required")
        upstream = {
            key: value for key, value in data.items() if not key.startswith("ui_")
        }
        owner_id, _ = _owner_context(request)
        # Longer than the proxy's Omni create timeout, so a slow create is kept.
        status, body = await proxy_user_json(
            request, "POST", "/videos", json=upstream, timeout=660
        )
        if status < 400:
            body = store.add(body, data, owner_id=owner_id)
        return JSONResponse(body, status_code=status)

    @app.get("/api/videos")
    async def list_videos(request: Request) -> dict[str, Any]:
        owner_id, is_admin = _owner_context(request)
        return {
            "object": "list",
            "data": store.list("video", owner_id=owner_id or None, include_unowned=is_admin),
        }

    @app.get("/api/videos/{task_id}")
    async def get_video(task_id: str, request: Request) -> JSONResponse:
        owner_id, is_admin = _owner_context(request)
        if not store.can_access(task_id, owner_id, include_unowned=is_admin):
            raise HTTPException(status_code=404, detail="Job not found")
        status, body = await proxy_user_json(
            request, "GET", f"/videos/{quote(task_id, safe='')}"
        )
        if status < 400:
            store.update(task_id, body, effective_job_ttl_seconds())
            body = store.get(task_id) or body
        return JSONResponse(body, status_code=status)

    @app.delete("/api/videos/{task_id}")
    async def delete_video(task_id: str, request: Request) -> JSONResponse:
        owner_id, is_admin = _owner_context(request)
        if not store.can_access(task_id, owner_id, include_unowned=is_admin):
            raise HTTPException(status_code=404, detail="Job not found")
        status, body = await proxy_user_json(
            request, "DELETE", f"/videos/{quote(task_id, safe='')}"
        )
        if status < 400 or status == 404:
            store.delete(task_id)
        return JSONResponse(body, status_code=status)

    async def stream_proxy_file(
        request: Request,
        task_id: str,
        suffix: str,
        stem: str,
        default_extension: str,
        params: dict[str, str] | None = None,
    ) -> StreamingResponse | JSONResponse:
        owner_id, is_admin = _owner_context(request)
        if not store.can_access(task_id, owner_id, include_unowned=is_admin):
            raise HTTPException(status_code=404, detail="Job not found")
        url = f"/videos/{quote(task_id, safe='')}/{suffix}"
        proxy_req = proxy.build_request(
            "GET", url, params=params or None, headers=_user_headers(request) or None
        )
        response = await proxy.send(proxy_req, stream=True)
        if response.is_error:
            content = await response.aread()
            await response.aclose()
            try:
                body = json.loads(content)
            except ValueError:
                body = {"error": "download_failed"}
            return JSONResponse(body, status_code=response.status_code)

        async def stream() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    yield chunk
            finally:
                await response.aclose()

        content_type = response.headers.get("content-type")
        extension = (
            mimetypes.guess_extension(content_type.split(";", 1)[0].strip())
            if content_type
            else None
        )
        headers = {
            "Content-Disposition": f'inline; filename="{stem}{extension or default_extension}"'
        }
        return StreamingResponse(
            stream(),
            media_type=content_type,
            headers=headers,
        )

    @app.get("/api/videos/{task_id}/content")
    async def video_content(task_id: str, request: Request):
        # variant (video, audio, watermarked, product_image_1 …), output, format
        params = {
            key: value
            for key, value in request.query_params.items()
            if key in {"variant", "output", "format"}
        }
        return await stream_proxy_file(request, task_id, "content", "result", ".mp4", params)

    @app.get("/api/kling/effects")
    async def kling_effects(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(request, "GET", "/providers/kling/effects")
        return JSONResponse(body, status_code=status)

    @app.get("/api/assets")
    async def list_assets(request: Request) -> JSONResponse:
        params = {"provider": "kling", **dict(request.query_params)}
        status, body = await proxy_user_json(request, "GET", "/assets", params=params)
        return JSONResponse(body, status_code=status)

    @app.post("/api/assets")
    async def create_asset(request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "POST", "/assets", json=await request.json()
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/assets/{asset_id}")
    async def get_asset(asset_id: str, request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "GET", f"/assets/{quote(asset_id, safe='')}"
        )
        return JSONResponse(body, status_code=status)

    @app.delete("/api/assets/{asset_id}")
    async def delete_asset(asset_id: str, request: Request) -> JSONResponse:
        status, body = await proxy_user_json(
            request, "DELETE", f"/assets/{quote(asset_id, safe='')}"
        )
        return JSONResponse(body, status_code=status)

    @app.get("/api/videos/{task_id}/last-frame")
    async def last_frame(task_id: str, request: Request):
        return await stream_proxy_file(request, task_id, "last_frame", task_id, ".png")

    @app.get("/api/images")
    async def list_images(request: Request) -> dict[str, Any]:
        owner_id, is_admin = _owner_context(request)
        return {
            "object": "list",
            "data": store.list("image", owner_id=owner_id or None, include_unowned=is_admin),
        }

    @app.post("/api/images")
    async def create_image(request: Request) -> JSONResponse:
        data = await request.json()
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="JSON object required")
        upstream = {
            key: value for key, value in data.items() if not key.startswith("ui_")
        }
        owner_id, _ = _owner_context(request)
        status, body = await proxy_user_json(
            request, "POST", "/images", json=upstream, timeout=300
        )
        if status < 400 and isinstance(body, dict) and body.get("id"):
            stored_request = {**data, "ui_modality": "image"}
            body = store.add(body, stored_request, owner_id=owner_id)
        return JSONResponse(body, status_code=status)

    @app.delete("/api/images/{task_id}")
    async def delete_image(task_id: str, request: Request) -> JSONResponse:
        owner_id, is_admin = _owner_context(request)
        if not store.can_access(task_id, owner_id, include_unowned=is_admin):
            raise HTTPException(status_code=404, detail="Job not found")
        status, body = await proxy_user_json(
            request, "DELETE", f"/images/{quote(task_id, safe='')}"
        )
        if status < 400 or status == 404:
            store.delete(task_id)
        return JSONResponse(body, status_code=status)

    @app.get("/api/images/{task_id}/content")
    async def image_content(task_id: str, request: Request):
        owner_id, is_admin = _owner_context(request)
        if not store.can_access(task_id, owner_id, include_unowned=is_admin):
            raise HTTPException(status_code=404, detail="Job not found")
        params = {
            key: value
            for key, value in request.query_params.items()
            if key in {"variant", "output", "format"}
        }
        url = f"/images/{quote(task_id, safe='')}/content"
        req = proxy.build_request(
            "GET", url, params=params or None, headers=_user_headers(request) or None
        )
        response = await proxy.send(req, stream=True)
        if response.is_error:
            content = await response.aread()
            await response.aclose()
            try:
                body = json.loads(content)
            except ValueError:
                body = {"error": "download_failed"}
            return JSONResponse(body, status_code=response.status_code)

        async def stream() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    yield chunk
            finally:
                await response.aclose()

        content_type = response.headers.get("content-type")
        extension = (
            mimetypes.guess_extension(content_type.split(";", 1)[0].strip())
            if content_type
            else None
        )
        headers = {
            "Content-Disposition": f'inline; filename="image{extension or ".png"}"'
        }
        return StreamingResponse(stream(), media_type=content_type, headers=headers)

    resolved_static = static_dir or Path(__file__).resolve().parent / "static"
    if resolved_static.is_dir():
        app.mount("/", StaticFiles(directory=resolved_static, html=True), name="studio")

    return app
