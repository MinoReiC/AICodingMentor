import re

from app.schemas import HintLevel

FENCED_BLOCK = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,})[^\r\n]*\r?\n(.*?)\r?\n[ \t]*\1[ \t]*$")
INLINE_CODE = re.compile(r"`([^`\r\n]+)`")
CODE_LIKE = re.compile(r"(?:[=+\-*/<>!&|()\[\]{};:]|^\s*(?:return|if|for|while|def|class|const|let|var|import|from)\b)")
IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
SUGGESTED_CODE_HEADER_LEAK = re.compile(r"(?im)^\s*suggested_code\s*:?\s*$")
PYTHON_SEMICOLON_HEADER_RE = re.compile(
    r"(?m)^\s*(?:async\s+def|def|class|if|elif|else|for|while|try|except|finally|with)\b[^\r\n]*;"
)
PYTHON_SEMICOLON_PROSE_RE = re.compile(
    r"(?:dấu\s+chấm\s+phẩy|thêm\s+dấu\s+chấm\s+phẩy|thêm\s+dấu\s*;|\(\s*;\s*\)|;\s*(?:sau|cuối)\s+(?:câu\s+lệnh\s+)?(?:if|def|for|while|elif|else))"
)
HALLUCINATED_COLON_OR_SYNTAX_RE = re.compile(
    r"(?:thiếu\s+dấu\s+hai\s+chấm|không\s+có\s+dấu\s+hai\s+chấm|lỗi\s+cú\s+pháp\s+do\s+thiếu\s+dấu)",
    re.IGNORECASE,
)


def _normalize_code(value: str) -> str:
    return " ".join(value.split())


def validate_guidance(
    *,
    level: HintLevel,
    answer: str,
    suggested_code: str | None,
    source_code: str | None,
    require_solution: bool = False,
    language: str | None = None,
    syntax_valid: bool | None = None,
) -> list[str]:
    violations: list[str] = []
    normalized_language = (language or "").strip().lower()
    if normalized_language in {"python", "py"}:
        if PYTHON_SEMICOLON_HEADER_LEAK_OR_SYNTAX := (
            PYTHON_SEMICOLON_HEADER_RE.search(answer)
            or PYTHON_SEMICOLON_PROSE_RE.search(answer.casefold())
        ):
            _ = PYTHON_SEMICOLON_HEADER_LEAK_OR_SYNTAX
            violations.append(
                "Python dùng dấu hai chấm (:), tuyệt đối không dùng hoặc hướng dẫn thêm dấu chấm phẩy (;) cho def/if/elif/else/for/while."
            )

    if syntax_valid is True and (
        HALLUCINATED_COLON_OR_SYNTAX_RE.search(answer)
        or (normalized_language in {"python", "py"} and "syntaxerror" in answer.casefold())
    ):
        violations.append(
            "AST đã xác nhận đoạn mã hiện tại hợp lệ cú pháp (syntax_valid=true). "
            "Không được nói thiếu dấu hai chấm (:) hay lỗi SyntaxError; hãy phân tích lỗi logic, tham số mặc định hoặc runtime."
        )

    if level != "Level 3" and suggested_code is not None:
        violations.append("suggested_code phải null ở Level 1 và Level 2.")

    if level == "Level 3":
        if require_solution and not (suggested_code and suggested_code.strip()):
            violations.append("Cần trả bản sửa vì lỗi đã được xác định trong source.")
        return list(dict.fromkeys(violations))

    if FENCED_BLOCK.search(answer) or "~~~" in answer:
        violations.append("Level 1–2 không được chứa code block.")

    source_lines = [_normalize_code(line) for line in (source_code or "").splitlines() if line.strip()]
    cited_source_lines: set[str] = set()
    for match in INLINE_CODE.finditer(answer):
        snippet = match.group(1).strip()
        if not snippet or IDENTIFIER.fullmatch(snippet) or not CODE_LIKE.search(snippet):
            continue
        if level == "Level 1":
            violations.append("Level 1 không được tiết lộ biểu thức hoặc đoạn code.")
            continue
        normalized = _normalize_code(snippet)
        source_line = next((line for line in source_lines if normalized in line), None)
        if source_line:
            cited_source_lines.add(source_line)
        else:
            violations.append("Level 2 chỉ được trích biểu thức có nguyên văn trong source.")
    if len(cited_source_lines) > 3:
        violations.append("Level 2 chỉ được trích tối đa ba dòng mã nguồn có sẵn.")

    return list(dict.fromkeys(violations))
