import logging
import re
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
    ResolvedAnalysisMode,
    SelectedLevel,
    ValidationCheck,
    ValidationReport,
)
from app.services.output_guard import find_pedagogy_violations
from app.services.parser import extract_code_window, filter_diagnostics_for_scope, parse_error_context

LEVEL_TO_HINT: dict[SelectedLevel, HintLevel] = {
    "BASIC_HINT": "Level 1",
    "DETAILED_EXPLANATION": "Level 2",
    "SOLUTION": "Level 3",
}
_BUSINESS_DOC_KEYWORDS = (
    "tài liệu cá nhân",
    "tài liệu đã tải",
    "tài liệu đã upload",
    "tài liệu business",
    "theo tài liệu",
    "theo spec",
    "theo srs",
    "quy định nghiệp vụ",
    "quy tắc nghiệp vụ",
    "lỗi nghiệp vụ",
    "lỗi business",
    "business rule",
    "business logic",
    "nghiệp vụ",
)
logger = logging.getLogger(__name__)


def _message_mentions_business_docs(message: str) -> bool:
    normalized = " ".join((message or "").casefold().split())
    return any(keyword in normalized for keyword in _BUSINESS_DOC_KEYWORDS)


def _resolve_business_doc_context(
    req: DebugAnalyzeRequest,
    *,
    client_id: str,
    request_id: str,
) -> tuple[ResolvedAnalysisMode, bool, list[str], list[str]]:
    """Pre-check user RAG documents and intent at Backend before invoking AI Engine."""
    requested_ids = [str(doc_id) for doc_id in req.selected_document_ids]

    if req.analysis_mode == "STANDARD" or not req.use_user_docs:
        if requested_ids and req.analysis_mode == "STANDARD":
            db.log_audit(request_id, "business_doc_precheck", 400, "INVALID_PAYLOAD")
            raise AppException(
                400,
                "INVALID_PAYLOAD",
                "Không thể đính kèm tài liệu cá nhân khi đang ép chế độ STANDARD.",
            )
        return "STANDARD", False, [], []

    intent_requires_docs = (
        req.analysis_mode == "BUSINESS_DOCS"
        or bool(requested_ids)
        or (req.analysis_mode == "AUTO" and _message_mentions_business_docs(req.message))
    )
    if not intent_requires_docs:
        return "STANDARD", False, [], []

    user_docs = db.list_rag_documents(scope="USER", user_id=client_id)
    docs_by_id = {doc["document_id"]: doc for doc in user_docs}
    ready_docs = [
        doc
        for doc in user_docs
        if doc.get("status") == "SUCCESS" and int(doc.get("chunk_count") or 0) > 0
    ]
    processing_docs = [doc for doc in user_docs if doc.get("status") == "PROCESSING"]

    if requested_ids:
        selected_docs: list[dict] = []
        for doc_id in requested_ids:
            doc = docs_by_id.get(doc_id)
            if doc is None:
                db.log_audit(request_id, "business_doc_precheck", 400, "USER_DOC_INVALID")
                raise AppException(
                    400,
                    "USER_DOC_INVALID",
                    "Tài liệu cá nhân được chọn không tồn tại hoặc không thuộc quyền sở hữu của bạn.",
                )
            if doc.get("status") == "PROCESSING":
                db.log_audit(request_id, "business_doc_precheck", 400, "USER_DOCS_NOT_READY")
                raise AppException(
                    400,
                    "USER_DOCS_NOT_READY",
                    "Tài liệu cá nhân được chọn đang được lập chỉ mục RAG. Vui lòng đợi hoàn tất rồi thử lại.",
                )
            if doc.get("status") != "SUCCESS" or int(doc.get("chunk_count") or 0) <= 0:
                db.log_audit(request_id, "business_doc_precheck", 400, "USER_DOC_INVALID")
                raise AppException(
                    400,
                    "USER_DOC_INVALID",
                    "Tài liệu cá nhân được chọn đã xử lý thất bại hoặc chưa có nội dung RAG hợp lệ.",
                )
            selected_docs.append(doc)
        return (
            "BUSINESS_DOCS",
            True,
            [doc["document_id"] for doc in selected_docs],
            [doc["file_name"] for doc in selected_docs],
        )

    if ready_docs:
        return (
            "BUSINESS_DOCS",
            True,
            [doc["document_id"] for doc in ready_docs],
            [doc["file_name"] for doc in ready_docs],
        )

    if processing_docs:
        db.log_audit(request_id, "business_doc_precheck", 400, "USER_DOCS_NOT_READY")
        raise AppException(
            400,
            "USER_DOCS_NOT_READY",
            "Tài liệu cá nhân của bạn đang được lập chỉ mục RAG. Vui lòng đợi hoàn tất rồi thử lại.",
        )

    db.log_audit(request_id, "business_doc_precheck", 400, "USER_DOCS_REQUIRED")
    raise AppException(
        400,
        "USER_DOCS_REQUIRED",
        "Chưa có tài liệu cá nhân RAG hợp lệ nào để kiểm tra theo nghiệp vụ. Hãy tải lên (.pdf, .docx, .md, .txt) trong mục Tài liệu trước khi gửi — Backend đã chặn sớm để không tốn token AI.",
    )


