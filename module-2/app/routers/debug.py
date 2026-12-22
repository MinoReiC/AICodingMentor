from uuid import UUID

from fastapi import APIRouter, Depends, Request
from app.schemas import DebugAnalyzeRequest, DebugAnalyzeResponse
from app.security import get_optional_user_id, verify_optional_access_token
from app.services.orchestrator import (
    cancel_debug_orchestration,
    run_debug_orchestration,
)

router = APIRouter(prefix="/api/v1/debug", tags=["Debug Orchestration"])


@router.post(
    "/analyze",
    response_model=DebugAnalyzeResponse,
    dependencies=[Depends(verify_optional_access_token)],
)
async def analyze_code(
    payload: DebugAnalyzeRequest,
    request: Request,
    user_id: str = Depends(get_optional_user_id),
) -> DebugAnalyzeResponse:
    req_id = str(payload.request_id) if payload.request_id else getattr(request.state, "request_id", "")
    return await run_debug_orchestration(payload, request_id=req_id, user_id=user_id)


@router.post(
    "/cancel/{request_id}",
    dependencies=[Depends(verify_optional_access_token)],
)
async def cancel_analysis(request_id: UUID) -> dict[str, object]:
    cancelled = await cancel_debug_orchestration(str(request_id))
    return {"request_id": str(request_id), "cancelled": cancelled}
