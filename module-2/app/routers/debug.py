from fastapi import APIRouter, Depends, Request
from app.schemas import DebugAnalyzeRequest, DebugAnalyzeResponse
from app.security import get_optional_user_id, verify_optional_access_token
from app.services.orchestrator import run_debug_orchestration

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
