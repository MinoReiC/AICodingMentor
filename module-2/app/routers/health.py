from datetime import datetime, timezone

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import db

router = APIRouter(prefix="/api/v1", tags=["Health"])


@router.get("/health")
async def health_check() -> JSONResponse:
    postgres_status = "up" if db.backend_type == "postgresql" else "down"
    ai_component = "down"
    if settings.mock_ai_mode:
        ai_status = {"status": "mocked", "service": "module3-ai-rag-engine"}
    else:
        url = f"{settings.ai_engine_url.rstrip('/')}/internal/v1/health"
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(url)
            if resp.status_code == 200:
                response_body = resp.json()
                ai_status = response_body if isinstance(response_body, dict) else {}
                ai_component = (
                    "up"
                    if ai_status.get("status") == "ok"
                    and (ai_status.get("llm_status") or ai_status.get("ollama_status")) == "up"
                    else "down"
                )
            else:
                ai_status = {"status": "degraded", "service": "module3-ai-rag-engine", "http_status": resp.status_code}
        except (httpx.HTTPError, ValueError):
            ai_status = {"status": "unreachable", "service": "module3-ai-rag-engine"}

    components = {
        "backend": "up",
        "postgres": postgres_status,
        "ai_engine": ai_component,
    }
    status = "healthy" if all(component == "up" for component in components.values()) else "degraded"
    body = {
        "status": status,
        "version": settings.app_version,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "components": components,
        "database": db.backend_type,
        "mock_ai_mode": settings.mock_ai_mode,
        "ai_engine": ai_status,
    }
    return JSONResponse(status_code=200, content=body)
