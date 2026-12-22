import ast
import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal
import asyncio

from ai_engine.core.config import get_settings
from ai_engine.schemas.debug_case import DebugCase
from ai_engine.services.analysis.intent_router import (
    AnalysisIntent,
    normalize_message,
    route_intent,
)
from ai_engine.schemas.analysis_response import (
    TargetRange,
)
from ai_engine.services.guardrails.output_validator import OutputValidator
from ai_engine.services.llm.client import (
    OllamaClient,
    OllamaClientError,
)
from ai_engine.services.llm.prompts import build_debug_messages

_VIETNAMESE_DIACRITICS = re.compile(
    "[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩ"
    "òóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]"
)
_ENGLISH_LANGUAGE_REQUEST = re.compile(
    r"\b(answer in english|respond in english|write in english|"
    r"bang tieng anh)\b"
)


@dataclass(frozen=True)
class GeneratedAnalysis:
    answer: str
    status: Literal[
        "success",
        "need_more_context",
    ] = "success"
    confidence: float | None = None
    suggested_code: str | None = None
    target_range: TargetRange | None = None
    required_context: list[str] = field(default_factory=list)
    terminal_command: str | None = None
    analysis_limitations: list[str] = field(default_factory=list)
    answer_sections: dict[str, str | None] | None = None
    retries: int = 0


class LLMOutputValidationError(Exception):
    """Raised when generated output fails validation."""


