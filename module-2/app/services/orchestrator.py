import asyncio
import logging
import time
import uuid
import httpx
from pydantic import ValidationError

from app.config import settings
from app.database import db
from app.exceptions import AppException
from app.schemas import (
    Contract2DiagnoseRequest,
    AnalysisFinding,
    AIResponseValidation,
    DebugAnalyzeRequest,
    DebugAnalyzeResponse,
    HintLevel,
    HistoryMessage,
    ReferenceItem,
    SelectedLevel,
    SuggestedCodeTargetRange,
    is_safe_diagnostic_command,
)
from app.services.parser import extract_code_window, parse_error_context

LEVEL_TO_HINT: dict[SelectedLevel, HintLevel] = {
    "BASIC_HINT": "Level 1",
    "DETAILED_EXPLANATION": "Level 2",
    "SOLUTION": "Level 3",
}
logger = logging.getLogger(__name__)
_active_orchestrations: dict[str, asyncio.Task] = {}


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
        "target_range": (
            {
                "relative_path": payload.relative_path,
                "start_line": payload.line_offset,
                "end_line": payload.line_offset
                + max(1, len(payload.code_snippet.splitlines()))
                - 1,
            }
            if payload.relative_path
            else None
        ),
        "references": [
            {
                "title": f"{lang.capitalize()} Standard Library — Safe Iteration Patterns",
                "source": "docs.python.org/3/tutorial/controlflow.html",
                "programming_language": lang,
                "snippet": "Iterate directly over sequence bounds without exceeding length - 1.",
            }
        ],
    }


