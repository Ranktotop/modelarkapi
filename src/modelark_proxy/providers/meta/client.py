"""Authenticated Meta Model API client (`https://api.meta.ai/v1`)."""

from __future__ import annotations

from typing import Any

import httpx

from ...config import Settings
from ...errors import ApiError
from ...retry import with_retry

DEFAULT_FILE_EXPIRY_SECONDS = 86_400


def meta_error(status: int, body: Any) -> ApiError:
    """Map a Meta Model API error response to a unified ApiError."""
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        code = err.get("code")
        err_type = err.get("type")
        message = err.get("message")
        param = err.get("param")
    else:
        code = body.get("code") if isinstance(body, dict) else None
        err_type = body.get("type") if isinstance(body, dict) else None
        message = body.get("message") if isinstance(body, dict) else None
        param = body.get("param") if isinstance(body, dict) else None

    code_str = str(code) if code is not None else None
    type_str = str(err_type) if err_type is not None else None
    param_str = str(param) if param is not None else None
    detail = message or f"HTTP {status}"
    text = (
        f"Meta Model API rejected the request ({param_str}): {detail}"
        if param_str
        else f"Meta Model API rejected the request: {detail}"
    )

    if status == 401 or code_str == "invalid_api_key" or type_str == "authentication_error":
        return ApiError(
            text, 503, "upstream_credentials_invalid", provider_code=code_str
        )
    if status == 402 or type_str == "billing_error" or code_str == "billing_not_configured":
        return ApiError(text, 402, "billing", provider_code=code_str)
    if code_str == "content_policy_violation":
        return ApiError(text, 400, "content_policy", provider_code=code_str)
    if status == 429 or type_str == "rate_limit_error" or code_str == "rate_limit_exceeded":
        return ApiError(
            text, 429, "rate_limited", retryable=True, provider_code=code_str
        )
    if code_str == "model_not_found":
        return ApiError(text, 404, "model_unavailable", provider_code=code_str)
    if status == 404 or code_str in {"video_not_found", "file_not_found"}:
        return ApiError(text, 404, "not_found", provider_code=code_str)
    if status == 403 or code_str == "user_blocked":
        return ApiError(text, 403, "upstream_forbidden", provider_code=code_str)
    if status == 413 or code_str == "payload_too_large":
        return ApiError(text, 413, "invalid_request", provider_code=code_str)
    if status == 400 or type_str == "invalid_request_error":
        return ApiError(text, 400, "invalid_request", provider_code=code_str)
    return ApiError(
        text, 502, "upstream_error", retryable=True, provider_code=code_str
    )


class MetaClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http = http

    @property
    def base(self) -> str:
        return self.settings.meta_base_url.rstrip("/")

    def auth_headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self.settings.meta_api_key}"}

    async def raw(
        self,
        method: str,
        path: str,
        *,
        extra_headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Send an authenticated request and return the JSON body."""
        headers = self.auth_headers()
        if extra_headers:
            headers.update(extra_headers)
        if method == "POST":
            kwargs.setdefault("timeout", self.settings.create_timeout_seconds)
        response = await with_retry(
            lambda: self.http.request(
                method, f"{self.base}{path}", headers=headers, **kwargs
            ),
            attempts=self.settings.upstream_retry_attempts,
            backoff_seconds=self.settings.upstream_retry_backoff_seconds,
            max_backoff_seconds=self.settings.upstream_retry_max_backoff_seconds,
            description=f"Meta {method} {path}",
        )
        try:
            body = response.json()
        except ValueError:
            body = {"message": response.text.strip() or f"HTTP {response.status_code}"}
        if response.is_error or not isinstance(body, dict):
            raise meta_error(response.status_code, body)
        return body

    async def upload_file(
        self,
        data: bytes,
        filename: str,
        mime_type: str,
        *,
        expires_after_seconds: int = DEFAULT_FILE_EXPIRY_SECONDS,
    ) -> str:
        """Upload media to Meta's Files API (`POST /files`) and return its `file_id`.

        Sends `purpose` and `expires_after` fields before the `file` part as
        recommended by Meta for lower upload latency.
        """
        form_fields = {
            "purpose": "user_data",
            "expires_after[anchor]": "created_at",
            "expires_after[seconds]": str(expires_after_seconds),
        }
        uploaded = await self.raw(
            "POST",
            "/files",
            data=form_fields,
            files={"file": (filename, data, mime_type)},
        )
        file_id = uploaded.get("id")
        if not file_id:
            raise ApiError(
                "Meta Files API did not return a file id", 502, "upstream_error"
            )
        return str(file_id)
