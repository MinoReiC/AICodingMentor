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
LINE_CITATION_RE = re.compile(r"\b(?:dòng|line)\s*(?:thứ|số|#|:)?\s*(\d+)", re.IGNORECASE)
BARE_CODE_L1_RE = re.compile(
    r"\b[A-Za-z_][A-Za-z0-9_]*\s*\[[^\]\r\n]+\]"
    r"|\b[A-Za-z_][A-Za-z0-9_]*\("
    r"|\b[A-Z][A-Za-z]*(?:Error|Exception)\b"
    r"|\b[A-Za-z_][A-Za-z0-9_]*\s*(?:==|!=|\+=|-=|\*=|/=|=(?!=))"
)
META_TOKEN_RE = re.compile(
    r"\b(?:suggested_code|reference_ids|static_analysis|context_pack|"
    r"request_context_untrusted|rag_context_untrusted|user_hypothesis|"
    r"hypothesis_feedback|JSON)\b|(?<![A-Za-z_])steps(?![A-Za-z_])",
    re.IGNORECASE,
)
INSTRUCTION_PARROT_RE = re.compile(
    r"(?:hãy\s+chẩn\s+đoán\s+dựa\s+trực\s+tiếp\s+trên\s+phát\s+hiện|"
    r"nêu\s+đúng\s+tên\s+hàm\s+và\s+số\s+dòng\s+liên\s+quan|"
    r"phát\s+hiện\s+tĩnh\s+chắc\s+chắn|"
    r"mỗi\s+phần\s+tử\s+trong\s+(?:mảng\s+)?steps|"
    r"cấu\s+trúc\s+JSON\s+hợp\s+lệ|"
    r"không\s+phủ\s+nhận\s+hoặc\s+bỏ\s+qua)",
    re.IGNORECASE,
)
VIETNAMESE_DIACRITIC_RE = re.compile(
    r"[ăâđêôơưáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợ"
    r"úùủũụứừửữựýỳỷỹỵ]"
)
STEP_LABEL_PREFIX_RE = re.compile(
    r"^\s*(?:\d+[\.\)]\s*)?(?:Dấu hiệu cần quan sát|Dấu hiệu|Câu hỏi gợi mở|Nguyên nhân|Cách xác nhận|Hướng sửa|Kiểm chứng)\s*[:\-–—]\s*",
    re.IGNORECASE,
)
MIN_STEP_CHARS = 20


def validate_step_texts(steps: list[str], *, level: HintLevel) -> list[str]:
    violations: list[str] = []
    for index, raw_step in enumerate(steps, start=1):
        step = (raw_step or "").strip()
        while True:
            body = STEP_LABEL_PREFIX_RE.sub("", step, count=1).strip()
            if body == step or not body:
                break
            step = body
        if len(step) < MIN_STEP_CHARS:
            violations.append(
                f"Bước {index} trong steps quá ngắn hoặc rỗng (tối thiểu {MIN_STEP_CHARS} ký tự); "
                "mỗi bước phải chứa 1–2 câu trả lời đầy đủ."
            )
        if META_TOKEN_RE.search(step):
            violations.append(
                f"Bước {index} chứa tên khóa/thành phần nội bộ của hệ thống; "
                "không được nhắc tới suggested_code, reference_ids, static_analysis, JSON hay tên khóa nội bộ trong steps."
            )
        if INSTRUCTION_PARROT_RE.search(step):
            violations.append(
                f"Bước {index} chép lại câu hướng dẫn hệ thống thay vì trả lời cho người học; "
                "hãy diễn đạt lại bằng lời văn chẩn đoán của riêng bạn."
            )
        letters = sum(1 for char in step if char.isalpha())
        if letters >= 20 and not VIETNAMESE_DIACRITIC_RE.search(step.casefold()):
            violations.append(
                f"Bước {index} không phải tiếng Việt có dấu; toàn bộ steps phải viết bằng tiếng Việt."
            )
    return list(dict.fromkeys(violations))


def _normalize_code(value: str) -> str:
    return " ".join(value.split())


def _format_line_ranges(ranges: list[tuple[int, int]], limit: int = 8) -> str:
    parts = [f"{start}–{end}" if start != end else str(start) for start, end in ranges[:limit]]
    if len(ranges) > limit:
        parts.append("…")
    return ", ".join(parts)


def _inline_code_mismatches(answer: str, source_code: str | None) -> list[str]:
    source_lines = [_normalize_code(line) for line in (source_code or "").splitlines() if line.strip()]
    unseen: list[str] = []
    for match in INLINE_CODE.finditer(answer):
        snippet = match.group(1).strip()
        if not snippet or IDENTIFIER.fullmatch(snippet) or not CODE_LIKE.search(snippet):
            continue
        normalized = _normalize_code(snippet)
        if not any(normalized in line for line in source_lines) and snippet not in unseen:
            unseen.append(snippet)
    return unseen


def validate_guidance(
    *,
    level: HintLevel,
    answer: str,
    suggested_code: str | None,
    source_code: str | None,
    require_solution: bool = False,
    language: str | None = None,
    syntax_valid: bool | None = None,
    visible_line_ranges: list[tuple[int, int]] | None = None,
    strict_inline_code_for_level3: bool = False,
) -> list[str]:
    violations: list[str] = []
    normalized_language = (language or "").strip().lower()
    if visible_line_ranges:
        cited_lines = sorted({int(match.group(1)) for match in LINE_CITATION_RE.finditer(answer)})
        out_of_scope = [
            line
            for line in cited_lines
            if not any(start <= line <= end for start, end in visible_line_ranges)
        ]
        if out_of_scope:
            violations.append(
                f"Câu trả lời nhắc tới dòng {', '.join(str(n) for n in out_of_scope)} nhưng dòng đó không nằm trong "
                f"mã nguồn/cửa sổ trọng tâm đã gửi cho model (vùng dòng hợp lệ: {_format_line_ranges(visible_line_ranges)}); "
                "chỉ được dẫn số dòng thật có trong dữ liệu đã cung cấp."
            )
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
        if strict_inline_code_for_level3:
            unseen = _inline_code_mismatches(answer, source_code)
            if unseen:
                violations.append(
                    "Câu trả lời trích đoạn mã không có nguyên văn trong các cửa sổ trọng tâm đã gửi: "
                    + "; ".join(unseen[:3])
                    + ". Chỉ được trích đúng code có trong dữ liệu đã cung cấp."
                )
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

    if level == "Level 1" and BARE_CODE_L1_RE.search(answer):
        violations.append(
            "Level 1 chỉ được diễn đạt bằng lời thường, không được nêu biểu thức code trần (kể cả không có backtick), "
            "lời gọi hàm, chỉ số mảng, phép gán hay tên ngoại lệ kỹ thuật."
        )

    return list(dict.fromkeys(violations))
