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


def require_user_id(x_user_id: str | None = Header(default=None, alias="X-User-Id")) -> str:
    if not x_user_id or not x_user_id.strip():
        raise AppException(400, "MISSING_USER_ID", "Thiếu header bắt buộc X-User-Id.")
    return x_user_id.strip()


def get_optional_user_id(x_user_id: str | None = Header(default=None, alias="X-User-Id")) -> str:
    if x_user_id and x_user_id.strip():
        return x_user_id.strip()
    return "anonymous-local-user"


def require_admin_key(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> str:
    expected = settings.admin_api_key.strip()
    if not x_admin_key or not x_admin_key.strip():
        raise AppException(401, "UNAUTHORIZED", "Thiếu header quản trị X-Admin-Key.")
    if x_admin_key.strip() != expected:
        raise AppException(403, "FORBIDDEN", "X-Admin-Key không hợp lệ.")
    return x_admin_key.strip()
