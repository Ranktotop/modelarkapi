"""Authenticated Alibaba Cloud Model Studio (DashScope) API client.

Uses workspace-specific regional endpoints:
`https://{WorkspaceId}.{region}.maas.aliyuncs.com`
"""

from __future__ import annotations

from typing import Any

import httpx

from ...config import Settings
from ...errors import ApiError
from ...retry import with_retry

AUTH_CODES = {
    "InvalidApiKey",
    "Unauthorized",
    "InvalidAccessKeyId",
}
BILLING_CODES = {
    "Arrearage",
    "AllocationQuota",
    "AllocationQuota.FreeTierOnly",
    "QuotaExhausted",
    "InsufficientBalance",
}
CONTENT_CODES = {
    "DataInspectionFailed",
    "ContentPolicyViolation",
    "InappropriateContent",
}
RATE_LIMIT_CODES = {
    "Throttling",
    "Throttling.RateQuota",
    "Throttling.AllocationQuota",
    "LimitRequests",
    "TooManyRequests",
}
MODEL_NOT_FOUND_CODES = {
    "ModelNotFound",
    "InvalidModel",
}


def alibaba_error(status: int, body: Any) -> ApiError:
    """Map an Alibaba Cloud Model Studio error response to a unified ApiError."""
    code = body.get("code") if isinstance(body, dict) else None
    message = body.get("message") if isinstance(body, dict) else None
    code_str = str(code) if code is not None else None
    text = f"Alibaba Cloud rejected the request: {message or f'HTTP {status}'}"
    if code_str in AUTH_CODES or status == 401:
        return ApiError(
            text, 503, "upstream_credentials_invalid", provider_code=code_str
        )
    if code_str in BILLING_CODES or (
        code_str and code_str.startswith(("Arrearage", "AllocationQuota"))
    ):
        return ApiError(text, 402, "billing", provider_code=code_str)
    if code_str in CONTENT_CODES:
        return ApiError(text, 400, "content_policy", provider_code=code_str)
    if (
        code_str in RATE_LIMIT_CODES
        or (code_str and code_str.startswith("Throttling"))
        or status == 429
    ):
        return ApiError(
            text, 429, "rate_limited", retryable=True, provider_code=code_str
        )
    if code_str in MODEL_NOT_FOUND_CODES or status == 404:
        return ApiError(text, 404, "model_unavailable", provider_code=code_str)
    if status == 403 or (code_str and code_str.startswith("AccessDenied")):
        return ApiError(text, 403, "upstream_forbidden", provider_code=code_str)
    if status == 400 or (
        code_str and (code_str.startswith(("Invalid", "BadRequest")))
    ):
        return ApiError(text, 400, "invalid_request", provider_code=code_str)
    return ApiError(
        text, 502, "upstream_error", retryable=True, provider_code=code_str
    )


class AlibabaClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http = http

    @property
    def base(self) -> str:
        return self.settings.alibaba_resolved_base_url.rstrip("/")

    async def raw(
        self,
        method: str,
        path: str,
        *,
        extra_headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Send an authenticated request and return the JSON body."""
        headers = {"authorization": f"Bearer {self.settings.alibaba_api_key}"}
        if extra_headers:
            headers.update(extra_headers)
        if method == "POST":
            # POSTs may create paid tasks; never resend after connect, wait generously.
            kwargs.setdefault("timeout", self.settings.create_timeout_seconds)
        response = await with_retry(
            lambda: self.http.request(
                method, f"{self.base}{path}", headers=headers, **kwargs
            ),
            attempts=self.settings.upstream_retry_attempts,
            backoff_seconds=self.settings.upstream_retry_backoff_seconds,
            max_backoff_seconds=self.settings.upstream_retry_max_backoff_seconds,
            description=f"Alibaba {method} {path}",
        )
        try:
            body = response.json()
        except ValueError:
            body = {"message": response.text}
        if response.is_error or not isinstance(body, dict):
            raise alibaba_error(response.status_code, body)
        # Some DashScope errors return HTTP 200 with a non-empty `code` and no `output`.
        if body.get("code") and "output" not in body:
            raise alibaba_error(response.status_code, body)
        return body
