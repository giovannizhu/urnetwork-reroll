"""Structured HTTP error mapping for web routes (no secrets in responses or logs)."""

from __future__ import annotations

from fastapi.responses import JSONResponse

from urnetwork_reroll.core.models import ErrorResponse
from urnetwork_reroll.core.urnetwork import URnetworkError

ERROR_STATUS_MAP: dict[str, int] = {
    "INVALID_AUTH_CODE": 401,
    "AUTH_CODE_CONFLICT": 409,
    "SESSION_LIMIT_REACHED": 409,
    "SESSION_EXPIRED": 401,
    "UPSTREAM_ERROR": 502,
    "PRO_MULTI_PROXY_UNSUPPORTED": 409,
    "CONFIRM_REPLACE_REQUIRED": 409,
    "NO_ACTIVE_PROXY": 404,
    "CONCURRENT_HUNT_IP_LIMIT": 429,
    "CONCURRENT_HUNT_GLOBAL_LIMIT": 429,
    "MAX_ROLLS_EXCEEDED": 422,
    "INVALID_COUNTRY": 422,
    "INVALID_MAX_ROLLS": 422,
}


def error_response(
    error_code: str,
    message: str,
    *,
    status_code: int | None = None,
) -> JSONResponse:
    resolved_status = status_code or ERROR_STATUS_MAP.get(error_code, 500)
    payload = ErrorResponse(error_code=error_code, message=message)
    return JSONResponse(status_code=resolved_status, content=payload.model_dump())


def from_urnetwork_error(exc: URnetworkError) -> JSONResponse:
    return error_response(exc.error_code, exc.message)
