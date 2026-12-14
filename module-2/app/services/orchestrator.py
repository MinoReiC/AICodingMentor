import logging
import time
import uuid

import httpx
from pydantic import ValidationError

from app.config import settings
from app.database import SessionOwnershipError, db
from app.exceptions import AppException
from app.schemas import (
    ConfidenceReport,
    Contract2DiagnoseRequest,
    Contract2DiagnoseResponse,
    DebugAnalyzeRequest,
    DebugAnalyzeResponse,
    HintLevel,
    HistoryMessage,
    SelectedLevel,
    ValidationCheck,
    ValidationReport,
)
from app.services.output_guard import find_pedagogy_violations
from app.services.parser import extract_code_window, parse_error_context

LEVEL_TO_HINT: dict[SelectedLevel, HintLevel] = {
    "BASIC_HINT": "Level 1",
    "DETAILED_EXPLANATION": "Level 2",
    "SOLUTION": "Level 3",
}
logger = logging.getLogger(__name__)


def _build_mock_ai_response(payload: Contract2DiagnoseRequest) -> dict:
    error_type = payload.parsed_error.error_type if payload.parsed_error else "Unknown"
    error_line = payload.parsed_error.error_line if payload.parsed_error else None
    has_location = f" quanh dòng {error_line}" if error_line else ""

    if payload.hint_level == "Level 1":
        answer = (
            "1. Dấu hiệu cần quan sát\n"
            f"Hãy kiểm tra vùng xử lý dữ liệu{has_location} và cách chương trình xác định giới hạn hợp lệ.\n\n"
            "2. Câu hỏi gợi mở\n"
            "Giá trị biên ở lượt lặp cuối có còn nằm trong phạm vi dữ liệu thực tế không?"
        )
        suggested_code = None
    elif payload.hint_level == "Level 2":
        answer = (
            "1. Dấu hiệu\n"
            f"Backend nhận diện lỗi `{error_type}`{has_location}; đây là thông tin từ request, chưa phải kết quả chạy lại.\n\n"
            "2. Nguyên nhân cần kiểm tra\n"
            "Đối chiếu điều kiện dừng với số phần tử thực tế và xem chỉ số ở lượt cuối có vượt giới hạn không.\n\n"
            "3. Cách xác nhận\n"
            "Đặt breakpoint trước vị trí lỗi, kiểm tra chỉ số và kích thước dữ liệu ở lượt cuối; thử cả danh sách rỗng."
        )
        suggested_code = None
    else:
        original_code = payload.code_snippet
        suggested_code = None
        if "range(len(arr) + 1)" in original_code:
            suggested_code = original_code.replace("range(len(arr) + 1)", "range(len(arr))")
        if suggested_code:
            answer = (
                "1. Dấu hiệu\n"
                f"Request báo `{error_type}`{has_location} và snippet có cận lặp vượt quá số phần tử.\n\n"
                "2. Nguyên nhân\n"
                "Cận trên tạo thêm một lượt lặp với chỉ số bằng độ dài danh sách.\n\n"
                "3. Hướng sửa\n"
                "Bản sửa tối thiểu giữ nguyên phần còn lại của snippet và chỉ điều chỉnh cận lặp.\n\n"
                "4. Kiểm chứng\n"
                "Chạy lại với danh sách rỗng, một phần tử và nhiều phần tử; kết quả không được phát sinh IndexError."
            )
        else:
            answer = (
                "1. Dấu hiệu\n"
                f"Request báo `{error_type}`{has_location}, nhưng chưa đủ căn cứ để tạo bản vá an toàn.\n\n"
                "2. Nguyên nhân\n"
                "Cần xác nhận thêm dữ liệu và nhánh xử lý tại vị trí lỗi.\n\n"
                "3. Hướng sửa\n"
                "Chưa đưa ra code sửa để tránh thay đổi ngoài phạm vi có bằng chứng.\n\n"
                "4. Kiểm chứng\n"
                "Bổ sung snippet quanh lỗi và test tối thiểu tái hiện trước khi chọn bản sửa."
            )

    return {
        "request_id": payload.request_id,
        "session_id": payload.session_id,
        "hint_level": payload.hint_level,
        "status": "success",
        "level": payload.hint_level,
        "answer": answer,
        "suggested_code": suggested_code,
        "references": [],
        "confidence": {"level": "MEDIUM", "basis": ["Response mock, không phải kết quả Ollama thật."]},
        "validation": {
            "status": "partial",
            "checks": [
                {
                    "name": "mock_mode",
                    "status": "warning",
                    "detail": "MOCK_AI_MODE=true; chưa gọi Ollama hoặc ChromaDB.",
                },
                {
                    "name": "runtime_execution",
                    "status": "skipped",
                    "detail": "Code người dùng không được thực thi.",
                },
            ],
            "warnings": ["Đây là response mô phỏng; không dùng để nghiệm thu chất lượng AI."],
        },
        "error": None,
    }


