from uuid import UUID
from fastapi import APIRouter, Depends, Query
from app.config import settings
from app.database import db
from app.exceptions import AppException
from app.security import require_client_id, verify_optional_access_token

router = APIRouter(
    prefix="/api/v1/sessions",
    tags=["Sessions & History"],
    dependencies=[Depends(verify_optional_access_token)],
)


@router.get("")
def list_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    client_id: str = Depends(require_client_id),
) -> dict:
    items = db.list_sessions(client_id=client_id, limit=limit, offset=offset)
    return {
        "sessions": items,
        "history_enabled": settings.enable_history_storage,
    }


@router.get("/{session_id}")
def get_session(
    session_id: UUID,
    client_id: str = Depends(require_client_id),
) -> dict:
    detail = db.get_session_detail(str(session_id), client_id)
    if not detail:
        raise AppException(404, "SESSION_NOT_FOUND", "Không tìm thấy phiên debugging được yêu cầu.")
    return detail


@router.delete("/{session_id}")
def delete_session(
    session_id: UUID,
    client_id: str = Depends(require_client_id),
) -> dict:
    deleted = db.delete_session(str(session_id), client_id)
    if not deleted:
        raise AppException(404, "SESSION_NOT_FOUND", "Không tìm thấy phiên debugging để xóa.")
    return {
        "session_id": str(session_id),
        "deleted": True,
    }
