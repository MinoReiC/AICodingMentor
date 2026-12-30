import base64
import hashlib
import hmac
import json
import time
import uuid
from typing import Any

from fastapi import Header
from app.config import settings
from app.exceptions import AppException

_JWT_ISSUER = "ai-coding-mentor-backend"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def create_jwt_token(
    *,
    subject: str,
    role: str = "student",
    expires_minutes: int | None = None,
) -> tuple[str, int]:
    """Create a standard RFC 7519 HS256 JWT without external dependencies."""
    secret = settings.jwt_secret.strip()
    if not secret:
        raise AppException(
            503,
            "JWT_NOT_CONFIGURED",
            "Server chưa cấu hình JWT_SECRET để phát hành token định danh.",
        )
    ttl_minutes = expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    expires_in = max(60, int(ttl_minutes) * 60)
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": subject,
        "role": role,
        "iss": _JWT_ISSUER,
        "iat": now,
        "exp": now + expires_in,
    }
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    token = f"{header_b64}.{payload_b64}.{_b64url_encode(signature)}"
    return token, expires_in


def decode_jwt_token(token: str) -> dict[str, Any]:
    """Verify and decode an HS256 JWT; raise 401 on invalid/expired token."""
    secret = settings.jwt_secret.strip()
    if not secret:
        raise AppException(
            503,
            "JWT_NOT_CONFIGURED",
            "Server chưa cấu hình JWT_SECRET để xác thực token.",
        )
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AppException(401, "INVALID_TOKEN", "JWT không đúng định dạng.")
    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if not isinstance(header, dict) or header.get("alg") != "HS256":
            raise AppException(401, "INVALID_TOKEN", "Thuật toán JWT không được hỗ trợ.")
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = _b64url_encode(
            hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature_b64, expected_sig):
            raise AppException(401, "INVALID_TOKEN", "Chữ ký JWT không hợp lệ.")
        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(claims, dict):
            raise AppException(401, "INVALID_TOKEN", "Nội dung JWT không hợp lệ.")
    except AppException:
        raise
    except (ValueError, UnicodeDecodeError, TypeError):
        raise AppException(401, "INVALID_TOKEN", "Không thể giải mã JWT.") from None

    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or time.time() >= float(exp):
        raise AppException(401, "INVALID_TOKEN", "JWT đã hết hạn.")
    return claims


def verify_optional_access_token(authorization: str | None = Header(default=None)) -> None:
    expected_static = settings.access_token.strip()
    has_jwt_secret = bool(settings.jwt_secret.strip())

    if settings.require_jwt_auth:
        if not authorization or not authorization.startswith("Bearer "):
            raise AppException(401, "UNAUTHORIZED", "Thiếu header Authorization: Bearer <jwt>.")
        token = authorization.removeprefix("Bearer ").strip()
        decode_jwt_token(token)
        return

    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        if expected_static and hmac.compare_digest(token, expected_static):
            return
        if has_jwt_secret and token.count(".") == 2:
            decode_jwt_token(token)
            return
        if expected_static:
            raise AppException(401, "UNAUTHORIZED", "accessToken không hợp lệ.")
        return

    if expected_static:
        raise AppException(401, "UNAUTHORIZED", "Thiếu header Authorization: Bearer <accessToken>.")


def validate_client_id(value: str | None) -> str:
    if not value or not value.strip():
        raise AppException(400, "INVALID_PAYLOAD", "Thiếu header bắt buộc X-Client-Id.")
    try:
        client_id = uuid.UUID(value.strip())
    except ValueError:
        raise AppException(400, "INVALID_PAYLOAD", "X-Client-Id phải là UUID phiên bản 4.") from None
    if client_id.version != 4:
        raise AppException(400, "INVALID_PAYLOAD", "X-Client-Id phải là UUID phiên bản 4.")
    return str(client_id)


def require_client_id(x_client_id: str = Header(..., alias="X-Client-Id")) -> str:
    return validate_client_id(x_client_id)


def require_user_id(x_client_id: str = Header(..., alias="X-Client-Id")) -> str:
    return validate_client_id(x_client_id)


def get_optional_user_id(x_client_id: str = Header(..., alias="X-Client-Id")) -> str:
    return validate_client_id(x_client_id)


def require_admin_key(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> str:
    expected = settings.admin_api_key.strip()
    if not expected:
        raise AppException(503, "ADMIN_AUTH_NOT_CONFIGURED", "Chưa cấu hình ADMIN_API_KEY.")
    if not x_admin_key or not x_admin_key.strip():
        raise AppException(401, "UNAUTHORIZED", "Thiếu header quản trị X-Admin-Key.")
    if x_admin_key.strip() != expected:
        raise AppException(403, "FORBIDDEN", "X-Admin-Key không hợp lệ.")
    return x_admin_key.strip()
