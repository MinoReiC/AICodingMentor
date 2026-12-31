from contextlib import asynccontextmanager
import uuid
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings, validate_runtime_config
from app.database import db
from app.exceptions import (
    AppException,
    app_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.routers import admin_knowledge, debug, documents, health, profile, sessions


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_runtime_config(settings)
    yield


app = FastAPI(
    title="Module 2 — Backend Orchestrator & Knowledge Gateway",
    version=settings.app_version,
    description="AI Coding Mentor for Guided Debugging and Error Explanation (Nhóm 3.3)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_guard_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    try:
        header_uuid = uuid.UUID(req_id)
        if header_uuid.version != 4:
            req_id = str(uuid.uuid4())
    except (ValueError, AttributeError, TypeError):
        req_id = str(uuid.uuid4())
    request.state.request_id = req_id

    if request.url.path == "/api/v1/debug/analyze" and request.method == "POST":
        content_length = request.headers.get("content-length")
        payload_limit_message = (
            f"Dung lượng payload phân tích vượt quá {settings.max_debug_payload_bytes // 1024} KB."
        )
        if content_length and content_length.isdigit() and int(content_length) > settings.max_debug_payload_bytes:
            db.log_audit(req_id, "payload_guard", 413, "PAYLOAD_TOO_LARGE")
            return JSONResponse(
                status_code=413,
                content={
                    "request_id": req_id,
                    "session_id": None,
                    "status": "error",
                    "level": None,
                    "hint_level": None,
                    "answer": None,
                    "suggested_code": None,
                    "references": [],
                    "confidence": None,
                    "validation": None,
                    "error": {
                        "code": "PAYLOAD_TOO_LARGE",
                        "message": payload_limit_message,
                    },
                },
            )
        body = await request.body()
        if len(body) > settings.max_debug_payload_bytes:
            db.log_audit(req_id, "payload_guard", 413, "PAYLOAD_TOO_LARGE")
            return JSONResponse(
                status_code=413,
                content={
                    "request_id": req_id,
                    "session_id": None,
                    "status": "error",
                    "level": None,
                    "hint_level": None,
                    "answer": None,
                    "suggested_code": None,
                    "references": [],
                    "confidence": None,
                    "validation": None,
                    "error": {
                        "code": "PAYLOAD_TOO_LARGE",
                        "message": payload_limit_message,
                    },
                },
            )

    response = await call_next(request)
    response.headers["X-Request-Id"] = getattr(request.state, "request_id", req_id)
    return response


app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

app.include_router(health.router)
app.include_router(debug.router)
app.include_router(sessions.router)
app.include_router(documents.router)
app.include_router(admin_knowledge.router)
app.include_router(profile.router)
