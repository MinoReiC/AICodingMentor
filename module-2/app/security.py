import uuid

from fastapi import Header
from app.config import settings
from app.exceptions import AppException


def verify_optional_access_token(authorization: str | None = Header(default=None)) -> None:
    expected = settings.access_token.strip()
    if not expected:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise AppException(401, "UNAUTHORIZED", "Thiếu header Authorization: Bearer <accessToken>.")
    token = authorization.removeprefix("Bearer ").strip()
    if token != expected:
        raise AppException(401, "UNAUTHORIZED", "accessToken không hợp lệ.")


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
