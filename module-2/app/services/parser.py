import re
from app.schemas import DiagnosticItem, FileContext, ParsedError

PYTHON_TRACEBACK_RE = re.compile(r'File\s+"[^"]+",\s+line\s+(\d+)')
PYTHON_EXC_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning)):\s*(.+)$", re.MULTILINE)
JS_ERROR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*Error):\s*(.+)$", re.MULTILINE)
JS_LINE_RE = re.compile(r":(\d+):\d+")
JAVA_EXC_RE = re.compile(r"([a-zA-Z0-9_.$]+Exception|[a-zA-Z0-9_.$]+Error):\s*(.+)")
JAVA_LINE_RE = re.compile(r"\([A-Za-z0-9_]+\.java:(\d+)\)")
CPP_ERROR_RE = re.compile(r":(\d+):\d+:\s*(?:fatal\s+)?error:\s*(.+)")
ERROR_TYPE_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception))\b")


def _parse_terminal_error(terminal_log: str | None) -> ParsedError | None:
    if not terminal_log or not terminal_log.strip():
        return None

    log_text = terminal_log.strip()
    py_exc = PYTHON_EXC_RE.findall(log_text)
    py_lines = PYTHON_TRACEBACK_RE.findall(log_text)
    if py_exc:
        err_type, err_msg = py_exc[-1]
        category = "SYNTAX" if "Syntax" in err_type or "Indentation" in err_type else "RUNTIME"
        return ParsedError(
            error_category=category,
            error_type=err_type,
            error_message=err_msg.strip(),
            error_line=int(py_lines[-1]) if py_lines else None,
        )

    java_exc = JAVA_EXC_RE.search(log_text)
    if java_exc:
        java_line = JAVA_LINE_RE.search(log_text)
        return ParsedError(
            error_category="RUNTIME",
            error_type=java_exc.group(1).split(".")[-1],
            error_message=java_exc.group(2).strip(),
            error_line=int(java_line.group(1)) if java_line else None,
        )

    cpp_err = CPP_ERROR_RE.search(log_text)
    if cpp_err:
        return ParsedError(
            error_category="COMPILATION",
            error_type="CompilerError",
            error_message=cpp_err.group(2).strip(),
            error_line=int(cpp_err.group(1)),
        )

    js_err = JS_ERROR_RE.search(log_text)
    if js_err:
        return ParsedError(
            error_category="SYNTAX" if "Syntax" in js_err.group(1) else "RUNTIME",
            error_type=js_err.group(1),
            error_message=js_err.group(2).strip(),
            error_line=int(JS_LINE_RE.search(log_text).group(1)) if JS_LINE_RE.search(log_text) else None,
        )

    return ParsedError(
        error_category="RUNTIME",
        error_type="TerminalError",
        error_message=log_text.splitlines()[-1][:300],
    )


IGNORED_DIAGNOSTIC_SOURCES = {"cspell", "spellright", "typos", "streetsidesoftware"}


def filter_diagnostics_for_scope(
    diagnostics: list[DiagnosticItem],
    file_context: FileContext | None = None,
) -> list[DiagnosticItem]:
    """Filter IDE diagnostics to relevant code severities and active SELECTION bounds."""
    relevant = [
        d
        for d in diagnostics
        if (d.source or "").strip().lower() not in IGNORED_DIAGNOSTIC_SOURCES
        and d.severity.lower() in {"error", "warning"}
    ]
    if not file_context or file_context.scope_mode != "SELECTION":
        return relevant

    scope_start = file_context.start_line or 1
    scope_end = file_context.end_line or scope_start
    scoped: list[DiagnosticItem] = []
    for diag in relevant:
        diag_start = diag.start_line or diag.line
        if diag_start is None:
            scoped.append(diag)
            continue
        diag_end = max(diag_start, diag.end_line or diag_start)
        if diag_end >= scope_start and diag_start <= scope_end:
            scoped.append(diag)
    return scoped


def parse_error_context(
    language: str,
    diagnostics: list[DiagnosticItem],
    terminal_log: str | None,
    file_context: FileContext | None = None,
) -> ParsedError:
    terminal_error = _parse_terminal_error(terminal_log)
    code_diags = filter_diagnostics_for_scope(diagnostics, file_context)
    error_diags = [d for d in code_diags if d.severity.lower() == "error"]
    target_diag = error_diags[0] if error_diags else (code_diags[0] if code_diags else None)

    if target_diag:
        message = target_diag.message.strip()
        is_syntax = any(
            keyword in message.lower()
            for keyword in ("syntax", "expected", "unexpected", "indent", "parse")
        )
        matched_type = ERROR_TYPE_RE.search(" ".join((message, target_diag.source or "")))
        error_type = (
            matched_type.group(1).split(".")[-1]
            if matched_type
            else terminal_error.error_type
            if terminal_error and terminal_error.error_type != "TerminalError"
            else "SyntaxError"
            if is_syntax
            else "DiagnosticError"
        )
        return ParsedError(
            error_category=(
                "SYNTAX"
                if is_syntax
                else terminal_error.error_category
                if terminal_error and terminal_error.error_type != "TerminalError"
                else "RUNTIME"
            ),
            error_type=error_type,
            error_message=message or (terminal_error.error_message if terminal_error else ""),
            error_line=target_diag.start_line or target_diag.line,
        )

    if terminal_error:
        return terminal_error

    return ParsedError(
        error_category="LOGIC_OR_MANUAL",
        error_type="LOGIC_OR_MANUAL",
        error_message="Không có log lỗi biên dịch/runtime; phân tích dựa trên mô tả người dùng.",
        error_line=None,
    )


def extract_code_window(
    code: str,
    file_context: FileContext | None,
    error_line: int | None,
    context_radius: int = 20,
) -> tuple[str, int]:
    if not code:
        return "", 1

    base_offset = file_context.start_line if (file_context and file_context.start_line) else 1
    lines = code.splitlines()
    total = len(lines)

    if (
        file_context
        and file_context.scope_mode == "ACTIVE_FILE"
        and total <= 300
    ):
        return code, base_offset

    if error_line is not None and base_offset <= error_line < base_offset + total:
        rel_idx = error_line - base_offset
        start_idx = max(0, rel_idx - context_radius)
        end_idx = min(total, rel_idx + context_radius + 1)
        return "\n".join(lines[start_idx:end_idx]), base_offset + start_idx

    return code, base_offset
