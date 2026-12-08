import httpx
from fastapi import APIRouter
from app.config import settings
from app.database import db

router = APIRouter(prefix="/api/v1", tags=["Health"])


@router.get("/health")
async def health_check() -> dict:
    ai_status = {"status": "mocked", "service": "module3-ai-rag-engine"}
    if not settings.mock_ai_mode:
        url = f"{settings.ai_engine_url.rstrip('/')}/internal/v1/health"
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(url)
            if resp.status_code == 200:
                ai_status = resp.json()
            else:
                ai_status = {"status": "degraded", "service": "module3-ai-rag-engine", "http_status": resp.status_code}
        except Exception:
            ai_status = {"status": "unreachable", "service": "module3-ai-rag-engine"}

    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "database": db.backend_type,
        "mock_ai_mode": settings.mock_ai_mode,
        "ai_engine": ai_status,
    }
