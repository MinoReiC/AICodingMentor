
import re
from dataclasses import dataclass


HintLevel = str


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str


@dataclass(frozen=True)
class OutputValidationResult:
    is_valid: bool
    issues: tuple[ValidationIssue, ...] = ()


class OutputValidator:
    MAX_CODE_BLOCK_LINES = 5
    LEVEL_1_DEBUG_SECTIONS = (
        "Vị trí cần chú ý",
        "Gợi ý từ AI",
        "Câu hỏi định hướng",
        "Việc bạn nên thử",
    )
    LEVEL_2_DEBUG_SECTIONS = (
        "Nguyên nhân gốc rễ",
        "Phân tích cơ chế lỗi",
        "Kiến thức liên quan",
        "Hướng khắc phục",
        "Cách kiểm tra lại",
    )
    REQUIRED_DEBUG_SECTIONS = (
        "1. Error Information",
        "2. Root Cause",
        "3. Original Code",
        "4. Suggested Solution",
        "5. Explanation",
        "6. Test Cases",
        "7. Validation Status",
    )

    @staticmethod
    def _normalize_code(code: str) -> str:
        """
        Normalize whitespace outside string literals.
        Preserve whitespace inside string literals.
        """
        result = []
        quote = None
        triple_quote = False
        escaped = False
        pending_space = False
        index = 0

        while index < len(code):
            char = code[index]

            if quote is not None:
                result.append(char)

                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif triple_quote:
                    if code.startswith(quote * 3, index):
                        result.extend([quote, quote])
                        index += 2
                        quote = None
                        triple_quote = False
                elif char == quote:
                    quote = None

                index += 1
                continue

            if char in ("'", '"'):
                if pending_space and result:
                    result.append(" ")
                pending_space = False

                if code.startswith(char * 3, index):
                    result.extend([char, char, char])
                    index += 3
                    quote = char
                    triple_quote = True
                else:
                    result.append(char)
                    index += 1
                    quote = char
                continue

            if char.isspace():
                pending_space = True
                index += 1
                continue

            if pending_space and result:
                result.append(" ")

            pending_space = False
            result.append(char)
            index += 1

        return "".join(result).strip()

    @classmethod
    def _normalize_lines(cls, code: str) -> list[str]:
        return [
            cls._normalize_code(line)
            for line in code.splitlines()
            if line.strip()
        ]

    @classmethod
    def _matches_original_code(
        cls,
        generated_code: str,
        original_code: str,
    ) -> bool:
        generated_lines = cls._normalize_lines(generated_code)
        original_lines = cls._normalize_lines(original_code)

        if not generated_lines:
            return True

        if len(generated_lines) > len(original_lines):
            return False

        window_size = len(generated_lines)

        for index in range(len(original_lines) - window_size + 1):
            original_window = original_lines[
                index:index + window_size
            ]

            if original_window == generated_lines:
                return True

        return False

    @classmethod
    def _matches_original_inline_code(
        cls,
        inline_code: str,
        original_code: str,
    ) -> bool:
        """
        Inline code may quote only one existing original source line.
        """
        generated = cls._normalize_code(inline_code)

        if not generated or "\n" in inline_code or "\r" in inline_code:
            return False

        if re.fullmatch(r"[A-Za-z_]\w*", generated):
            return True

        original_lines = cls._normalize_lines(original_code)

        return any(generated in line for line in original_lines)

    @staticmethod
    def _extract_fenced_code_blocks(
        answer: str,
    ) -> tuple[list[str], list[ValidationIssue]]:
        """
        Extract Markdown fenced code blocks.
        Supports backtick and tilde fences.
        Closing fence must use the same character and
        have a length greater than or equal to the opening fence.
        """
        blocks = []
        issues = []
        lines = answer.splitlines()

        inside_block = False
        opening_char = None
        opening_length = 0
        code_lines = []

        for line in lines:
            stripped = line.lstrip(" ")

            if not inside_block:
                if len(line) - len(stripped) > 3:
                    continue

                if stripped.startswith("```") or stripped.startswith("~~~"):
                    fence_char = stripped[0]
                    fence_length = len(stripped) - len(
                        stripped.lstrip(fence_char)
                    )

                    if fence_length >= 3:
                        inside_block = True
                        opening_char = fence_char
                        opening_length = fence_length
                        code_lines = []

                continue

            stripped = line.lstrip(" ")

            if len(line) - len(stripped) <= 3:
                closing_length = len(stripped) - len(
                    stripped.lstrip(opening_char)
                )

                remaining = stripped[closing_length:]

                if (
                    closing_length >= opening_length
                    and not remaining.strip()
                ):
                    blocks.append("\n".join(code_lines))
                    inside_block = False
                    opening_char = None
                    opening_length = 0
                    code_lines = []
                    continue

            code_lines.append(line)

        if inside_block:
            issues.append(
                ValidationIssue(
                    code="UNCLOSED_CODE_BLOCK",
                    message="Markdown code block is not properly closed.",
                )
            )

        return blocks, issues

    @staticmethod
    def _extract_inline_code(answer: str) -> list[str]:
        """
        Extract inline backtick code outside fenced code blocks.
        """
        inline_codes = []
        lines = answer.splitlines()

        inside_fence = False
        fence_char = None
        fence_length = 0

        for line in lines:
            stripped = line.lstrip(" ")

            if not inside_fence:
                if len(line) - len(stripped) <= 3:
                    if stripped.startswith("```") or stripped.startswith("~~~"):
                        char = stripped[0]
                        length = len(stripped) - len(
                            stripped.lstrip(char)
                        )

                        if length >= 3:
                            inside_fence = True
                            fence_char = char
                            fence_length = length
                            continue
            else:
                if len(line) - len(stripped) <= 3:
                    closing_length = len(stripped) - len(
                        stripped.lstrip(fence_char)
                    )

                    if (
                        closing_length >= fence_length
                        and not stripped[closing_length:].strip()
                    ):
                        inside_fence = False
                        fence_char = None
                        fence_length = 0
                        continue

                continue

            if inside_fence:
                continue

            index = 0

            while index < len(line):
                if line[index] != "`":
                    index += 1
                    continue

                delimiter_length = 1

                while (
                    index + delimiter_length < len(line)
                    and line[index + delimiter_length] == "`"
                ):
                    delimiter_length += 1

                delimiter = "`" * delimiter_length
                closing_index = line.find(
                    delimiter,
                    index + delimiter_length,
                )

                if closing_index == -1:
                    index += delimiter_length
                    continue

                content = line[
                    index + delimiter_length:closing_index
                ]

                inline_codes.append(content)
                index = closing_index + delimiter_length

        return inline_codes

    @classmethod
    def _validate_code_blocks(
        cls,
        answer: str,
        original_code: str,
    ) -> list[ValidationIssue]:
        issues = []

        blocks, extraction_issues = cls._extract_fenced_code_blocks(
            answer
        )
        issues.extend(extraction_issues)

        for block in blocks:
            # Count physical lines, including blank lines.
            physical_line_count = len(block.split("\n")) if block else 0

            if physical_line_count == 0 and block:
                physical_line_count = 1

            if physical_line_count > cls.MAX_CODE_BLOCK_LINES:
                issues.append(
                    ValidationIssue(
                        code="CODE_BLOCK_TOO_LONG",
                        message=(
                            "Generated code block exceeds "
                            "the maximum of 5 lines."
                        ),
                    )
                )
                continue

            if not cls._matches_original_code(block, original_code):
                issues.append(
                    ValidationIssue(
                        code="NEW_CODE_BLOCK_DETECTED",
                        message=(
                            "Generated code contains code "
                            "that does not exist in the original code."
                        ),
                    )
                )

        return issues

    @classmethod
    def _validate_inline_code(
        cls,
        answer: str,
        original_code: str,
    ) -> list[ValidationIssue]:
        issues = []

        inline_codes = cls._extract_inline_code(answer)

        for inline_code in inline_codes:
            if not cls._matches_original_inline_code(
                inline_code,
                original_code,
            ):
                issues.append(
                    ValidationIssue(
                        code="NEW_INLINE_CODE_DETECTED",
                        message=(
                            "Inline code must quote an existing "
                            "line from the original code."
                        ),
                    )
                )

        return issues

    @classmethod
    def _validate_debug_sections(
        cls,
        answer: str,
    ) -> list[ValidationIssue]:
        matches = {
            heading: re.search(
                rf"(?mi)^\s*###\s*{re.escape(heading)}\s*:?\s*$",
                answer,
            )
            for heading in (*cls.REQUIRED_DEBUG_SECTIONS, "Note")
        }
        missing = [
            heading
            for heading in cls.REQUIRED_DEBUG_SECTIONS
            if matches[heading] is None
        ]
        if missing:
            return [
                ValidationIssue(
                    code="MISSING_REQUIRED_SECTIONS",
                    message=(
                        "Level 3 debug answers must include standalone "
                        "headings in this order: "
                        + ", ".join(cls.REQUIRED_DEBUG_SECTIONS)
                        + ". Missing: "
                        + ", ".join(missing)
                        + "."
                    ),
                )
            ]

        positions = [
            matches[heading].start()
            for heading in cls.REQUIRED_DEBUG_SECTIONS
        ]
        note_match = matches["Note"]
        if positions != sorted(positions) or (
            note_match is not None and note_match.start() < positions[-1]
        ):
            return [
                ValidationIssue(
                    code="INVALID_SECTION_ORDER",
                    message=(
                        "Level 3 debug answer headings must appear in this "
                        "order: "
                        + ", ".join(cls.REQUIRED_DEBUG_SECTIONS)
                        + ", with optional Lưu ý last."
                    ),
                )
            ]

        return []

    @staticmethod
    def _validate_bold_numbered_sections(
        answer: str,
        sections: tuple[str, ...],
    ) -> list[ValidationIssue]:
        matches = [
            re.search(
                rf"(?mi)^\s*\*\*\s*{index}\.\s*"
                rf"{re.escape(section)}\s*\*\*\s*$",
                answer,
            )
            for index, section in enumerate(sections, start=1)
        ]
        missing = [
            f"{index}. {section}"
            for index, (section, match) in enumerate(
                zip(sections, matches),
                start=1,
            )
            if match is None
        ]
        if missing:
            expected = ", ".join(
                f"**{index}. {section}**"
                for index, section in enumerate(sections, start=1)
            )
            return [
                ValidationIssue(
                    code="MISSING_REQUIRED_SECTIONS",
                    message=(
                        "Debug answers must include these bold numbered "
                        f"headings in order: {expected}. Missing: "
                        + ", ".join(missing)
                        + "."
                    ),
                )
            ]

        positions = [match.start() for match in matches if match is not None]
        if positions != sorted(positions):
            return [
                ValidationIssue(
                    code="INVALID_SECTION_ORDER",
                    message=(
                        "Debug answer headings must appear in the required "
                        "numbered order."
                    ),
                )
            ]

        return []

    @classmethod
    def validate(
        cls,
        answer: str,
        hint_level: HintLevel,
        original_code: str,
        suggested_code: str | None = None,
        requires_debug_sections: bool = False,
        requires_guided_question: bool = False,
        required_sections: tuple[str, ...] = (),
    ) -> OutputValidationResult:

        if hint_level not in ("Level 1", "Level 2", "Level 3"):
            return OutputValidationResult(
                False,
                (
                    ValidationIssue(
                        "INVALID_HINT_LEVEL",
                        "Unsupported hint level.",
                    ),
                ),
            )

        if not isinstance(answer, str) or not answer.strip():
            return OutputValidationResult(
                False,
                (
                    ValidationIssue(
                        "EMPTY_ANSWER",
                        "AI answer must not be empty.",
                    ),
                ),
            )

        if not isinstance(original_code, str):
            return OutputValidationResult(
                False,
                (
                    ValidationIssue(
                        "INVALID_ORIGINAL_CODE",
                        "original_code must be a string.",
                    ),
                ),
            )

        if hint_level == "Level 3" and requires_debug_sections:
            issues = cls._validate_debug_sections(answer)
            return OutputValidationResult(
                is_valid=not issues,
                issues=tuple(issues),
            )

        if hint_level == "Level 3":
            return OutputValidationResult(is_valid=True)

        issues = []

        if requires_guided_question and not re.search(r"[?？]", answer):
            issues.append(
                ValidationIssue(
                    "MISSING_GUIDED_QUESTION",
                    "Level 1 debug answers must include one concrete "
                    "self-check question.",
                )
            )

        if suggested_code is not None:
            issues.append(
                ValidationIssue(
                    "SUGGESTED_CODE_NOT_ALLOWED",
                    f"{hint_level} must not contain suggested_code.",
                )
            )

        if required_sections:
            issues.extend(
                cls._validate_bold_numbered_sections(
                    answer,
                    required_sections,
                )
            )

        issues.extend(
            cls._validate_code_blocks(answer, original_code)
        )

        issues.extend(
            cls._validate_inline_code(answer, original_code)
        )

        return OutputValidationResult(
            is_valid=len(issues) == 0,
            issues=tuple(issues),
        )


