from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppException(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "request_id": request_id,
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
                "code": exc.code,
                "message": exc.message,
            },
        },
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    issues = exc.errors()
    field = ".".join(str(x) for x in issues[0]["loc"][1:]) if issues else "payload"
    msg = issues[0]["msg"] if issues else "Dữ liệu yêu cầu không hợp lệ."
    return JSONResponse(
        status_code=400,
        content={
            "request_id": request_id,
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
                "code": "INVALID_PAYLOAD",
                "message": f"Dữ liệu không hợp lệ tại '{field}': {msg}",
            },
        },
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=500,
        content={
            "request_id": request_id,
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
                "code": "INTERNAL_SERVER_ERROR",
                "message": "Đã xảy ra lỗi nội bộ tại Backend Orchestrator. Vui lòng thử lại.",
            },
        },
    )