async def _run_debug_orchestration(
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
        terminal_round=req.terminal_round,
        project_files=req.project_files,
        context_mode=req.context_mode,
        workspace_files=req.workspace_files,
        conversation_history=history_items,
        execution_trace=None,
    )

    if settings.mock_ai_mode:
        ai_data = _build_mock_ai_response(contract2_payload)
    else:
        url = f"{settings.ai_engine_url.rstrip('/')}/internal/v1/ai/diagnose"
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                resp = await client.post(url, json=contract2_payload.model_dump())
        except httpx.TimeoutException:
            db.log_audit(request_id, "ai_orchestration", 504, "AI_TIMEOUT")
            raise AppException(
                504,
                "AI_TIMEOUT",
                "Kết nối tới AI & RAG Engine bị timeout.",
            )
        except httpx.HTTPError:
            db.log_audit(request_id, "ai_orchestration", 502, "AI_ENGINE_UNAVAILABLE")
            raise AppException(502, "AI_ENGINE_UNAVAILABLE", "Không thể kết nối tới AI & RAG Engine (Module 3).")

        if resp.status_code >= 400:
            if resp.status_code == 499:
                db.log_audit(
                    request_id,
                    "ai_orchestration",
                    499,
                    "ANALYSIS_CANCELLED",
                )
                raise AppException(
                    499,
                    "ANALYSIS_CANCELLED",
                    "AI Engine dừng phân tích theo yêu cầu người dùng.",
                )
            if resp.status_code == 504:
                db.log_audit(request_id, "ai_orchestration", 504, "AI_TIMEOUT")
                raise AppException(
                    504,
                    "AI_TIMEOUT",
                    "AI & RAG Engine đã kết thúc request bằng HTTP 504.",
                )
            try:
                engine_error = resp.json()
            except ValueError:
                engine_error = {}

            detail = (
                engine_error.get("detail")
                if isinstance(engine_error, dict)
                else None
            )
            engine_code = (
                detail.get("code")
                if isinstance(detail, dict)
                and isinstance(detail.get("code"), str)
                else None
            )
            engine_message = (
                detail.get("message")
                if isinstance(detail, dict)
                and isinstance(detail.get("message"), str)
                else detail
                if isinstance(detail, str)
                else None
            )
            diagnostic = (
                f"{engine_code}: " if engine_code else ""
            ) + (
                engine_message[:400]
                if engine_message
                else f"AI Engine trả về HTTP {resp.status_code}."
            )
            db.log_audit(
                request_id,
                "ai_orchestration",
                502,
                engine_code or "AI_ENGINE_ERROR",
            )
            raise AppException(
                502,
                "AI_ENGINE_ERROR",
                f"AI Engine trả về lỗi HTTP {resp.status_code}: {diagnostic}",
            )

        try:
            ai_data = resp.json()
        except Exception:
            db.log_audit(request_id, "ai_orchestration", 502, "AI_INVALID_RESPONSE")
            raise AppException(502, "AI_INVALID_RESPONSE", "Phản hồi từ AI Engine không đúng định dạng JSON.")

    response_status = ai_data.get("status", "success")
    if not isinstance(response_status, str) or response_status not in {
        "success",
        "need_more_context",
        "need_terminal",
    }:
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về trạng thái phân tích không hợp lệ.",
        )

    raw_required_context = ai_data.get("required_context") or []
    if not isinstance(raw_required_context, list) or not all(
        isinstance(path, str) for path in raw_required_context
    ):
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về danh sách file cần đọc không hợp lệ.",
        )

    requested_context = list(dict.fromkeys(raw_required_context))
    terminal_command = ai_data.get("terminal_command")
    if terminal_command is not None and (
        not isinstance(terminal_command, str)
        or not is_safe_diagnostic_command(terminal_command)
    ):
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về lệnh terminal không an toàn hoặc không hợp lệ.",
        )
    if (
        (response_status == "need_terminal" and terminal_command is None)
        or (response_status != "need_terminal" and terminal_command is not None)
    ):
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về lệnh terminal không tương thích với trạng thái.",
        )
    allowed_paths = set(req.workspace_files)
    included_paths = {project_file.relative_path for project_file in req.project_files}
    if (
        len(requested_context) > 3
        or any(
            path not in allowed_paths or path in included_paths
            for path in requested_context
        )
        or (response_status != "need_more_context" and requested_context)
    ):
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine đã yêu cầu file không có trong sơ đồ project hoặc yêu cầu không hợp lệ.",
        )

    answer = str(ai_data.get("answer") or "").strip()
    if not answer:
        db.log_audit(request_id, "output_validation", 502, "AI_INVALID_RESPONSE")
        raise AppException(502, "AI_INVALID_RESPONSE", "Phản hồi từ AI Engine thiếu nội dung giải thích.")

    raw_confidence = ai_data.get("confidence")
    if raw_confidence is not None and (
        isinstance(raw_confidence, bool)
        or not isinstance(raw_confidence, (int, float))
        or not 0 <= raw_confidence <= 1
    ):
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về độ tin cậy không hợp lệ.",
        )
    confidence = float(raw_confidence) if raw_confidence is not None else None

    raw_limitations = ai_data.get("analysis_limitations", [])
    if raw_limitations is None:
        raw_limitations = []
    if not isinstance(raw_limitations, list) or not all(
        isinstance(item, str) for item in raw_limitations
    ):
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về danh sách giới hạn phân tích không hợp lệ.",
        )

    validation = None
    raw_validation = ai_data.get("validation")
    if raw_validation is not None:
        try:
            validation = AIResponseValidation.model_validate(raw_validation)
        except ValidationError as exc:
            raise AppException(
                502,
                "AI_INVALID_RESPONSE",
                "AI Engine trả về trạng thái kiểm tra phản hồi không hợp lệ.",
            ) from exc

    suggested_code = (
        ai_data.get("suggested_code")
        if req.selected_level == "SOLUTION" and response_status == "success"
        else None
    )
    target_range = None
    raw_target_range = ai_data.get("target_range")
    missing_cross_file_target = bool(
        suggested_code is not None
        and req.project_files
        and raw_target_range is None
    )
    if missing_cross_file_target:
        logger.warning(
            "AI Engine omitted target range for suggested code; suppressing "
            "the preview for request %s",
            request_id,
        )
        db.log_audit(
            request_id,
            "output_validation",
            200,
            "SUGGESTED_CODE_TARGET_MISSING",
        )
        suggested_code = None
        answer += (
            "\n\nKhông thể hiển thị Code Preview an toàn vì AI chưa xác định "
            "file và dòng cần sửa. Hãy gửi lại yêu cầu sau khi cập nhật AI Engine."
        )
    if suggested_code is not None and raw_target_range is not None:
        try:
            target_range = SuggestedCodeTargetRange.model_validate(
                raw_target_range
            )
        except ValidationError as exc:
            raise AppException(
                502,
                "AI_INVALID_RESPONSE",
                "AI Engine trả về vị trí code đề xuất không hợp lệ.",
            ) from exc

        available_ranges: dict[str, tuple[int, int]] = {}
        if req.file_context and req.file_context.relative_path:
            source_lines = max(1, len(code_snippet.splitlines()))
            available_ranges[req.file_context.relative_path] = (
                line_offset,
                line_offset + source_lines - 1,
            )
        for project_file in req.project_files:
            available_ranges[project_file.relative_path] = (
                1,
                len(project_file.content.splitlines()),
            )
        allowed_range = available_ranges.get(target_range.relative_path)
        if (
            allowed_range is None
            or target_range.start_line < allowed_range[0]
            or target_range.end_line > allowed_range[1]
        ):
            raise AppException(
                502,
                "AI_INVALID_RESPONSE",
                "AI Engine chọn file hoặc dòng đích không có trong ngữ cảnh đã gửi.",
            )
    raw_findings = ai_data.get("findings", [])
    if not isinstance(raw_findings, list):
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về danh sách phân loại lỗi không hợp lệ.",
        )
    try:
        findings = [AnalysisFinding.model_validate(item) for item in raw_findings]
    except ValidationError as exc:
        raise AppException(
            502,
            "AI_INVALID_RESPONSE",
            "AI Engine trả về cấu trúc phân loại lỗi không hợp lệ.",
        ) from exc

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

    if response_status == "need_more_context":
        db.log_audit(request_id, "debug_analyze_context_request", 200, None)
        return DebugAnalyzeResponse(
            request_id=request_id,
            session_id=session_id,
            status="need_more_context",
            level=req.selected_level,
            answer=answer,
            confidence=confidence,
            analysis_limitations=raw_limitations,
            validation=validation,
            findings=findings,
            references=references,
            required_context=requested_context,
        )

    if response_status == "need_terminal":
        if req.terminal_round >= 2:
            raise AppException(
                502,
                "AI_INVALID_RESPONSE",
                "AI Engine yêu cầu lệnh terminal khi không còn lượt hợp lệ.",
            )
        db.log_audit(request_id, "debug_analyze_terminal_request", 200, None)
        return DebugAnalyzeResponse(
            request_id=request_id,
            session_id=session_id,
            status="need_terminal",
            level=req.selected_level,
            answer=answer,
            confidence=confidence,
            analysis_limitations=raw_limitations,
            validation=validation,
            findings=findings,
            references=references,
            terminal_command=terminal_command,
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
        target_range=target_range,
        confidence=confidence,
        analysis_limitations=raw_limitations,
        validation=validation,
        findings=findings,
        references=references,
        error=None,
    )


