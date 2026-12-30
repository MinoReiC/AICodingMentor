import hmac
import os
from pathlib import Path

from dotenv import dotenv_values
from fastapi import Header

from app.ai import AIServiceError

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def _internal_token() -> str:
    config = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    return (config.get("MODULE3_INTERNAL_TOKEN") or "").strip()


def is_valid_internal_token(presented: str | None, expected: str) -> bool:
    return bool(presented and expected and hmac.compare_digest(presented, expected))


def require_internal_token(authorization: str | None = Header(default=None)) -> None:
    expected = _internal_token()
    if not expected:
        raise AIServiceError(
            "MODULE3_INTERNAL_TOKEN chưa được cấu hình.",
            status_code=503,
            error_code="INTERNAL_AUTH_NOT_CONFIGURED",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise AIServiceError(
            "Thiếu Bearer token cho API nội bộ.",
            status_code=401,
            error_code="INTERNAL_AUTH_REQUIRED",
        )
    presented = authorization.removeprefix("Bearer ").strip()
    if not is_valid_internal_token(presented, expected):
        raise AIServiceError(
            "Bearer token cho API nội bộ không hợp lệ.",
            status_code=401,
            error_code="INTERNAL_AUTH_REQUIRED",
        )
