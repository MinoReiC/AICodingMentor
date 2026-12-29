import re

FENCED_BLOCK = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,})[^\r\n]*\r?\n(.*?)\r?\n[ \t]*\1[ \t]*$")
INLINE_CODE = re.compile(r"`([^`\r\n]+)`")
CODE_LIKE = re.compile(r"(?:[=+\-*/<>!&|()\[\]{};:]|^\s*(?:return|if|for|while|def|class|const|let|var|import|from)\b)")
IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def _normalize_code(value: str) -> str:
    return " ".join(value.split())


def find_pedagogy_violations(
    *,
    hint_level: str,
    answer: str,
    suggested_code: str | None,
    original_code: str,
) -> list[str]:
    if hint_level == "Level 3":
        return []

    violations: list[str] = []
    if suggested_code is not None:
        violations.append("Level 1–2 phải có suggested_code = null.")

    if FENCED_BLOCK.search(answer) or "~~~" in answer:
        violations.append("Level 1–2 không được chứa code block.")

    source_lines = [_normalize_code(line) for line in original_code.splitlines() if line.strip()]
    cited_source_lines: set[str] = set()
    for match in INLINE_CODE.finditer(answer):
        snippet = match.group(1).strip()
        if not snippet or IDENTIFIER.fullmatch(snippet) or not CODE_LIKE.search(snippet):
            continue
        if hint_level == "Level 1":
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