def _validate_ai_response(
    body: object,
    *,
    request_id: str,
    session_id: str,
    hint_level: HintLevel,
    source_code: str,
) -> Contract2DiagnoseResponse:
    try:
        response = Contract2DiagnoseResponse.model_validate(body)
    except ValidationError:
        raise AppException(502, "AI_INVALID_RESPONSE", "Phản hồi AI Engine sai cấu trúc Contract 2.")

    if str(response.request_id) != request_id or str(response.session_id) != session_id:
        raise AppException(502, "AI_INVALID_RESPONSE", "ID trong phản hồi AI Engine không khớp request.")
    if response.hint_level != hint_level:
        raise AppException(502, "AI_INVALID_RESPONSE", "Cấp hướng dẫn trong phản hồi AI không khớp request.")
    if response.validation.status == "failed":
        raise AppException(502, "AI_INVALID_RESPONSE", "AI Engine đánh dấu kết quả không hợp lệ.")

    violations = find_pedagogy_violations(
        hint_level=hint_level,
        answer=response.answer,
        suggested_code=response.suggested_code,
        original_code=source_code,
    )
    if violations:
        raise AppException(502, "AI_INVALID_RESPONSE", "Phản hồi AI vi phạm quy tắc sư phạm.")
    return response


async def run_debug_orchestration(
    req: DebugAnalyzeRequest,
    *,
    request_id: str,
    user_id: str,
    client_id: str,
) -> DebugAnalyzeResponse:
    started = time.perf_counter()
    session_id = str(req.session_id) if req.session_id else str(uuid.uuid4())
    hint_level = LEVEL_TO_HINT[req.selected_level]

    owner = db.session_owner(session_id)
    if owner is not None and owner != client_id:
        db.log_audit(request_id, "session_access", 404, "SESSION_NOT_FOUND")
        raise AppException(404, "SESSION_NOT_FOUND", "Không tìm thấy phiên debugging được yêu cầu.")

    parsed_error = parse_error_context(req.language or "plaintext", req.diagnostics, req.terminal_log)
    code_snippet, line_offset = extract_code_window(req.code, req.file_context, parsed_error.error_line)
    raw_history = db.get_recent_messages(session_id, client_id=client_id, limit=5)
    history_items = [
        HistoryMessage(
            role="assistant" if message["role"] in ("assistant", "mentor") else "user",
            content=message["content"],
            hint_level=message.get("level") if message.get("level") in ("Level 1", "Level 2", "Level 3") else None,
        )
        for message in raw_history
    ]

    contract2_payload = Contract2DiagnoseRequest(
        request_id=request_id,
        session_id=session_id,
        user_id=user_id,
        use_user_docs=req.use_user_docs,
        message=req.message,
        code_snippet=code_snippet,
        relative_path=req.file_context.relative_path if req.file_context else None,
        line_offset=line_offset,
        language=req.language or "plaintext",
        hint_level=hint_level,
        parsed_error=parsed_error,
        raw_diagnostics=[item.model_dump(exclude_none=True) for item in req.diagnostics],
        terminal_log=req.terminal_log,
        conversation_history=history_items,
        execution_trace=None,
    )

    if settings.mock_ai_mode:
        ai_body: object = _build_mock_ai_response(contract2_payload)
    else:
        token = settings.module3_internal_token.strip()
        if not token:
            db.log_audit(request_id, "ai_orchestration", 503, "AI_SERVICE_UNAVAILABLE")
            raise AppException(
                503,
                "AI_SERVICE_UNAVAILABLE",
                "Module 2 chưa cấu hình MODULE3_INTERNAL_TOKEN.",
            )
        url = f"{settings.ai_engine_url.rstrip('/')}/internal/v1/ai/diagnose"
        try:
            async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
                response = await client.post(
                    url,
                    json=contract2_payload.model_dump(mode="json"),
                    headers={
                        "Authorization": f"Bearer {token}",
                        "X-Request-Id": request_id,
                    },
                )
        except httpx.TimeoutException:
            db.log_audit(request_id, "ai_orchestration", 504, "AI_ENGINE_TIMEOUT")
            raise AppException(
                504,
                "AI_ENGINE_TIMEOUT",
                "AI Engine vượt thời gian chờ 25 giây.",
            ) from None
        except httpx.HTTPError:
            db.log_audit(request_id, "ai_orchestration", 503, "AI_SERVICE_UNAVAILABLE")
            raise AppException(
                503,
                "AI_SERVICE_UNAVAILABLE",
                "Không thể kết nối tới AI & RAG Engine (Module 3).",
            ) from None

        if response.status_code >= 400:
            error_code = None
            error_message = None
            try:
                error_body = response.json()
                if isinstance(error_body, dict):
                    err = error_body.get("error")
                    if isinstance(err, dict):
                        error_code = err.get("code")
                        error_message = err.get("message")
            except ValueError:
                pass
            if response.status_code == 422 or error_code == "UNSUPPORTED_LANGUAGE":
                db.log_audit(request_id, "ai_orchestration", 400, "UNSUPPORTED_LANGUAGE")
                raise AppException(
                    400,
                    "UNSUPPORTED_LANGUAGE",
                    error_message or "Ngôn ngữ lập trình chưa được hỗ trợ.",
                )
            if response.status_code == 504 or error_code == "LLM_TIMEOUT":
                db.log_audit(request_id, "ai_orchestration", 504, "AI_ENGINE_TIMEOUT")
                raise AppException(504, "AI_ENGINE_TIMEOUT", "AI Engine vượt thời gian xử lý cho phép.")
            if response.status_code == 503 or error_code in {
                "AI_ENGINE_UNAVAILABLE",
                "AI_CONFIGURATION_INVALID",
                "INTERNAL_AUTH_NOT_CONFIGURED",
                "RAG_UNAVAILABLE",
            }:
                db.log_audit(request_id, "ai_orchestration", 503, "AI_SERVICE_UNAVAILABLE")
                raise AppException(503, "AI_SERVICE_UNAVAILABLE", "AI Engine hoặc kho tri thức hiện không khả dụng.")
            if error_code == "GUARDRAIL_VIOLATION":
                db.log_audit(request_id, "ai_orchestration", 502, "GUARDRAIL_VIOLATION")
                raise AppException(
                    502,
                    "GUARDRAIL_VIOLATION",
                    error_message or "Phản hồi AI vi phạm quy tắc sư phạm.",
                )
            if response.status_code == 502:
                logger.warning(
                    "module3_rejected_request request_id=%s error_code=%s",
                    request_id,
                    error_code or "unspecified",
                )
            db.log_audit(request_id, "ai_orchestration", 502, "AI_INVALID_RESPONSE")
            raise AppException(502, "AI_INVALID_RESPONSE", "AI Engine từ chối hoặc trả phản hồi không hợp lệ.")

        try:
            ai_body = response.json()
        except ValueError:
            db.log_audit(request_id, "ai_orchestration", 502, "AI_INVALID_RESPONSE")
            raise AppException(502, "AI_INVALID_RESPONSE", "Phản hồi AI Engine không phải JSON hợp lệ.") from None

    try:
        ai_response = _validate_ai_response(
            ai_body,
            request_id=request_id,
            session_id=session_id,
            hint_level=hint_level,
            source_code=code_snippet,
        )
    except AppException as error:
        logger.warning(
            "module3_response_validation_failed request_id=%s error_code=%s",
            request_id,
            error.code,
        )
        raise
    latency_ms = int((time.perf_counter() - started) * 1000)
    title = (
        req.file_context.relative_path
        if req.file_context and req.file_context.relative_path
        else req.message.strip()[:80] or f"Debug ({req.language})"
    )

    try:
        db.save_debug_turn(
            session_id=session_id,
            client_id=client_id,
            title=title,
            language=req.language or "plaintext",
            request_id=request_id,
            user_message=req.message,
            code_snippet=code_snippet,
            selected_level=req.selected_level,
            diagnostics=[item.model_dump(exclude_none=True) for item in req.diagnostics],
            terminal_log=req.terminal_log,
            response_id=str(uuid.uuid4()),
            answer=ai_response.answer,
            suggested_code=ai_response.suggested_code,
            references=[reference.model_dump() for reference in ai_response.references],
            latency_ms=latency_ms,
            user_msg_id=str(uuid.uuid4()),
            assistant_msg_id=str(uuid.uuid4()),
            hint_level=hint_level,
        )
    except SessionOwnershipError:
        db.log_audit(request_id, "session_write", 404, "SESSION_NOT_FOUND")
        raise AppException(404, "SESSION_NOT_FOUND", "Không tìm thấy phiên debugging được yêu cầu.") from None

    db.log_audit(request_id, "debug_analyze", 200, None)
    return DebugAnalyzeResponse(
        request_id=request_id,
        session_id=session_id,
        status="success",
        level=req.selected_level,
        hint_level=hint_level,
        answer=ai_response.answer,
        suggested_code=ai_response.suggested_code,
        references=ai_response.references,
        confidence=ai_response.confidence,
        validation=ai_response.validation,
        error=None,
    )
