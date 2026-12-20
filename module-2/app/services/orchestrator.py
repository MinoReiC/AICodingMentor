import time
import uuid
import httpx

from app.config import settings
from app.database import db
from app.exceptions import AppException
from app.schemas import (
    Contract2DiagnoseRequest,
    DebugAnalyzeRequest,
    DebugAnalyzeResponse,
    HintLevel,
    HistoryMessage,
    ReferenceItem,
    SelectedLevel,
)
from app.services.parser import extract_code_window, parse_error_context

LEVEL_TO_HINT: dict[SelectedLevel, HintLevel] = {
    "BASIC_HINT": "Level 1",
    "DETAILED_EXPLANATION": "Level 2",
    "SOLUTION": "Level 3",
}


def _build_mock_ai_response(payload: Contract2DiagnoseRequest) -> dict:
    err_type = payload.parsed_error.error_type if payload.parsed_error else "Error"
    err_line = payload.parsed_error.error_line if payload.parsed_error else payload.line_offset
    lang = payload.language

    if payload.hint_level == "Level 1":
        return {
            "level": "Level 1",
            "answer": (
                f"1. Định vị vùng nghi ngờ\n"
                f"Hãy kiểm tra lại logic xử lý xung quanh **dòng {err_line}** (nhóm lỗi `{err_type}`).\n\n"
                f"2. Câu hỏi gợi mở\n"
                f"Điều kiện dừng hoặc giá trị biên của biến tại vị trí này có vượt quá phạm vi hợp lệ khi chạy thực tế không?"
            ),
            "suggested_code": None,
            "references": [
                {
                    "title": f"{lang.capitalize()} Official Documentation — Error & Exception Handling",
                    "source": "docs.python.org/3/tutorial/errors.html",
                    "programming_language": lang,
                    "snippet": "Verify boundary conditions and index ranges before accessing sequence elements.",
                }
            ],
        }

    if payload.hint_level == "Level 2":
        return {
            "level": "Level 2",
            "answer": (
                f"1. Phân tích nguyên nhân kỹ thuật\n"
                f"Lỗi `{err_type}` tại **dòng {err_line}** xảy ra do biểu thức truy cập hoặc điều kiện lặp chạm tới phần tử nằm ngoài giới hạn hợp lệ của dữ liệu đầu vào.\n\n"
                f"2. Hướng kiểm tra trên Debugger\n"
                f"Đặt breakpoint ngay trước dòng {err_line}, theo dõi giá trị biến đếm và kích thước thực tế của tập dữ liệu ở vòng lặp cuối cùng."
            ),
            "suggested_code": None,
            "references": [
                {
                    "title": f"{lang.capitalize()} Language Reference — Sequence & Boundary Rules",
                    "source": "docs.python.org/3/library/stdtypes.html",
                    "programming_language": lang,
                    "snippet": "Valid indices for a sequence of length n are 0 through n - 1.",
                }
            ],
        }

    fixed_code = payload.code_snippet.replace("len(arr) + 1", "len(arr)") if "len(arr) + 1" in payload.code_snippet else payload.code_snippet
    return {
        "level": "Level 3",
        "answer": (
            f"1. Nguyên nhân gốc rễ\n"
            f"Tại **dòng {err_line}**, chương trình gặp lỗi `{err_type}` do điều kiện biên vượt quá giới hạn cho phép.\n\n"
            f"2. Phương án khắc phục\n"
            f"Điều chỉnh lại cận trên của điều kiện lặp/truy cập dữ liệu như đoạn mã đề xuất bên dưới."
        ),
        "suggested_code": fixed_code,
        "references": [
            {
                "title": f"{lang.capitalize()} Standard Library — Safe Iteration Patterns",
                "source": "docs.python.org/3/tutorial/controlflow.html",
                "programming_language": lang,
                "snippet": "Iterate directly over sequence bounds without exceeding length - 1.",
            }
        ],
    }