_SECRET_PATTERNS = (
    re.compile(r"\b(gsk_[A-Za-z0-9_]{10,}|sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,})\b"),
    re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"(?i)((?:password|passwd|pwd|secret|api_key|apikey|token|access_token)\s*[:=]\s*)(['\"]?)[^\s,'\"};]+(['\"]?)"),
)


def _redact_secret_text(value: str) -> str:
    cleaned = value
    cleaned = _SECRET_PATTERNS[0].sub("[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[2].sub(r"\1\2[REDACTED]\3", cleaned)
    return cleaned


def _sanitize_runtime_state(value):
    if isinstance(value, str):
        return _redact_secret_text(value[:400])
    if isinstance(value, list):
        return [_sanitize_runtime_state(item) for item in value[:25]]
    if isinstance(value, dict):
        return {str(k)[:80]: _sanitize_runtime_state(v) for k, v in list(value.items())[:25]}
    return value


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

    mock_refs = [
        {
            "title": name,
            "source": f"{name}#page=1",
            "programming_language": "plaintext",
            "snippet": f"Quy tắc nghiệp vụ mô phỏng trích từ {name}.",
            "document_id": doc_id,
            "page": 1,
            "relevance": 0.92,
        }
        for doc_id, name in zip(payload.selected_document_ids, payload.user_doc_names)
    ]

    hint_feedback = None
    if payload.user_hypothesis and payload.user_hypothesis.strip():
        hint_feedback = (
            "Giả thuyết của bạn đi đúng hướng khi tập trung vào điều kiện dừng và dữ liệu đầu vào; "
            "hãy đối chiếu thêm phần tử cuối cùng để kiểm chứng đầy đủ."
        )

    return {
        "request_id": payload.request_id,
        "session_id": payload.session_id,
        "hint_level": payload.hint_level,
        "status": "success",
        "level": payload.hint_level,
        "answer": answer,
        "suggested_code": suggested_code,
        "references": mock_refs,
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
        "error_category": (
            "BUSINESS_RULE"
            if payload.analysis_mode == "BUSINESS_DOCS"
            else (
                payload.parsed_error.error_category
                if payload.parsed_error and payload.parsed_error.error_category != "LOGIC_OR_MANUAL"
                else "LOGIC"
            )
        ),
        "hypothesis_feedback": hint_feedback,
        "agent_trace": {
            "analyzer_mode": "mock",
            "nodes_executed": ["analyzer", "mentor", "validator"],
            "retry_count": 0,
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

    resolved_analysis_mode, effective_use_user_docs, resolved_doc_ids, used_user_doc_names = (
        _resolve_business_doc_context(req, client_id=client_id, request_id=request_id)
    )

    scoped_diagnostics = filter_diagnostics_for_scope(req.diagnostics, req.file_context)
    parsed_error = parse_error_context(
        req.language or "plaintext",
        scoped_diagnostics,
        req.terminal_log,
        file_context=req.file_context,
    )
    code_snippet, line_offset = extract_code_window(req.code, req.file_context, parsed_error.error_line)
    prev_snippet = db.get_last_request_snippet(session_id, client_id=client_id) if req.session_id else None
    same_snippet = (
        prev_snippet is None
        or " ".join(prev_snippet.split()) == " ".join(code_snippet.split())
    )
    raw_history = (
        db.get_recent_messages(session_id, client_id=client_id, limit=5)
        if same_snippet
        else []
    )
    history_items = [
        HistoryMessage(
            role="assistant" if message["role"] in ("assistant", "mentor") else "user",
            content=message["content"],
            hint_level=message.get("level") if message.get("level") in ("Level 1", "Level 2", "Level 3") else None,
        )
        for message in raw_history
    ]

    scope_mode = (
        "SELECTION"
        if req.file_context and req.file_context.scope_mode == "SELECTION"
        else "ACTIVE_FILE"
    )
    sanitized_runtime_state = (
        _sanitize_runtime_state(req.debug_runtime_state)
        if req.debug_runtime_state is not None
        else None
    )
    sanitized_hypothesis = (
        _redact_secret_text(req.user_hypothesis.strip())
        if req.user_hypothesis and req.user_hypothesis.strip()
        else None
    )
    top_mistakes = db.get_top_user_mistakes(client_id, limit=5)
    recurring_mistakes = [
        f"{item['error_category']} ({item['count']} lần - {item['language']})"
        for item in top_mistakes
        if item.get("error_category")
    ]
    contract2_payload = Contract2DiagnoseRequest(
        request_id=request_id,
        session_id=session_id,
        user_id=user_id,
        use_user_docs=effective_use_user_docs,
        analysis_mode=resolved_analysis_mode,
        selected_document_ids=resolved_doc_ids,
        user_doc_names=used_user_doc_names,
        message=req.message,
        code_snippet=code_snippet,
        relative_path=req.file_context.relative_path if req.file_context else None,
        scope_mode=scope_mode,
        line_offset=line_offset,
        language=req.language or "plaintext",
        hint_level=hint_level,
        parsed_error=parsed_error,
        raw_diagnostics=[item.model_dump(exclude_none=True) for item in scoped_diagnostics],
        terminal_log=req.terminal_log,
        conversation_history=history_items,
        cursor_line=req.file_context.cursor_line if req.file_context else None,
        debug_runtime_state=sanitized_runtime_state,
        user_hypothesis=sanitized_hypothesis,
        recurring_mistakes=recurring_mistakes,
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
                f"AI Engine vượt thời gian chờ {int(settings.ai_timeout_seconds)} giây.",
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
            raise AppException(
                502,
                "AI_INVALID_RESPONSE",
                error_message or "AI Engine từ chối hoặc trả phản hồi không hợp lệ.",
            )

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

    resolved_error_category = ai_response.error_category or (
        "BUSINESS_RULE"
        if resolved_analysis_mode == "BUSINESS_DOCS"
        else (
            "LOGIC"
            if parsed_error.error_category == "LOGIC_OR_MANUAL"
            else parsed_error.error_category
        )
    )
    db.record_user_mistake(
        client_id=client_id,
        language=req.language or "plaintext",
        error_category=resolved_error_category,
        error_type=parsed_error.error_type if parsed_error else None,
    )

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
        analysis_mode=resolved_analysis_mode,
        used_user_docs=used_user_doc_names,
        error_category=resolved_error_category,
        hypothesis_feedback=ai_response.hypothesis_feedback,
        agent_trace=ai_response.agent_trace,
        error=None,
    )