async def run_debug_orchestration(
    req: DebugAnalyzeRequest,
    *,
    request_id: str,
    user_id: str,
) -> DebugAnalyzeResponse:
    current_task = asyncio.current_task()
    if current_task is None:
        raise AppException(500, "ANALYSIS_TASK_ERROR", "Không thể theo dõi request phân tích.")
    if request_id in _active_orchestrations:
        raise AppException(409, "ANALYSIS_ALREADY_RUNNING", "Request phân tích này đang chạy.")

    _active_orchestrations[request_id] = current_task
    try:
        return await _run_debug_orchestration(
            req,
            request_id=request_id,
            user_id=user_id,
        )
    finally:
        if _active_orchestrations.get(request_id) is current_task:
            _active_orchestrations.pop(request_id, None)


async def cancel_debug_orchestration(request_id: str) -> bool:
    downstream_cancelled = False
    if not settings.mock_ai_mode:
        url = (
            f"{settings.ai_engine_url.rstrip('/')}/internal/v1/ai/"
            f"cancel/{request_id}"
        )
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(url)
            if response.is_success:
                payload = response.json()
                if isinstance(payload, dict):
                    downstream_cancelled = payload.get("cancelled") is True
                else:
                    logger.warning(
                        "AI Engine returned an invalid cancellation response for %s",
                        request_id,
                    )
            elif response.status_code != 404:
                logger.warning(
                    "AI Engine cancellation request %s returned HTTP %s",
                    request_id,
                    response.status_code,
                )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning(
                "Could not forward cancellation for request %s: %s",
                request_id,
                exc,
            )

    task = _active_orchestrations.get(request_id)
    if task is not None and not task.done():
        task.cancel()
        return True
    return downstream_cancelled
