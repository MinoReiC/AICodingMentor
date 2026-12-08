import re
from app.schemas import DiagnosticItem, FileContext, ParsedError

PYTHON_TRACEBACK_RE = re.compile(r'File\s+"[^"]+",\s+line\s+(\d+)')
PYTHON_EXC_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning)):\s*(.+)$", re.MULTILINE)
JS_ERROR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*Error):\s*(.+)$", re.MULTILINE)
JS_LINE_RE = re.compile(r":(\d+):\d+")
JAVA_EXC_RE = re.compile(r"([a-zA-Z0-9_.$]+Exception|[a-zA-Z0-9_.$]+Error):\s*(.+)")
JAVA_LINE_RE = re.compile(r"\([A-Za-z0-9_]+\.java:(\d+)\)")
CPP_ERROR_RE = re.compile(r":(\d+):\d+:\s*(?:fatal\s+)?error:\s*(.+)")


def parse_error_context(
    language: str,
    diagnostics: list[DiagnosticItem],
    terminal_log: str | None,
) -> ParsedError:
    error_diags = [d for d in diagnostics if d.severity.lower() == "error"]
    target_diag = error_diags[0] if error_diags else (diagnostics[0] if diagnostics else None)

    if target_diag:
        line_num = target_diag.start_line or target_diag.line
        msg = target_diag.message.strip()
        is_syntax = any(k in msg.lower() for k in ("syntax", "expected", "unexpected", "indent", "parse"))
        return ParsedError(
            error_category="SYNTAX" if is_syntax else "RUNTIME",
            error_type=target_diag.source or ("SyntaxError" if is_syntax else "DiagnosticError"),
            error_message=msg,
            error_line=line_num,
        )

    if terminal_log and terminal_log.strip():
        log_text = terminal_log.strip()

        py_exc = PYTHON_EXC_RE.findall(log_text)
        py_lines = PYTHON_TRACEBACK_RE.findall(log_text)
        if py_exc:
            err_type, err_msg = py_exc[-1]
            err_line = int(py_lines[-1]) if py_lines else None
            cat = "SYNTAX" if "Syntax" in err_type or "Indentation" in err_type else "RUNTIME"
            return ParsedError(
                error_category=cat,
                error_type=err_type,
                error_message=err_msg.strip(),
                error_line=err_line,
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
                error_category="SYNTAX",
                error_type="CompilerError",
                error_message=cpp_err.group(2).strip(),
                error_line=int(cpp_err.group(1)),
            )

        js_err = JS_ERROR_RE.search(log_text)
        if js_err:
            js_line = JS_LINE_RE.search(log_text)
            return ParsedError(
                error_category="SYNTAX" if "Syntax" in js_err.group(1) else "RUNTIME",
                error_type=js_err.group(1),
                error_message=js_err.group(2).strip(),
                error_line=int(js_line.group(1)) if js_line else None,
            )

        first_line = log_text.splitlines()[-1][:300]
        return ParsedError(
            error_category="RUNTIME",
            error_type="TerminalError",
            error_message=first_line,
            error_line=None,
        )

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
    max_lines: int = 150,
    context_radius: int = 20,
) -> tuple[str, int]:
    if not code:
        return "", 1

    base_offset = file_context.start_line if (file_context and file_context.start_line) else 1
    lines = code.splitlines()
    total = len(lines)

    if total <= max_lines:
        return code, base_offset

    if error_line is not None:
        rel_idx = max(0, min(total - 1, error_line - base_offset))
        start_idx = max(0, rel_idx - context_radius)
        end_idx = min(total, rel_idx + context_radius + 1)
        return "\n".join(lines[start_idx:end_idx]), base_offset + start_idx

    return "\n".join(lines[:max_lines]), base_offset
