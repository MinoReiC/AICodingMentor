"""Internal HTTP entry point for Module 2."""

import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter, ValidationError

from app.ai import AIServiceError, configured_ollama
from app.diagnosis import diagnose
from app.rag import RagUnavailableError, rag_service
from app.routers import rag
from app.schemas import DiagnoseRequest, DiagnoseResponse, ErrorDetails, ErrorResponse, RequestId
from app.security import require_internal_token

logger = logging.getLogger(__name__)


class UTF8JSONResponse(JSONResponse):
    def init_headers(self, headers=None):
        super().init_headers(headers)
        self.headers["content-type"] = "application/json; charset=utf-8"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        await asyncio.to_thread(rag_service.initialize)
    except RagUnavailableError:
        logger.error("rag_startup_degraded failure_type=%s", rag_service.failure_code)
    yield


app = FastAPI(
    title="Module 3 — AI & RAG Engine",
    version="0.2.0",
    default_response_class=UTF8JSONResponse,
    lifespan=lifespan,
)
request_id_adapter = TypeAdapter(RequestId)
SUPPORTED_LANGUAGES = {"python", "java", "cpp", "javascript", "plaintext"}
LANGUAGE_ALIASES = {"py": "python", "c": "cpp", "c++": "cpp", "js": "javascript", "javascriptreact": "javascript"}


@app.get("/internal/v1/health")
async def health():
    rag_status = rag_service.status
    try:
        base_url, model_name = configured_ollama()
        async with httpx.AsyncClient(timeout=1.5) as client:
            response = await client.get(f"{base_url}/api/tags")
        response.raise_for_status()
        tag_body = response.json()
        model_tags = tag_body.get("models", []) if isinstance(tag_body, dict) else []
        model_ready = any(
            item.get("name") == model_name or item.get("model") == model_name
            for item in model_tags
        )
        ollama_status = "up" if model_ready else "model_missing"
    except (AIServiceError, httpx.HTTPError, ValueError, TypeError):
        ollama_status = "unavailable"
    status = "ok" if ollama_status == "up" and rag_status == "ready" else "degraded"
    return {
        "status": status,
        "service": "module3-ai-rag-engine",
        "ollama_status": ollama_status,
        "rag_status": rag_status,
    }


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    request_id = None
    candidates = [request.headers.get("X-Request-Id")]
    if isinstance(error.body, dict):
        candidates.append(error.body.get("request_id"))
    for candidate in candidates:
        try:
            request_id = request_id_adapter.validate_python(candidate)
            break
        except ValidationError:
            continue

    issue = error.errors()[0]
    field = ".".join(map(str, issue["loc"][1:])) or "request"
    response = ErrorResponse(
        request_id=request_id,
        error=ErrorDetails(code="INVALID_PAYLOAD", message=f"Dữ liệu không hợp lệ tại {field}."),
    )
    return UTF8JSONResponse(status_code=400, content=response.model_dump())


@app.exception_handler(AIServiceError)
async def ai_service_error(request: Request, error: AIServiceError):
    request_id = None
    try:
        request_id = request_id_adapter.validate_python(request.headers.get("X-Request-Id"))
    except ValidationError:
        pass
    logger.warning(
        "ai_service_error request_id=%s status=%s error_code=%s",
        request_id,
        error.status_code,
        error.error_code,
    )
    response = ErrorResponse(
        request_id=request_id,
        error=ErrorDetails(code=error.error_code, message=str(error)),
    )
    return UTF8JSONResponse(status_code=error.status_code, content=response.model_dump())


@app.post(
    "/internal/v1/ai/diagnose",
    response_model=DiagnoseResponse,
    responses={status: {"model": ErrorResponse} for status in (400, 401, 422, 502, 503, 504)},
)
async def diagnose_code(
    payload: DiagnoseRequest,
    _auth: None = Depends(require_internal_token),
):
    normalized_language = (payload.language or "plaintext").strip().lower()
    normalized_language = LANGUAGE_ALIASES.get(normalized_language, normalized_language)
    if normalized_language not in SUPPORTED_LANGUAGES:
        raise AIServiceError(
            "Ngôn ngữ chưa được hỗ trợ. Hãy dùng Python, Java, C++ hoặc JavaScript.",
            status_code=422,
            error_code="UNSUPPORTED_LANGUAGE",
        )
    payload.language = normalized_language
    return await diagnose(payload)


app.include_router(rag.router)