class LLMGenerator:
    """Generate and validate structured debugging explanations."""

    MAX_REQUESTED_CONTEXT_FILES = 3
    OUTPUT_TOKENS_BY_LEVEL = {
        "Level 1": 256,
        "Level 2": 512,
        "Level 3": 640,
    }

    def __init__(self, client: OllamaClient | None = None):
        self.client = client or OllamaClient()

    @staticmethod
    def _response_schema(
        require_debug_sections: bool = False,
    ) -> dict[str, Any]:
        """Constrain only fields consumed by the interactive client."""
        properties = {
            "type": "object",
            "properties": {
                "answer": {"type": "string"},
                "status": {
                    "type": "string",
                    "enum": [
                        "success",
                        "need_more_context",
                    ],
                },
                "required_context": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": LLMGenerator.MAX_REQUESTED_CONTEXT_FILES,
                },
                "terminal_command": {
                    "type": "null",
                },
                "suggested_code": {
                    "type": ["string", "null"],
                },
                "target_range": {
                    "type": ["object", "null"],
                    "properties": {
                        "relative_path": {"type": "string"},
                        "start_line": {"type": "integer", "minimum": 1},
                        "end_line": {"type": "integer", "minimum": 1},
                    },
                    "required": ["relative_path", "start_line", "end_line"],
                },
                "confidence": {"type": ["number", "null"]},
            },
        }
        required = [
            "status",
            "required_context",
            "terminal_command",
            "suggested_code",
            "target_range",
            "confidence",
        ]
        if require_debug_sections:
            properties["properties"]["answer_sections"] = {
                "type": "object",
                "properties": {
                    "nguyen_nhan": {"type": "string"},
                    "cach_sua": {"type": "string"},
                    "vi_sao_hieu_qua": {"type": "string"},
                    "test_cases": {"type": "string"},
                    "luu_y": {"type": ["string", "null"]},
                },
                "required": [
                    "nguyen_nhan",
                    "cach_sua",
                    "vi_sao_hieu_qua",
                    "test_cases",
                    "luu_y",
                ],
            }
            required.append("answer_sections")
        else:
            required.append("answer")

        properties["required"] = required
        return properties

    @staticmethod
    def _parse_response(
        content: str,
        require_debug_sections: bool = False,
    ) -> GeneratedAnalysis:
        """Parse and validate the JSON returned by Ollama."""

        try:
            data = json.loads(content)

            if not isinstance(data, dict):
                raise ValueError("The JSON response must be an object.")

            if require_debug_sections:
                sections = data.get("answer_sections")
                if not isinstance(sections, dict):
                    raise ValueError("'answer_sections' must be an object.")

                section_values = {
                    "nguyen_nhan": sections.get("nguyen_nhan"),
                    "cach_sua": sections.get("cach_sua"),
                    "vi_sao_hieu_qua": sections.get("vi_sao_hieu_qua"),
                    "test_cases": sections.get("test_cases"),
                }
                if not all(
                    isinstance(value, str) and value.strip()
                    for value in section_values.values()
                ):
                    raise ValueError(
                        "'answer_sections' must contain non-empty "
                        "nguyen_nhan, cach_sua, vi_sao_hieu_qua, and "
                        "test_cases strings."
                    )
                if not all(
                    re.search(
                        "[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩ"
                        "òóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
                        value.casefold(),
                    )
                    for value in section_values.values()
                ):
                    raise ValueError(
                        "The answer_sections content must be written in Vietnamese."
                    )

                note = sections.get("luu_y")
                if note is not None and not isinstance(note, str):
                    raise ValueError(
                        "'answer_sections.luu_y' must be a string or null."
                    )
                answer = "\n\n".join(
                    value.strip()
                    for value in section_values.values()
                )
                if note and note.strip():
                    answer += f"\n\n{note.strip()}"
            else:
                answer = data.get("answer")
                if not isinstance(answer, str) or not answer.strip():
                    raise ValueError("'answer' must be a non-empty string.")

            status = data.get("status", "success")
            if status not in {
                "success",
                "need_more_context",
                "need_terminal",
            }:
                raise ValueError("'status' must be a supported analysis status.")
            if status == "need_terminal":
                status = "success"

            def normalize_confidence(value: Any) -> Any:
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and 1 < value <= 100
                ):
                    return value / 100
                return value

            raw_target_range = data.get("target_range")
            target_range = (
                TargetRange.model_validate(raw_target_range)
                if raw_target_range is not None
                else None
            )

            confidence = normalize_confidence(data.get("confidence"))
            if confidence is not None:
                if not isinstance(confidence, (int, float)):
                    raise ValueError("'confidence' must be a number or null.")

                if not 0 <= confidence <= 1:
                    raise ValueError("'confidence' must be between 0 and 1.")

            suggested_code = data.get("suggested_code")
            if suggested_code is not None and not isinstance(
                suggested_code, str
            ):
                raise ValueError("'suggested_code' must be a string or null.")

            terminal_command = None

            required_context = data.get("required_context", [])
            analysis_limitations = data.get("analysis_limitations", [])

            if not isinstance(required_context, list) or not all(
                isinstance(item, str) for item in required_context
            ):
                raise ValueError("'required_context' must be a list of strings.")

            if not isinstance(analysis_limitations, list) or not all(
                isinstance(item, str) for item in analysis_limitations
            ):
                raise ValueError(
                    "'analysis_limitations' must be a list of strings."
                )

            return GeneratedAnalysis(
                answer=answer.strip(),
                status=status,
                confidence=confidence,
                suggested_code=suggested_code,
                terminal_command=terminal_command,
                target_range=target_range,
                required_context=required_context,
                analysis_limitations=analysis_limitations,
                answer_sections=(
                    {
                        **section_values,
                        "luu_y": note,
                    }
                    if require_debug_sections
                    else None
                ),
            )

        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            raise OllamaClientError(
                f"Invalid structured JSON from Ollama: {exc}"
            ) from exc

    MAX_RETRIES = 2

    @staticmethod
    def _validate_target_range(
        target_range: TargetRange | None,
        debug_case: DebugCase,
    ) -> None:
        if target_range is None:
            raise LLMOutputValidationError(
                "TARGET_RANGE_REQUIRED: a code suggestion must identify the "
                "exact file and line range it replaces."
            )

        available_ranges: dict[str, tuple[int, int]] = {}
        active = debug_case.code_context
        if active.relative_path:
            available_ranges[active.relative_path] = (
                active.start_line,
                active.end_line,
            )
        for project_file in debug_case.project_files:
            available_ranges[project_file.relative_path] = (
                1,
                len(project_file.content.splitlines()),
            )

        allowed_range = available_ranges.get(target_range.relative_path)
        if allowed_range is None:
            raise LLMOutputValidationError(
                "TARGET_RANGE_OUTSIDE_CONTEXT: the target file must be the "
                "active code file or a file included in project context."
            )

        min_line, max_line = allowed_range
        if (
            target_range.end_line < target_range.start_line
            or target_range.start_line < min_line
            or target_range.end_line > max_line
        ):
            raise LLMOutputValidationError(
                "TARGET_RANGE_INVALID: the target lines must be within the "
                "provided source file and in ascending order."
            )

    @staticmethod
    def _is_positive_filter(test: ast.expr, item_name: str) -> bool:
        if not isinstance(test, ast.Compare) or len(test.ops) != 1:
            return False
        if len(test.comparators) != 1:
            return False

        left, right = test.left, test.comparators[0]
        zero = lambda node: (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and node.value == 0
        )
        return (
            isinstance(left, ast.Name)
            and left.id == item_name
            and isinstance(test.ops[0], ast.Gt)
            and zero(right)
        ) or (
            zero(left)
            and isinstance(test.ops[0], ast.Lt)
            and isinstance(right, ast.Name)
            and right.id == item_name
        )

    @classmethod
    def _positive_filtered_average_specs(
        cls,
        source: str,
    ) -> list[tuple[str, str, str]]:
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []

        specs = []
        for function in (
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        ):
            parameters = {
                argument.arg
                for argument in (
                    *function.args.posonlyargs,
                    *function.args.args,
                    *function.args.kwonlyargs,
                )
            }
            filtered_accumulators = set()
            for loop in ast.walk(function):
                if (
                    not isinstance(loop, ast.For)
                    or not isinstance(loop.target, ast.Name)
                    or not isinstance(loop.iter, ast.Name)
                    or loop.iter.id not in parameters
                ):
                    continue
                item_name = loop.target.id
                for condition in ast.walk(loop):
                    if (
                        not isinstance(condition, ast.If)
                        or not cls._is_positive_filter(
                            condition.test,
                            item_name,
                        )
                    ):
                        continue
                    filtered_accumulators.update(
                        statement.target.id
                        for statement in ast.walk(condition)
                        if isinstance(statement, ast.AugAssign)
                        and isinstance(statement.target, ast.Name)
                        and isinstance(statement.value, ast.Name)
                        and statement.value.id == item_name
                    )

            for division in ast.walk(function):
                if (
                    not isinstance(division, ast.BinOp)
                    or not isinstance(division.op, ast.Div)
                    or not isinstance(division.left, ast.Name)
                    or division.left.id not in filtered_accumulators
                    or not isinstance(division.right, ast.Call)
                    or not isinstance(division.right.func, ast.Name)
                    or division.right.func.id != "len"
                    or len(division.right.args) != 1
                    or not isinstance(division.right.args[0], ast.Name)
                    or division.right.args[0].id not in parameters
                ):
                    continue
                specs.append(
                    (
                        function.name,
                        division.right.args[0].id,
                        division.left.id,
                    )
                )
        return specs

    @classmethod
    def _validate_positive_average_solution(
        cls,
        original_code: str,
        suggested_code: str,
        user_message: str,
        answer_sections: dict[str, str | None] | None,
    ) -> None:
        normalized_message = normalize_message(user_message)
        requests_positive_average = (
            "trung binh" in normalized_message
            and ("duong" in normalized_message or "positive" in normalized_message)
        )
        if not requests_positive_average:
            return

        specs = cls._positive_filtered_average_specs(original_code)
        if not specs:
            return

        if answer_sections is not None:
            root_cause = normalize_message(
                answer_sections.get("nguyen_nhan") or ""
            )
            solution_text = normalize_message(
                answer_sections.get("cach_sua") or ""
            )
            explanation = normalize_message(
                answer_sections.get("vi_sao_hieu_qua") or ""
            )
            if not (
                "mau so" in root_cause
                and "duong" in root_cause
                and any(
                    term in root_cause
                    for term in ("danh sach", "toan bo", "dau vao")
                )
                and "duong" in solution_text
                and any(
                    term in solution_text
                    for term in ("mau so", "dem")
                )
                and "duong" in explanation
                and any(
                    term in explanation
                    for term in ("mau so", "cung tap")
                )
            ):
                raise LLMOutputValidationError(
                    "FILTERED_AVERAGE_SOLUTION_MISMATCH: Root Cause, "
                    "Suggested Solution, and Explanation must consistently "
                    "identify that the numerator filters positive values "
                    "while the current denominator counts the full input."
                )

        try:
            solution = ast.parse(suggested_code)
        except SyntaxError:
            return

        functions = {
            node.name: node
            for node in ast.walk(solution)
            if isinstance(node, ast.FunctionDef)
        }
        for function_name, parameter, _ in specs:
            function = functions.get(function_name)
            if function is None:
                continue

            filtered_sums = set()
            positive_counters = set()
            filtered_collections: dict[str, str] = {}
            for loop in ast.walk(function):
                if (
                    not isinstance(loop, ast.For)
                    or not isinstance(loop.target, ast.Name)
                    or not isinstance(loop.iter, ast.Name)
                    or loop.iter.id != parameter
                ):
                    continue
                item_name = loop.target.id
                for condition in ast.walk(loop):
                    if (
                        not isinstance(condition, ast.If)
                        or not cls._is_positive_filter(
                            condition.test,
                            item_name,
                        )
                    ):
                        continue
                    for statement in ast.walk(condition):
                        if (
                            not isinstance(statement, ast.AugAssign)
                            or not isinstance(statement.target, ast.Name)
                        ):
                            continue
                        if (
                            isinstance(statement.value, ast.Name)
                            and statement.value.id == item_name
                        ):
                            filtered_sums.add(statement.target.id)
                        elif (
                            isinstance(statement.value, ast.Constant)
                            and statement.value.value == 1
                        ):
                            positive_counters.add(statement.target.id)

            for assignment in ast.walk(function):
                if not isinstance(assignment, ast.Assign):
                    continue
                if not isinstance(assignment.value, ast.ListComp):
                    continue
                for target in assignment.targets:
                    if not isinstance(target, ast.Name):
                        continue
                    for generator in assignment.value.generators:
                        if (
                            not isinstance(generator.iter, ast.Name)
                            or generator.iter.id != parameter
                            or not isinstance(generator.target, ast.Name)
                        ):
                            continue
                        if any(
                            cls._is_positive_filter(condition, generator.target.id)
                            for condition in generator.ifs
                        ):
                            filtered_collections[target.id] = generator.target.id

            has_matching_average = False
            for division in ast.walk(function):
                if (
                    not isinstance(division, ast.BinOp)
                    or not isinstance(division.op, ast.Div)
                ):
                    continue
                valid_numerator = (
                    isinstance(division.left, ast.Name)
                    and division.left.id in filtered_sums
                ) or (
                    isinstance(division.left, ast.Call)
                    and isinstance(division.left.func, ast.Name)
                    and division.left.func.id == "sum"
                    and len(division.left.args) == 1
                    and isinstance(division.left.args[0], ast.Name)
                    and division.left.args[0].id in filtered_collections
                )
                valid_denominator = (
                    isinstance(division.right, ast.Name)
                    and division.right.id in positive_counters
                ) or (
                    isinstance(division.right, ast.Call)
                    and isinstance(division.right.func, ast.Name)
                    and division.right.func.id == "len"
                    and len(division.right.args) == 1
                    and isinstance(division.right.args[0], ast.Name)
                    and division.right.args[0].id in filtered_collections
                )
                if valid_numerator and valid_denominator:
                    has_matching_average = True
                    break

            if not has_matching_average:
                raise LLMOutputValidationError(
                    "FILTERED_AVERAGE_SOLUTION_MISMATCH: the code sums only "
                    "values passing the positive filter, so its denominator "
                    "must count those same values. Keep the existing empty "
                    "input behavior and do not hardcode sample results."
                )

    @staticmethod
    def _format_debug_answer(
        answer: str,
        debug_case: DebugCase,
    ) -> str:
        title_by_level = {
            "Level 1": "Gợi ý tìm lỗi",
            "Level 2": "Phân tích lỗi",
            "Level 3": "Đề xuất giải pháp",
        }
        title = title_by_level[debug_case.hint_level]

        category_labels = {
            "SYNTAX": "Syntax Error",
            "TYPE": "Type Error",
            "NAME_RESOLUTION": "Name Resolution Error",
            "RUNTIME": "Runtime Error",
            "LOGIC": "Logic Error",
            "BUSINESS_RULE": "Business Logic Error",
            "ENVIRONMENT_DEPENDENCY": "Environment Error",
            "UNKNOWN": "Unknown Error",
        }

        finding = next(
            (
                item
                for item in debug_case.analysis_findings
                if item.error_location is not None
            ),
            None,
        )
        parsed_error = debug_case.parsed_error
        category = (
            parsed_error.error_category
            if parsed_error and parsed_error.error_category
            else finding.category if finding else None
        )
        normalized_category = (
            category.upper().replace(" ", "_") if category else None
        )
        if normalized_category and normalized_category.endswith("_ERROR"):
            normalized_category = normalized_category.removesuffix("_ERROR")
        error_type = (
            parsed_error.error_type
            if parsed_error and parsed_error.error_type
            else finding.error_type if finding else None
        )
        error_label = category_labels.get(
            normalized_category or "",
            error_type or "Chưa xác định",
        )
        if (
            error_type
            and normalized_category in category_labels
            and error_type.casefold() != error_label.casefold()
        ):
            error_label = f"{error_label} ({error_type})"

        diagnostic_line = (
            parsed_error.error_line
            if parsed_error and parsed_error.error_line is not None
            else finding.error_location.line
            if finding and finding.error_location
            else None
        )
        diagnostics_with_lines = [
            item
            for item in debug_case.raw_diagnostics
            if item.get("line") is not None
            or item.get("start_line") is not None
        ]
        diagnostic = next(
            (
                item
                for item in diagnostics_with_lines
                if diagnostic_line is not None
                and (
                    item.get("line") or item.get("start_line")
                ) == diagnostic_line
            ),
            diagnostics_with_lines[0] if diagnostic_line is None
            and diagnostics_with_lines else {},
        )

        if parsed_error and parsed_error.error_line is not None:
            relative_path = (
                debug_case.code_context.relative_path
                or (
                    finding.error_location.relative_path
                    if finding and finding.error_location
                    else None
                )
                or diagnostic.get("relative_path")
                or diagnostic.get("file")
                or diagnostic.get("path")
            )
            line = parsed_error.error_line
        elif finding and finding.error_location:
            relative_path = finding.error_location.relative_path
            line = finding.error_location.line
        else:
            relative_path = (
                diagnostic.get("relative_path")
                or diagnostic.get("file")
                or diagnostic.get("path")
                or debug_case.code_context.relative_path
            )
            line = diagnostic.get("line") or diagnostic.get("start_line")

        location = relative_path or "Chưa xác định"
        if line is not None:
            location = f"{location}:{line}"

        severity = str(diagnostic.get("severity") or "Chưa xác định")
        if severity.casefold() in {"error", "warning", "info"}:
            severity = severity.capitalize()

        error_info = (
            "**Thông tin lỗi**\n"
            f"- Loại lỗi: {error_label}\n"
            f"- Vị trí: {location}\n"
            f"- Mức độ: {severity}"
        )
        return f"## {title}\n\n{error_info}\n\n{answer.strip()}"

    @staticmethod
    def _original_code_excerpt(
        debug_case: DebugCase,
        target_range: TargetRange | None,
    ) -> str | None:
        if target_range is not None:
            if target_range.relative_path == debug_case.code_context.relative_path:
                content = debug_case.code_context.content
                first_line = debug_case.code_context.start_line
            else:
                project_file = next(
                    (
                        item
                        for item in debug_case.project_files
                        if item.relative_path == target_range.relative_path
                    ),
                    None,
                )
                if project_file is None:
                    return None
                content = project_file.content
                first_line = 1
            start = target_range.start_line - first_line
            end = target_range.end_line - first_line + 1
            lines = content.splitlines()
            if start < 0 or end > len(lines):
                return None
            return "\n".join(lines[start:end])

        error_line = (
            debug_case.parsed_error.error_line
            if debug_case.parsed_error
            else None
        )
        if error_line is None:
            error_line = next(
                (
                    finding.error_location.line
                    for finding in debug_case.analysis_findings
                    if finding.error_location
                    and finding.error_location.line is not None
                ),
                None,
            )
        if error_line is None:
            return None

        index = error_line - debug_case.code_context.start_line
        lines = debug_case.code_context.content.splitlines()
        if index < 0 or index >= len(lines):
            return None
        return lines[index]

    @classmethod
    def _format_level_3_solution(
        cls,
        answer_sections: dict[str, str | None],
        suggested_code: str | None,
        target_range: TargetRange | None,
        debug_case: DebugCase,
    ) -> str:
        formatted = cls._format_debug_answer("", debug_case)
        error_information = formatted.split("\n\n", 2)[1]
        error_information = error_information.replace(
            "**Thông tin lỗi**\n",
            "",
            1,
        )

        original_code = cls._original_code_excerpt(
            debug_case,
            target_range,
        )
        if original_code is None:
            original_code_section = (
                "Không xác định được chính xác đoạn mã nguồn cần trích "
                "từ ngữ cảnh được cung cấp."
            )
        else:
            original_code_section = (
                f"```{debug_case.language}\n{original_code}\n```"
            )

        if suggested_code:
            suggested_solution = (
                f"{answer_sections['cach_sua']}\n\n"
                "Bản đề xuất đầy đủ được hiển thị trong Code Preview bên dưới."
            )
            if target_range:
                suggested_solution += (
                    f"\nVị trí thay thế: {target_range.relative_path}:"
                    f"{target_range.start_line}-{target_range.end_line}."
                )
            validation_status = (
                "Đã kiểm tra cú pháp Python; chưa chạy kiểm thử hành vi."
                if debug_case.language.lower() == "python"
                else "Chưa chạy kiểm thử; code chỉ là đề xuất và chưa "
                "được xác minh."
            )
        else:
            suggested_solution = (
                "Chưa có đủ căn cứ để đưa ra bản sửa an toàn; không có "
                "Code Preview."
            )
            validation_status = (
                "Không có giải pháp được đề xuất; chưa có kiểm thử nào "
                "được xác nhận."
            )

        sections = [
            f"### 1. Error Information\n{error_information}",
            f"### 2. Root Cause\n{answer_sections['nguyen_nhan']}",
            f"### 3. Original Code\n{original_code_section}",
            f"### 4. Suggested Solution\n{suggested_solution}",
            f"### 5. Explanation\n{answer_sections['vi_sao_hieu_qua']}",
            f"### 6. Test Cases\n{answer_sections['test_cases']}",
            f"### 7. Validation Status\n{validation_status}",
        ]
        if answer_sections.get("luu_y"):
            sections.append(f"### Note\n{answer_sections['luu_y']}")

        return "## Đề xuất giải pháp\n\n" + "\n\n".join(sections)

    @staticmethod
    def _ensure_level_1_guided_question(
        answer: str,
        debug_case: DebugCase,
    ) -> str:
        if re.search(r"[?؟]", answer):
            return answer

        parsed_line = (
            debug_case.parsed_error.error_line
            if debug_case.parsed_error
            else None
        )
        finding_line = next(
            (
                finding.error_location.line
                for finding in debug_case.analysis_findings
                if finding.error_location and finding.error_location.line
            ),
            None,
        )
        line = parsed_line or finding_line
        if line is None:
            question = (
                "Với dữ liệu đầu vào đã gửi, kết quả trung gian ở từng bước "
                "có khớp với kết quả mong đợi không?"
            )
        else:
            question = (
                f"Tại dòng {line}, điều kiện xử lý có bao quát đúng trường "
                "hợp đầu vào gây ra lỗi không?"
            )

        heading = re.search(
            r"(?mi)^\s*(?:\*\*)?3\.\s*Câu hỏi định hướng(?:\*\*)?\s*$",
            answer,
        )
        if heading:
            insertion_point = re.search(
                r"(?mi)^\s*(?:\*\*)?4\.\s*",
                answer[heading.end():],
            )
            if insertion_point:
                position = heading.end() + insertion_point.start()
                return (
                    f"{answer[:position].rstrip()}\n{question}\n\n"
                    f"{answer[position:].lstrip()}"
                )
            return f"{answer.rstrip()}\n{question}"

        return (
            f"{answer.rstrip()}\n\n"
            f"**3. Câu hỏi định hướng**\n{question}"
        )

    @staticmethod
    def _level_1_fallback_answer(debug_case: DebugCase) -> str:
        line = (
            debug_case.parsed_error.error_line
            if debug_case.parsed_error
            else None
        )
        if line is None:
            line = next(
                (
                    finding.error_location.line
                    for finding in debug_case.analysis_findings
                    if finding.error_location
                    and finding.error_location.line is not None
                ),
                None,
            )

        location = (
            f" Tập trung vào dòng {line}."
            if line is not None
            else " Tập trung vào đoạn xử lý liên quan trong file đang mở."
        )
        return (
            "**1. Vị trí cần chú ý**\n"
            f"Hãy kiểm tra luồng xử lý dữ liệu.{location}\n\n"
            "**2. Gợi ý từ AI**\n"
            "Đối chiếu từng bước xử lý với kết quả mà bạn mong đợi; hiện "
            "chưa đủ căn cứ để khẳng định nguyên nhân cụ thể.\n\n"
            "**3. Câu hỏi định hướng**\n"
            "Khi theo dõi từng giá trị đầu vào, ở bước nào kết quả bắt đầu "
            "khác với mong đợi?\n\n"
            "**4. Việc bạn nên thử**\n"
            "Thử kiểm tra bằng một bộ dữ liệu nhỏ và so sánh kết quả trung "
            "gian; câu trả lời này chưa chạy lệnh kiểm thử."
        )

    async def generate(
        self,
        debug_case: DebugCase,
        retrieved_context: str | None = None,
    ) -> GeneratedAnalysis:
        messages = build_debug_messages(
            debug_case=debug_case,
            retrieved_context=retrieved_context,
        )
        requires_debug_sections = (
            debug_case.hint_level == "Level 3"
            and route_intent(debug_case) == AnalysisIntent.DEBUG
        )
        requires_guided_question = (
            debug_case.hint_level == "Level 1"
            and route_intent(debug_case) == AnalysisIntent.DEBUG
        )
        required_sections: tuple[str, ...] = ()
        if requires_guided_question:
            required_sections = OutputValidator.LEVEL_1_DEBUG_SECTIONS
        elif (
            debug_case.hint_level == "Level 2"
            and route_intent(debug_case) == AnalysisIntent.DEBUG
        ):
            required_sections = OutputValidator.LEVEL_2_DEBUG_SECTIONS
        requires_vietnamese = not _ENGLISH_LANGUAGE_REQUEST.search(
            normalize_message(debug_case.user_message)
        )

        retries = 0
        last_error = None

        try:
            async with asyncio.timeout(None):
                while True:
                    try:
                        retry_requires_quality_model = (
                            debug_case.hint_level == "Level 1"
                            and (
                                (
                                    isinstance(
                                        last_error,
                                        LLMOutputValidationError,
                                    )
                                    and any(
                                        issue_code in str(last_error)
                                        for issue_code in (
                                            "NEW_INLINE_CODE_DETECTED",
                                            "NEW_CODE_BLOCK_DETECTED",
                                            "CODE_BLOCK_TOO_LONG",
                                            "ANSWER_NOT_VIETNAMESE",
                                        )
                                    )
                                )
                                or (
                                    isinstance(last_error, OllamaClientError)
                                    and "requested workspace files that are "
                                    "not available" in str(last_error)
                                )
                            )
                        )
                        content = await self.client.generate(
                            messages,
                            response_format=self._response_schema(
                                require_debug_sections=requires_debug_sections,
                            ),
                            model=(
                                get_settings().ollama_model
                                if retry_requires_quality_model
                                else get_settings().ollama_fast_model
                                if debug_case.hint_level == "Level 1"
                                else get_settings().ollama_model
                            ),
                            num_predict=(
                                self.OUTPUT_TOKENS_BY_LEVEL[
                                    debug_case.hint_level
                                ]
                                * (retries + 1)
                            ),
                        )

                        result = self._parse_response(
                            content,
                            require_debug_sections=requires_debug_sections,
                        )
                        if (
                            result.status == "success"
                            and requires_vietnamese
                            and not requires_debug_sections
                            and not _VIETNAMESE_DIACRITICS.search(
                                result.answer.casefold()
                            )
                        ):
                            raise LLMOutputValidationError(
                                "ANSWER_NOT_VIETNAMESE: the answer must be "
                                "written in Vietnamese unless another "
                                "language was explicitly requested."
                            )
                        if result.status == "need_more_context":
                            allowed_paths = set(debug_case.workspace_files)
                            included_paths = {
                                project_file.relative_path
                                for project_file in debug_case.project_files
                            }
                            requested_paths = list(
                                dict.fromkeys(
                                    path
                                    for path in result.required_context
                                    if path in allowed_paths
                                    and path not in included_paths
                                )
                            )[: self.MAX_REQUESTED_CONTEXT_FILES]
                            if not requested_paths:
                                raise OllamaClientError(
                                    "The model requested workspace files that "
                                    "are not available in the request."
                                )
                            return GeneratedAnalysis(
                                answer=(
                                    "Mình cần xem nội dung một số file liên quan "
                                    "trước khi có thể kết luận chính xác."
                                ),
                                status="need_more_context",
                                confidence=result.confidence,
                                required_context=requested_paths,
                                retries=retries,
                            )
                        if result.required_context:
                            raise OllamaClientError(
                                "The model returned requested files without "
                                "need_more_context status."
                            )

                        answer = result.answer
                        if requires_guided_question:
                            answer = self._ensure_level_1_guided_question(
                                answer,
                                debug_case,
                            )

                        # Level 1 and Level 2 must not return suggested fix code.
                        suggested_code = result.suggested_code
                        if debug_case.hint_level in ("Level 1", "Level 2"):
                            suggested_code = None
                        if (
                            debug_case.hint_level == "Level 3"
                            and result.status == "success"
                            and suggested_code
                        ):
                            self._validate_target_range(
                                result.target_range,
                                debug_case,
                            )
                            if debug_case.language.lower() == "python":
                                try:
                                    ast.parse(suggested_code)
                                except SyntaxError as exc:
                                    raise LLMOutputValidationError(
                                        "SUGGESTED_CODE_INVALID_SYNTAX: the "
                                        "Python suggestion must be complete "
                                        "and syntactically valid."
                                    ) from exc
                                if requires_debug_sections:
                                    self._validate_positive_average_solution(
                                        debug_case.code_context.content,
                                        suggested_code,
                                        debug_case.user_message,
                                        result.answer_sections,
                                    )

                        if (
                            debug_case.hint_level == "Level 3"
                            and (result.confidence is None or result.confidence < 0.7)
                        ):
                            suggested_code = None

                        if requires_debug_sections and result.answer_sections:
                            answer = self._format_level_3_solution(
                                result.answer_sections,
                                suggested_code,
                                result.target_range,
                                debug_case,
                            )

                        validation = OutputValidator.validate(
                            answer=answer,
                            hint_level=debug_case.hint_level,
                            original_code=debug_case.code_context.content,
                            suggested_code=suggested_code,
                            requires_debug_sections=requires_debug_sections,
                            requires_guided_question=requires_guided_question,
                            required_sections=required_sections,
                        )

                        if not validation.is_valid:
                            issue_details = "\n".join(
                                f"- {issue.code}: {issue.message}"
                                for issue in validation.issues
                            )

                            raise LLMOutputValidationError(
                                "Generated answer failed validation:\n"
                                f"{issue_details}"
                            )

                        if (
                            not requires_debug_sections
                            and route_intent(debug_case) == AnalysisIntent.DEBUG
                        ):
                            answer = self._format_debug_answer(
                                answer,
                                debug_case,
                            )

                        return GeneratedAnalysis(
                            answer=answer,
                            status="success",
                            confidence=result.confidence,
                            suggested_code=suggested_code,
                            target_range=result.target_range,
                            required_context=result.required_context,
                            analysis_limitations=result.analysis_limitations,
                            answer_sections=result.answer_sections,
                            retries=retries,
                        )

                    except LLMOutputValidationError as exc:
                        last_error = exc

                    except OllamaClientError as exc:
                        # Retry malformed/empty structured responses only.
                        # Connection and timeout errors are handled separately.
                        if type(exc) is not OllamaClientError:
                            raise
                        last_error = exc

                    if retries >= self.MAX_RETRIES:
                        if (
                            requires_debug_sections
                            and isinstance(last_error, LLMOutputValidationError)
                            and "FILTERED_AVERAGE_SOLUTION_MISMATCH"
                            in str(last_error)
                        ):
                            specs = self._positive_filtered_average_specs(
                                debug_case.code_context.content,
                            )
                            function_name, parameter, accumulator = specs[0]
                            answer_sections = {
                                "nguyen_nhan": (
                                    f"Trong hàm {function_name}, {accumulator} "
                                    f"chỉ cộng các giá trị dương nhưng phép chia "
                                    f"lại dùng toàn bộ {parameter} làm mẫu số. "
                                    "Hai vế đang tính trên hai tập giá trị khác nhau."
                                ),
                                "cach_sua": (
                                    "Chưa có bản sửa đủ căn cứ để hiển thị. "
                                    "Không đưa Code Preview vì các đề xuất vừa "
                                    "tạo chưa được xác nhận là dùng cùng tập "
                                    "giá trị cho tổng và mẫu số."
                                ),
                                "vi_sao_hieu_qua": (
                                    "Một cách sửa đúng cần tính trung bình trên "
                                    "cùng tập giá trị được cộng, đồng thời giữ "
                                    "nguyên cách xử lý đầu vào rỗng đã có."
                                ),
                                "test_cases": (
                                    "Kiểm tra dữ liệu có cả số dương và không "
                                    "dương, chỉ có số dương, không có số dương "
                                    "và danh sách rỗng."
                                ),
                                "luu_y": None,
                            }
                            return GeneratedAnalysis(
                                answer=self._format_level_3_solution(
                                    answer_sections,
                                    None,
                                    None,
                                    debug_case,
                                ),
                                status="success",
                                confidence=None,
                                retries=retries,
                                answer_sections=answer_sections,
                            )
                        if isinstance(last_error, LLMOutputValidationError):
                            if requires_guided_question:
                                fallback = self._level_1_fallback_answer(
                                    debug_case,
                                )
                                return GeneratedAnalysis(
                                    answer=self._format_debug_answer(
                                        fallback,
                                        debug_case,
                                    ),
                                    status="success",
                                    confidence=None,
                                    retries=retries,
                                )
                            raise last_error
                        if (
                            isinstance(last_error, OllamaClientError)
                            and "requested workspace files that are not available"
                            in str(last_error)
                        ):
                            return GeneratedAnalysis(
                                answer=(
                                    "Model vẫn yêu cầu file bổ sung có đường "
                                    "dẫn không nằm trong request nên mình chưa "
                                    "thể kiểm tra nội dung file đó. Mình có thể "
                                    "phân tích file đang mở; chỉ bật “Phân tích "
                                    "nhiều file/project” nếu bạn nghi lỗi nằm "
                                    "trong một file phụ thuộc khác."
                                ),
                                status="success",
                                confidence=None,
                                retries=retries,
                            )

                        raise OllamaClientError(
                            "Ollama failed to return valid structured output "
                            f"after {retries} retries: {last_error}"
                        ) from last_error

                    retries += 1

                    # Give the model feedback so it can correct its output.
                    messages = [message.copy() for message in messages]
                    correction = (
                        "\n\nIMPORTANT: Your previous response was rejected. "
                        "Please regenerate the complete JSON response and "
                        "correct these issues:\n"
                        f"{last_error}\n"
                        "Follow the required JSON schema and all Hint Level "
                        "and Guardrail rules."
                    )
                    if (
                        isinstance(last_error, OllamaClientError)
                        and "Invalid structured JSON from Ollama" in str(last_error)
                    ):
                        correction += (
                            "\nYour previous JSON was malformed or incomplete. "
                            "Return one complete, concise JSON object matching "
                            "the schema. Do not truncate strings or omit closing "
                            "quotes/braces."
                        )
                        if (
                            requires_debug_sections
                            and "answer_sections" in str(last_error)
                        ):
                            correction += (
                                "\nFor Level 3 debug, answer_sections must "
                                "contain non-empty Vietnamese strings with "
                                "Vietnamese diacritics for "
                                "nguyen_nhan, cach_sua, vi_sao_hieu_qua, "
                                "test_cases, and luu_y must be a string or "
                                "null. The backend formats the headings."
                            )
                    if (
                        isinstance(last_error, OllamaClientError)
                        and "requested workspace files that are not available"
                        in str(last_error)
                    ):
                        correction += (
                            "\nDo not request any workspace file: the request "
                            "contains no available additional paths. Analyze "
                            "the provided code and evidence only. If that is "
                            "insufficient, clearly ask the user to paste the "
                            "runtime traceback; do not claim a dependency file "
                            "is required."
                        )
                    if isinstance(last_error, LLMOutputValidationError) and any(
                        issue_code in str(last_error)
                        for issue_code in (
                            "NEW_INLINE_CODE_DETECTED",
                            "NEW_CODE_BLOCK_DETECTED",
                            "CODE_BLOCK_TOO_LONG",
                        )
                    ):
                        correction += (
                            "\nQUY TẮC ƯU TIÊN CHO LẦN TẠO LẠI LEVEL 1: "
                            "answer tuyệt đối không chứa code block, dấu "
                            "backtick, mã inline, biểu thức hoặc đoạn code "
                            "trích dẫn. Chỉ mô tả bằng văn xuôi tiếng Việt; "
                            "không đưa ví dụ code. Không chép lại câu trả lời "
                            "trước; tạo lại JSON ngắn, đầy đủ và đúng schema."
                        )
                    if (
                        isinstance(last_error, LLMOutputValidationError)
                        and (
                            "MISSING_REQUIRED_SECTIONS" in str(last_error)
                            or "INVALID_SECTION_ORDER" in str(last_error)
                        )
                    ):
                        if requires_debug_sections:
                            correction += (
                                "\nThe backend requires these standalone "
                                "headings in order: "
                                + ", ".join(
                                    f"### {section}"
                                    for section in (
                                        OutputValidator.REQUIRED_DEBUG_SECTIONS
                                    )
                                )
                                + "."
                            )
                        elif required_sections:
                            correction += (
                                f"\nFor {debug_case.hint_level} debug, "
                                "include these bold numbered headings in "
                                "this order:\n"
                                + "\n".join(
                                    f"**{index}. {section}**"
                                    for index, section in enumerate(
                                        required_sections,
                                        start=1,
                                    )
                                )
                            )
                    if (
                        isinstance(last_error, LLMOutputValidationError)
                        and "FILTERED_AVERAGE_SOLUTION_MISMATCH"
                        in str(last_error)
                    ):
                        correction += (
                            "\nThe proposed fix does not address the diagnosed "
                            "filtered-average denominator. Re-read the loop and "
                            "filter condition. The numerator and denominator "
                            "must use the same filtered values. Preserve "
                            "existing empty-input behavior, do not add an "
                            "exception policy, and do not hardcode sample data."
                        )
                    if (
                        isinstance(last_error, LLMOutputValidationError)
                        and "ANSWER_NOT_VIETNAMESE" in str(last_error)
                    ):
                        correction += (
                            "\nThe previous answer was rejected because it "
                            "was not Vietnamese. Rewrite the entire answer in "
                            "natural Vietnamese with Vietnamese diacritics. "
                            "For Level 1, give only a short hint and a guiding "
                            "question; do not state the exact fix."
                        )
                    if (
                        isinstance(last_error, LLMOutputValidationError)
                        and "MISSING_GUIDED_QUESTION" in str(last_error)
                    ):
                        correction += (
                            "\nFor Level 1 debug, end with one specific "
                            "Vietnamese self-check question about the supplied "
                            "code. Give a reasoned hint, but do not state the "
                            "exact correction."
                        )
                    messages[-1]["content"] += (
                        correction
                    )

        except TimeoutError:
            raise