async def run_debug_orchestration(
    req: DebugAnalyzeRequest,
    *,
    request_id: str,
    user_id: str,
) -> DebugAnalyzeResponse:
    started = time.perf_counter()

    session_id = str(req.session_id) if req.session_id else str(uuid.uuid4())
    hint_level = LEVEL_TO_HINT[req.selected_level]

    parsed_error = parse_error_context(req.language or "plaintext", req.diagnostics, req.terminal_log)
    code_snippet, line_offset = extract_code_window(req.code, req.file_context, parsed_error.error_line)

    raw_history = db.get_recent_messages(session_id, limit=5)
    history_items = [
        HistoryMessage(
            role="assistant" if m["role"] in ("assistant", "mentor") else "user",
            content=m["content"],
            hint_level=m.get("level") if m.get("level") in ("Level 1", "Level 2", "Level 3") else None,
        )
        for m in raw_history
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
        raw_diagnostics=[d.model_dump(exclude_none=True) for d in req.diagnostics],
        terminal_log=req.terminal_log,
        conversation_history=history_items,
        execution_trace=None,
    )

    if settings.mock_ai_mode:
        ai_data = _build_mock_ai_response(contract2_payload)
    else:
        url = f"{settings.ai_engine_url.rstrip('/')}/internal/v1/ai/diagnose"
        try:
            async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
                resp = await client.post(url, json=contract2_payload.model_dump())
        except httpx.TimeoutException:
            db.log_audit(request_id, "ai_orchestration", 504, "AI_TIMEOUT")
            raise AppException(
                504,
                "AI_TIMEOUT",
                "AI & RAG Engine xử lý quá thời gian quy định "
                f"({settings.ai_timeout_seconds:g} giây).",
            )
        except httpx.HTTPError:
            db.log_audit(request_id, "ai_orchestration", 502, "AI_ENGINE_UNAVAILABLE")
            raise AppException(502, "AI_ENGINE_UNAVAILABLE", "Không thể kết nối tới AI & RAG Engine (Module 3).")

        if resp.status_code >= 400:
            if resp.status_code == 504:
                db.log_audit(request_id, "ai_orchestration", 504, "AI_TIMEOUT")
                raise AppException(
                    504,
                    "AI_TIMEOUT",
                    "AI & RAG Engine xử lý quá thời gian quy định.",
                )
            db.log_audit(request_id, "ai_orchestration", 502, "AI_ENGINE_UNAVAILABLE")
            raise AppException(502, "AI_ENGINE_UNAVAILABLE", f"AI & RAG Engine trả về lỗi HTTP {resp.status_code}.")

        try:
            ai_data = resp.json()
        except Exception:
            db.log_audit(request_id, "ai_orchestration", 502, "AI_INVALID_RESPONSE")
            raise AppException(502, "AI_INVALID_RESPONSE", "Phản hồi từ AI Engine không đúng định dạng JSON.")

    answer = str(ai_data.get("answer") or "").strip()
    if not answer:
        db.log_audit(request_id, "output_validation", 502, "AI_INVALID_RESPONSE")
        raise AppException(502, "AI_INVALID_RESPONSE", "Phản hồi từ AI Engine thiếu nội dung giải thích.")

    suggested_code = ai_data.get("suggested_code") if req.selected_level == "SOLUTION" else None

    raw_refs = ai_data.get("references") or []
    references: list[ReferenceItem] = []
    for r in raw_refs:
        if isinstance(r, dict) and r.get("title"):
            references.append(
                ReferenceItem(
                    title=str(r.get("title", "")),
                    source=str(r.get("source", "")),
                    programming_language=str(r.get("programming_language", req.language or "plaintext")),
                    snippet=str(r.get("snippet", "")),
                )
            )

    latency_ms = int((time.perf_counter() - started) * 1000)
    title = (req.file_context.relative_path if req.file_context and req.file_context.relative_path else None) or (
        req.message.strip()[:80] if req.message.strip() else f"Debug ({req.language})"
    )

    db.save_debug_turn(
        session_id=session_id,
        title=title,
        language=req.language or "plaintext",
        request_id=request_id,
        user_message=req.message,
        code_snippet=code_snippet,
        selected_level=req.selected_level,
        diagnostics=[d.model_dump(exclude_none=True) for d in req.diagnostics],
        terminal_log=req.terminal_log,
        response_id=str(uuid.uuid4()),
        answer=answer,
        suggested_code=suggested_code,
        references=[ref.model_dump() for ref in references],
        latency_ms=latency_ms,
        user_msg_id=str(uuid.uuid4()),
        assistant_msg_id=str(uuid.uuid4()),
        hint_level=hint_level,
    )
    db.log_audit(request_id, "debug_analyze", 200, None)

    return DebugAnalyzeResponse(
        request_id=request_id,
        session_id=session_id,
        status="success",
        level=req.selected_level,
        answer=answer,
        suggested_code=suggested_code,
        references=references,
        error=None,
    )
