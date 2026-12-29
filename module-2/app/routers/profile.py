from fastapi import APIRouter, Depends, Query
from app.database import db
from app.schemas import UserMistakesResponse
from app.security import require_client_id, verify_optional_access_token

router = APIRouter(
    prefix="/api/v1/profile",
    tags=["Learner Profile & Mistakes"],
    dependencies=[Depends(verify_optional_access_token)],
)


@router.get("/mistakes", response_model=UserMistakesResponse)
def get_user_mistakes(
    limit: int = Query(default=5, ge=1, le=20),
    client_id: str = Depends(require_client_id),
) -> UserMistakesResponse:
    items = db.get_top_user_mistakes(client_id=client_id, limit=limit)
    total_count = sum(int(item.get("count") or 0) for item in items)
    return UserMistakesResponse(
        client_id=client_id,
        mistakes=items,
        total_recorded=total_count,
        storage_backend=db.backend_type,
    )


@router.delete("/mistakes")
def reset_user_mistakes(
    client_id: str = Depends(require_client_id),
) -> dict:
    cleared = db.clear_user_mistakes(client_id=client_id)
    return {"client_id": client_id, "cleared": cleared}
