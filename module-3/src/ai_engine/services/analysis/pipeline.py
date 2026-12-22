import asyncio
import ast
import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from ai_engine.schemas.analysis_request import ParsedError
from ai_engine.schemas.analysis_response import (
    ErrorLocation,
    Finding,
    TargetRange,
)
from ai_engine.schemas.code_analysis import (
    CodeDiagnostic,
    CodeFileAnalysis,
    CodeLocation,
)
from ai_engine.schemas.debug_case import DebugCase
from ai_engine.services.analysis.analyzers.ast_symbol_extractor import (
    AstSymbolExtractor,
)
from ai_engine.services.analysis.analyzers.tree_sitter_factory import (
    create_tree_sitter_registry,
)
from ai_engine.services.analysis.business.business_analysis_engine import (
    BusinessAnalysisEngine,
)
from ai_engine.services.analysis.evidence import (
    build_error_evidence,
    calibrate_findings,
    editor_diagnostics_to_code_diagnostics,
)
from ai_engine.services.analysis.error_classifier import (
    classify_findings,
    deduplicate_findings,
)
from ai_engine.services.analysis.project_analysis import (
    analyze_cross_file_imports,
    analyze_related_files,
)
from ai_engine.services.analysis.external.external_environment_analyzer import (
    ExternalEnvironmentAnalyzer,
)
from ai_engine.services.analysis.intent_router import (
    AnalysisIntent,
    normalize_message,
    route_intent,
)
from ai_engine.services.weather import (
    WeatherService,
    WeatherServiceError,
    extract_weather_location,
)
from ai_engine.services.analysis.logic.condition_analyzer import (
    ConditionAnalyzer,
)
from ai_engine.services.analysis.logic.control_flow_analyzer import (
    ControlFlowAnalyzer,
)
from ai_engine.services.analysis.logic.control_structure_analyzer import (
    ControlStructureAnalyzer,
)
from ai_engine.services.analysis.logic.loop_behavior_analyzer import (
    LoopBehaviorAnalyzer,
)
from ai_engine.services.analysis.logic.loop_structure_analyzer import (
    LoopStructureAnalyzer,
)
from ai_engine.services.analysis.python_analyzer import PythonAnalyzer
from ai_engine.services.analysis.semantic.declaration_analyzer import (
    DeclarationAnalyzer,
)
from ai_engine.services.analysis.semantic.reference_scope_resolver import (
    ReferenceScopeResolver,
)
from ai_engine.services.analysis.semantic.references.reference_extractor_factory import (
    ReferenceExtractorFactory,
)
from ai_engine.services.analysis.semantic.scope_analyzer import ScopeAnalyzer
from ai_engine.services.analysis.semantic.semantic_reference_analyzer import (
    SemanticReferenceAnalyzer,
)
from ai_engine.services.analysis.semantic.undefined_symbol_detector import (
    UndefinedSymbolDetector,
)
from ai_engine.services.guardrails.output_validator import OutputValidator
from ai_engine.services.llm.generator import GeneratedAnalysis, LLMGenerator
from ai_engine.services.rag.pipeline import RAGPipeline, RAGPipelineError

logger = logging.getLogger(__name__)

MAX_EVIDENCE_ITEMS = 12


def _social_response(message: str) -> str | None:
    normalized = normalize_message(message)

    responses = {
        "xin chao": "Chào bạn! Hôm nay mình có thể giúp gì cho bạn?",
        "chao": "Chào bạn! Hôm nay mình có thể giúp gì cho bạn?",
        "chao ban": "Chào bạn! Hôm nay mình có thể giúp gì cho bạn?",
        "hello": "Hello bạn! Hôm nay mình có thể giúp gì cho bạn?",
        "hello ban": "Hello bạn! Hôm nay mình có thể giúp gì cho bạn?",
        "hi": "Chào bạn! Hôm nay mình có thể giúp gì cho bạn?",
        "hey": "Chào bạn! Hôm nay mình có thể giúp gì cho bạn?",
        "alo": "Mình đây! Bạn cần mình giúp gì nào?",
        "cam on": "Không có gì nha! Bạn cứ nói điều bạn đang cần, mình sẽ cố gắng hỗ trợ.",
        "cam on ban": "Không có gì nha! Bạn cứ nói điều bạn đang cần, mình sẽ cố gắng hỗ trợ.",
        "ban khoe khong": "Mình vẫn ổn và sẵn sàng hỗ trợ bạn. Còn bạn thì sao?",
        "hom nay the nao": "Mình vẫn ổn, cảm ơn bạn! Hôm nay bạn muốn cùng mình làm gì?",
        "hom nay the nao ban": "Mình vẫn ổn, cảm ơn bạn! Hôm nay bạn muốn cùng mình làm gì?",
        "ban lam duoc gi": (
            "Mình có thể cùng bạn tìm hiểu code, lần theo lỗi, giải thích "
            "cấu trúc project nhiều file hoặc bàn cách triển khai tính năng. "
            "Bạn cứ mô tả điều mình muốn làm theo cách tự nhiên nhé."
        ),
    }
    return responses.get(normalized)


@dataclass(frozen=True)
class StaticAnalysisResult:
    code_analysis: CodeFileAnalysis | None
    evidence: list[str]
    limitations: list[str]


@dataclass(frozen=True)
class AnalysisPipelineResult:
    debug_case: DebugCase
    generated: GeneratedAnalysis
    retrieved_chunks: list[dict[str, Any]]
    findings: list[Finding]
    limitations: list[str]


def _fast_python_syntax_hint(
    debug_case: DebugCase,
) -> AnalysisPipelineResult | None:
    if (
        debug_case.hint_level != "Level 1"
        or debug_case.language.casefold() != "python"
    ):
        return None

    try:
        ast.parse(debug_case.code_context.content)
    except SyntaxError as syntax_error:
        if syntax_error.lineno is None:
            return None

        line = (
            debug_case.code_context.start_line
            + syntax_error.lineno
            - 1
        )
        syntax_diagnostic = next(
            (
                item
                for item in debug_case.raw_diagnostics
                if _is_matching_syntax_diagnostic(item, line)
            ),
            None,
        )
        if syntax_diagnostic is None:
            return None

        diagnostic_message = str(
            syntax_diagnostic.get("message") or syntax_error.msg
        )
        source = str(syntax_diagnostic.get("source") or "Python parser")
        is_missing_colon = (
            "expected ':'" in syntax_error.msg.casefold()
            or "expected ':'" in diagnostic_message.casefold()
        )
        if is_missing_colon:
            source_line = (syntax_error.text or "").strip()
            source_line = html.escape(source_line[:120], quote=False)
            source_line = re.sub(
                r"([\\`*_{}\[\]()#+\-.!|])",
                r"\\\1",
                source_line,
            )
            hint = (
                "Câu lệnh này đang thiếu dấu hai chấm ở cuối để bắt đầu khối lệnh. "
                "Hãy kiểm tra token cuối dòng."
            )
            question = (
                "Dấu câu nào cần ở cuối câu lệnh này trước khi bắt đầu phần thụt lề?"
            )
            next_step = (
                f"Kiểm tra lại dòng {line}, rồi chạy lại để xác nhận Pylance "
                "không còn báo lỗi."
            )
            location = (
                f"Dòng {line}, câu lệnh {source_line}."
                if source_line
                else f"Dòng {line}, tại câu lệnh mở đầu khối."
            )
        else:
            hint = (
                f"{source} xác nhận lỗi cú pháp tại dòng {line}: "
                f"{diagnostic_message}. Hãy kiểm tra token được diagnostic "
                "chỉ ra trước khi xét logic chương trình."
            )
            question = (
                "Diagnostic đang yêu cầu hoặc đánh dấu token nào tại vị trí này?"
            )
            next_step = (
                f"Kiểm tra token quanh dòng {line}, sau đó để Pylance phân tích lại."
            )
            location = f"Dòng {line}, tại tiêu đề câu lệnh."

        parsed_error = ParsedError(
            error_category="SYNTAX",
            error_type=source,
            error_message=diagnostic_message,
            error_line=line,
        )
        code = syntax_diagnostic.get("code")
        finding = Finding(
            category="SYNTAX",
            error_type="SyntaxError",
            error_code=str(code) if code is not None else None,
            error_location=ErrorLocation(
                relative_path=debug_case.code_context.relative_path,
                line=line,
            ),
            root_cause=(
                f"Python parser báo lỗi cú pháp tại dòng {line}: "
                f"{diagnostic_message}"
            ),
            finding_status="CONFIRMED",
            confidence=0.99,
            evidence=[diagnostic_message],
            sources=["editor_diagnostic", "python_parser"],
        )
        fast_case = debug_case.model_copy(
            update={
                "parsed_error": parsed_error,
                "analysis_findings": [finding],
            }
        )
        answer = (
            f"**1. Vị trí cần chú ý**\n"
            f"{location}\n\n"
            f"**2. Gợi ý từ AI**\n{hint}\n\n"
            f"**3. Câu hỏi định hướng**\n{question}\n\n"
            f"**4. Việc bạn nên thử**\n{next_step}"
        )
        answer = LLMGenerator._format_debug_answer(answer, fast_case)
        validation = OutputValidator.validate(
            answer=answer,
            hint_level=debug_case.hint_level,
            original_code=debug_case.code_context.content,
            requires_guided_question=True,
            required_sections=OutputValidator.LEVEL_1_DEBUG_SECTIONS,
        )
        if not validation.is_valid:
            logger.warning(
                "Fast syntax hint failed output validation for request %s: %s",
                debug_case.request_id,
                [issue.code for issue in validation.issues],
            )
            return None

        return AnalysisPipelineResult(
            debug_case=fast_case,
            generated=GeneratedAnalysis(
                answer=answer,
                confidence=0.99,
            ),
            retrieved_chunks=[],
            findings=[finding],
            limitations=[],
        )

    return None


def _is_matching_syntax_diagnostic(
    diagnostic: dict[str, Any],
    line: int,
) -> bool:
    severity = str(diagnostic.get("severity") or "").casefold()
    diagnostic_line = diagnostic.get("line")
    if diagnostic_line is None:
        diagnostic_line = diagnostic.get("start_line")
    if (
        severity != "error"
        or isinstance(diagnostic_line, bool)
        or diagnostic_line != line
    ):
        return False

    diagnostic_text = " ".join(
        str(value or "")
        for value in (
            diagnostic.get("source"),
            diagnostic.get("code"),
            diagnostic.get("message"),
        )
    ).casefold()
    return any(
        marker in diagnostic_text
        for marker in (
            "syntax",
            "parse error",
            "expected ':'",
            'expected ":"',
            "unexpected token",
        )
    )


def _guards_len_division_for_empty_input(
    function: ast.FunctionDef,
    division: ast.BinOp,
    parameter: str,
) -> bool:
    def is_non_empty_test(test: ast.expr) -> bool:
        if not isinstance(test, ast.Compare) or len(test.ops) != 1:
            return False
        if not isinstance(test.left, ast.Call):
            return False
        if (
            not isinstance(test.left.func, ast.Name)
            or test.left.func.id != "len"
            or len(test.left.args) != 1
            or not isinstance(test.left.args[0], ast.Name)
            or test.left.args[0].id != parameter
        ):
            return False
        if len(test.comparators) != 1:
            return False
        comparator = test.comparators[0]
        if not isinstance(comparator, ast.Constant) or comparator.value != 0:
            return False
        return isinstance(test.ops[0], (ast.Gt, ast.NotEq))

    for branch in ast.walk(function):
        if not isinstance(branch, (ast.If, ast.IfExp)):
            continue
        if not is_non_empty_test(branch.test):
            continue
        bodies = branch.body if isinstance(branch.body, list) else [branch.body]
        if any(
            node is division
            for body in bodies
            for node in ast.walk(body)
        ):
            return True
    return False


def _fast_zero_division_analysis(
    debug_case: DebugCase,
) -> GeneratedAnalysis | None:
    if debug_case.language.lower() != "python":
        return None

    try:
        tree = ast.parse(debug_case.code_context.content)
    except SyntaxError:
        return None

    error = debug_case.parsed_error
    has_runtime_error = bool(
        error and error.error_type == "ZeroDivisionError"
    )
    empty_lists = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.List)
        and not node.value.elts
        for target in node.targets
        if isinstance(target, ast.Name)
    }

    for function in (
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    ):
        parameters = {
            argument.arg
            for argument in (
                *function.args.posonlyargs,
                *function.args.args,
                *function.args.kwonlyargs,
            )
        }
        average_division = next(
            (
                division
                for division in ast.walk(function)
                if isinstance(division, ast.BinOp)
                and isinstance(division.op, ast.Div)
                and isinstance(division.right, ast.Call)
                and isinstance(division.right.func, ast.Name)
                and division.right.func.id == "len"
                and len(division.right.args) == 1
                and isinstance(division.right.args[0], ast.Name)
                and division.right.args[0].id in parameters
            ),
            None,
        )
        if average_division is None:
            continue

        average_parameter = average_division.right.args[0].id
        if _guards_len_division_for_empty_input(
            function,
            average_division,
            average_parameter,
        ):
            continue

        runtime_matches = has_runtime_error
        if runtime_matches and error and error.error_line is not None:
            relative_error_line = (
                error.error_line - debug_case.code_context.start_line + 1
            )
            runtime_matches = average_division.lineno == relative_error_line

        calls_with_empty_input = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == function.name
            and any(
                isinstance(argument, ast.Name)
                and argument.id in empty_lists
                for argument in node.args
            )
            for node in ast.walk(tree)
        )
        error_type = error.error_type if error else None
        static_matches = (
            not has_runtime_error
            and error_type in {None, "LOGIC_OR_MANUAL", "UNKNOWN"}
            and calls_with_empty_input
        )
        if not runtime_matches and not static_matches:
            continue

        if debug_case.hint_level == "Level 1":
            return GeneratedAnalysis(
                answer=(
                    f"Trung bình không xác định khi {average_parameter} rỗng. "
                    "Hãy cân nhắc cách hàm nên xử lý trường hợp này trước phép chia."
                ),
                confidence=0.99,
            )

        if debug_case.hint_level == "Level 2":
            return GeneratedAnalysis(
                answer=(
                    "### Lỗi và vị trí\n"
                    f"Traceback chỉ tới phép chia trong hàm "
                    f"`{function.name}`; lỗi xảy ra khi mẫu số là 0.\n\n"
                    "### Diễn tiến\n"
                    f"Lời gọi truyền danh sách rỗng nên độ dài của "
                    f"`{average_parameter}` bằng 0. Vòng lặp không có phần tử "
                    "để cộng, tổng vẫn bằng 0, rồi phép tính trung bình chia "
                    "cho độ dài bằng 0.\n\n"
                    "### Nguyên nhân gốc\n"
                    "Hàm không xác định chính sách cho đầu vào rỗng trước "
                    "khi chia. Ngoài ra, vòng lặp bắt đầu từ chỉ số 1 nên "
                    "nếu danh sách có dữ liệu thì phần tử đầu tiên cũng bị bỏ qua.\n\n"
                    "### Cách tự kiểm tra\n"
                    "Đặt breakpoint ngay trước phép chia và kiểm tra độ dài "
                    "danh sách cùng giá trị tổng. Thử riêng danh sách rỗng, "
                    "một phần tử và nhiều phần tử để xác nhận cả trường hợp "
                    "biên lẫn việc cộng phần tử đầu tiên."
                ),
                confidence=0.99,
            )

        if debug_case.hint_level == "Level 3":
            return None

        lines = debug_case.code_context.content.splitlines()
        body = function.body
        insertion_line = body[0].lineno - 1
        if (
            isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            insertion_line = body[0].end_lineno

        existing_indent = re.match(
            r"[ \t]*",
            lines[insertion_line] if insertion_line < len(lines) else "",
        )
        body_indent = existing_indent.group(0) if existing_indent else "    "
        indent_unit = "\t" if "\t" in body_indent else "    "
        guard = [
            f"{body_indent}if not {average_parameter}:",
            f'{body_indent}{indent_unit}raise ValueError("Danh sách không được để trống")',
        ]
        lines[insertion_line:insertion_line] = guard
        suggested_code = "\n".join(lines)

        loop_pattern = re.compile(
            rf"range\s*\(\s*1\s*,\s*len\s*\(\s*{re.escape(average_parameter)}\s*\)\s*\)"
        )
        suggested_code = loop_pattern.sub(
            f"range(len({average_parameter}))",
            suggested_code,
            count=1,
        )

        return GeneratedAnalysis(
            answer=(
                "### Nguyên nhân\n"
                f"Khi `{average_parameter}` rỗng, độ dài bằng 0; phép chia "
                "tổng cho độ dài vì thế gây ZeroDivisionError. Vòng lặp hiện "
                "cũng bắt đầu từ chỉ số 1 nên bỏ sót phần tử đầu tiên.\n\n"
                "### Cách sửa\n"
                "Bản sửa kiểm tra đầu vào và báo ValueError nếu danh sách "
                "rỗng; đồng thời bắt đầu vòng lặp từ chỉ số 0.\n\n"
                "### Vì sao hiệu quả\n"
                "Đầu vào không hợp lệ được xử lý trước phép chia, còn danh "
                "sách hợp lệ được cộng đủ mọi phần tử trước khi tính trung bình."
            ),
            confidence=0.99,
            suggested_code=suggested_code,
            target_range=(
                TargetRange(
                    relative_path=debug_case.code_context.relative_path,
                    start_line=debug_case.code_context.start_line,
                    end_line=debug_case.code_context.end_line,
                )
                if debug_case.code_context.relative_path
                else None
            ),
        )

    return None


def _fast_parameter_zero_division_analysis(
    debug_case: DebugCase,
) -> GeneratedAnalysis | None:
    if (
        debug_case.language.lower() != "python"
        or debug_case.hint_level == "Level 3"
    ):
        return None

    error = debug_case.parsed_error
    if not error or error.error_type != "ZeroDivisionError":
        return None

    try:
        tree = ast.parse(debug_case.code_context.content)
    except SyntaxError:
        return None

    source_lines = debug_case.code_context.content.splitlines()
    relative_error_line = (
        error.error_line - debug_case.code_context.start_line + 1
        if error.error_line is not None
        else None
    )

    for function in (
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    ):
        parameters = [
            *function.args.posonlyargs,
            *function.args.args,
            *function.args.kwonlyargs,
        ]
        if not parameters:
            continue

        for division in (
            node
            for node in ast.walk(function)
            if isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Div)
            and isinstance(node.right, ast.Name)
        ):
            divisor = division.right.id
            if divisor not in {parameter.arg for parameter in parameters}:
                continue
            if (
                relative_error_line is not None
                and division.lineno != relative_error_line
            ):
                continue

            calls_with_zero_divisor = []
            divisor_index = next(
                index
                for index, parameter in enumerate(parameters)
                if parameter.arg == divisor
            )
            for call in (
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == function.name
            ):
                positional_zero = (
                    len(call.args) > divisor_index
                    and isinstance(call.args[divisor_index], ast.Constant)
                    and call.args[divisor_index].value == 0
                )
                keyword_zero = any(
                    keyword.arg == divisor
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value == 0
                    for keyword in call.keywords
                )
                if positional_zero or keyword_zero:
                    calls_with_zero_divisor.append(call)

            if not calls_with_zero_divisor:
                continue

            if any(
                isinstance(node, ast.If)
                and isinstance(node.test, ast.Compare)
                and isinstance(node.test.left, ast.Name)
                and node.test.left.id == divisor
                for node in ast.walk(function)
            ):
                continue

            call = calls_with_zero_divisor[0]
            call_line = call.lineno + debug_case.code_context.start_line - 1
            division_line = (
                division.lineno + debug_case.code_context.start_line - 1
            )

            if debug_case.hint_level == "Level 1":
                return GeneratedAnalysis(
                    answer=(
                        f"Lời gọi hàm truyền mẫu số bằng 0 tại dòng "
                        f"{call_line}. Hãy lần theo giá trị của mẫu số từ "
                        "lời gọi hàm đến phép chia."
                    ),
                    confidence=0.99,
                )

            numerator = (
                ast.unparse(division.left)
                if hasattr(ast, "unparse")
                else "tử số"
            )
            if debug_case.hint_level == "Level 2":
                return GeneratedAnalysis(
                    answer=(
                        "### Lỗi và vị trí\n"
                        f"Traceback xác nhận ZeroDivisionError tại dòng "
                        f"{division_line}, trong hàm `{function.name}`. "
                        f"Lời gọi ở dòng {call_line} truyền giá trị 0 cho "
                        f"tham số `{divisor}`.\n\n"
                        "### Diễn tiến giá trị\n"
                        f"Hàm nhận `{numerator}` làm tử số và `{divisor}=0` "
                        "làm mẫu số. Khi Python tính phép chia, lỗi phát sinh "
                        "ngay tại dòng trong traceback nên hàm không trả về "
                        "kết quả và các lệnh sau lời gọi không chạy.\n\n"
                        "### Nguyên nhân gốc\n"
                        f"Hàm `{function.name}` chưa kiểm tra mẫu số trước "
                        f"khi chia; nguyên nhân trực tiếp là lời gọi cung cấp "
                        f"`{divisor}=0`, không phải lỗi cú pháp.\n\n"
                        "### Cách tự kiểm tra\n"
                        f"Đặt breakpoint tại dòng {call_line} và dòng "
                        f"{division_line}, rồi quan sát `{divisor}` trước "
                        "phép chia. Thử riêng mẫu số bằng 0 và khác 0 để "
                        "xác nhận trường hợp nào gây lỗi."
                    ),
                    confidence=0.99,
                )

            line_index = division.lineno - 1
            indent_match = re.match(
                r"[ \t]*",
                source_lines[line_index] if line_index < len(source_lines) else "",
            )
            indent = indent_match.group(0) if indent_match else "    "
            unit = "\t" if "\t" in indent else "    "
            source_lines[line_index:line_index] = [
                f"{indent}if {divisor} == 0:",
                f'{indent}{unit}raise ValueError("Mẫu số không được bằng 0")',
            ]
            suggested_code = "\n".join(source_lines)

            return GeneratedAnalysis(
                answer=(
                    "### Nguyên nhân\n"
                    f"Tại dòng {call_line}, hàm nhận `{divisor}=0`; khi "
                    f"đến dòng {division_line}, phép chia cho 0 gây "
                    "ZeroDivisionError.\n\n"
                    "### Cách sửa\n"
                    f"Kiểm tra `{divisor}` trước phép chia và báo ValueError "
                    "nếu mẫu số bằng 0; phần code đề xuất giữ nguyên lời gọi "
                    "đầu vào và các trường hợp mẫu số hợp lệ.\n\n"
                    "### Vì sao hiệu quả\n"
                    "Kiểm tra chạy trước phép chia nên lỗi được chuyển thành "
                    "thông báo đầu vào rõ ràng. Khi mẫu số khác 0, phép tính "
                    "ban đầu vẫn được thực hiện."
                ),
                confidence=0.99,
                suggested_code=suggested_code,
                target_range=(
                    TargetRange(
                        relative_path=debug_case.code_context.relative_path,
                        start_line=debug_case.code_context.start_line,
                        end_line=debug_case.code_context.end_line,
                    )
                    if debug_case.code_context.relative_path
                    else None
                ),
            )

    return None


def _location_text(location: CodeLocation | None) -> str:
    if location is None:
        return "unknown location"
    if location.start_line == location.end_line:
        return f"line {location.start_line}"
    return f"lines {location.start_line}-{location.end_line}"


def _append_diagnostics(
    existing: list[CodeDiagnostic],
    new_items: list[CodeDiagnostic],
) -> list[CodeDiagnostic]:
    result = list(existing)
    seen = {
        (
            item.code,
            item.message,
            item.location.start_line if item.location else None,
            item.location.end_line if item.location else None,
        )
        for item in existing
    }

    for item in new_items:
        key = (
            item.code,
            item.message,
            item.location.start_line if item.location else None,
            item.location.end_line if item.location else None,
        )
        if key not in seen:
            result.append(item)
            seen.add(key)

    return result


def _external_evidence(result: Any) -> list[str]:
    summaries = []
    for category, analysis in zip(
        ("external API/library", "file I/O", "network I/O", "database", "environment"),
        result.results,
    ):
        entries = []
        for field_name, values in vars(analysis).items():
            if not isinstance(values, list):
                continue
            for item in values[:MAX_EVIDENCE_ITEMS]:
                details = []
                for name in (
                    "operation",
                    "api",
                    "library",
                    "dependency",
                    "name",
                    "key",
                    "path",
                    "description",
                ):
                    value = getattr(item, name, None)
                    if value is not None and str(value).strip():
                        details.append(f"{name}={str(value)[:160]}")
                location = getattr(item, "location", None)
                details.append(_location_text(location))
                entries.append(", ".join(details) or field_name)

        if entries:
            summaries.extend(
                f"{category}: {entry}" for entry in entries[:MAX_EVIDENCE_ITEMS]
            )
        else:
            summaries.append(f"{category}: no patterns detected.")

    return summaries


def run_static_analysis(
    language: str,
    code: str,
    relative_path: str | None,
    line_offset: int,
    raw_diagnostics: list[dict[str, Any]],
) -> StaticAnalysisResult:
    """Run available static analyzers and normalize findings for the LLM."""

    normalized_language = language.strip().lower()
    limitations: list[str] = []
    evidence: list[str] = []

    if normalized_language not in {"python", "java", "cpp", "javascript"}:
        return StaticAnalysisResult(
            code_analysis=None,
            evidence=[],
            limitations=[
                f"Static analysis is unavailable for language '{language}'."
            ],
        )

    try:
        registry = create_tree_sitter_registry()
        analysis = registry.analyze(
            normalized_language,
            code,
            relative_path,
            line_offset,
        )
    except Exception as exc:
        logger.error(
            "Syntax analysis failed for language %s (%s)",
            normalized_language,
            type(exc).__name__,
        )
        return StaticAnalysisResult(
            code_analysis=None,
            evidence=[],
            limitations=[
                f"Syntax analysis failed ({type(exc).__name__}); "
                "other diagnosis stages will continue."
            ],
        )

    if normalized_language == "python":
        try:
            python_analysis = PythonAnalyzer().analyze(
                code,
                relative_path,
                line_offset,
            )
            analysis = python_analysis.model_copy(
                update={
                    "diagnostics": _append_diagnostics(
                        python_analysis.diagnostics,
                        analysis.diagnostics,
                    ),
                    "analysis_limitations": list(dict.fromkeys(
                        [
                            *python_analysis.analysis_limitations,
                            *analysis.analysis_limitations,
                        ]
                    )),
                }
            )
        except Exception as exc:
            logger.error(
                "Python-specific analysis failed (%s)",
                type(exc).__name__,
            )
            limitations.append(
                "Python-specific checks failed "
                f"({type(exc).__name__}); syntax analysis is still available."
            )
    else:
        limitations.append(
            f"Chưa có bộ phân tích AST chuyên biệt cho '{normalized_language}'; "
            "Tree-sitter hiện cung cấp phân tích cú pháp."
        )

    if analysis.status == "success":
        try:
            _run_semantic_analysis(
                normalized_language,
                code,
                relative_path,
                line_offset,
                analysis,
                evidence,
            )
        except Exception as exc:
            logger.error(
                "Semantic analysis failed for language %s (%s)",
                normalized_language,
                type(exc).__name__,
            )
            limitations.append(
                f"Semantic analysis failed ({type(exc).__name__})."
            )

        try:
            _run_logic_analysis(
                normalized_language,
                code,
                relative_path,
                line_offset,
                evidence,
            )
        except Exception as exc:
            logger.error(
                "Logic analysis failed for language %s (%s)",
                normalized_language,
                type(exc).__name__,
            )
            limitations.append(
                f"Logic analysis failed ({type(exc).__name__})."
            )

        try:
            _run_business_analysis(
                normalized_language,
                code,
                relative_path,
                line_offset,
                evidence,
            )
        except Exception as exc:
            logger.error(
                "Business analysis failed for language %s (%s)",
                normalized_language,
                type(exc).__name__,
            )
            limitations.append(
                f"Business-logic analysis failed ({type(exc).__name__})."
            )

        try:
            external = ExternalEnvironmentAnalyzer(
                normalized_language
            ).analyze(
                code,
                relative_path=relative_path,
                line_offset=line_offset,
            )
            evidence.extend(_external_evidence(external))
        except Exception as exc:
            logger.error(
                "External-environment analysis failed for language %s (%s)",
                normalized_language,
                type(exc).__name__,
            )
            limitations.append(
                "External-environment analysis failed "
                f"({type(exc).__name__})."
            )

    analysis = analysis.model_copy(
        update={
            "diagnostics": _append_diagnostics(
                analysis.diagnostics,
                editor_diagnostics_to_code_diagnostics(
                    raw_diagnostics,
                    relative_path,
                ),
            ),
            "analysis_limitations": list(dict.fromkeys(
                [*analysis.analysis_limitations, *limitations]
            )),
        }
    )
    return StaticAnalysisResult(
        code_analysis=analysis,
        evidence=evidence[:MAX_EVIDENCE_ITEMS * 5],
        limitations=limitations,
    )


def _run_semantic_analysis(
    language: str,
    code: str,
    relative_path: str | None,
    line_offset: int,
    analysis: CodeFileAnalysis,
    evidence: list[str],
) -> None:
    from tree_sitter_language_pack import Pack

    source = code.encode("utf-8")
    tree = Pack.default().parser(language).parse(source)
    extracted_symbols = AstSymbolExtractor().extract(
        root_node=tree.root_node,
        source=source,
        language=language,
        relative_path=relative_path,
        line_offset=line_offset,
    )
    symbols = list(analysis.symbols)
    existing_symbol_keys = {
        (
            symbol.name,
            symbol.kind,
            symbol.qualified_name,
            symbol.location.start_line if symbol.location else None,
            symbol.location.start_column if symbol.location else None,
        )
        for symbol in symbols
    }
    for symbol in extracted_symbols:
        key = (
            symbol.name,
            symbol.kind,
            symbol.qualified_name,
            symbol.location.start_line if symbol.location else None,
            symbol.location.start_column if symbol.location else None,
        )
        if key not in existing_symbol_keys:
            symbols.append(symbol)
            existing_symbol_keys.add(key)

    analysis.symbols = symbols
    scope_analyzer = ScopeAnalyzer()
    semantic = SemanticReferenceAnalyzer(
        reference_extractor=ReferenceExtractorFactory.create(language),
        scope_analyzer=scope_analyzer,
        scope_resolver=ReferenceScopeResolver(scope_analyzer),
        undefined_symbol_detector=UndefinedSymbolDetector(scope_analyzer),
    ).analyze(
        source=code,
        symbols=symbols,
        relative_path=relative_path,
        line_offset=line_offset,
    )
    declarations = DeclarationAnalyzer().analyze(symbols)

    diagnostics = _append_diagnostics(
        semantic.diagnostics,
        declarations.shadowing_diagnostics,
    )
    evidence.append(
        "Semantic analysis: "
        f"{semantic.total_references} references, "
        f"{semantic.undefined_count} unresolved, "
        f"{declarations.shadowing_count} shadowing warning(s)."
    )
    for diagnostic in diagnostics[:MAX_EVIDENCE_ITEMS]:
        evidence.append(
            f"Semantic finding [{diagnostic.severity}] "
            f"{_location_text(diagnostic.location)}: {diagnostic.message}"
        )


def _run_logic_analysis(
    language: str,
    code: str,
    relative_path: str | None,
    line_offset: int,
    evidence: list[str],
) -> None:
    conditions = ConditionAnalyzer().analyze(
        code, language, relative_path, line_offset
    )
    structures = ControlStructureAnalyzer().analyze(
        code, language, relative_path, line_offset
    )
    control_flow = ControlFlowAnalyzer().analyze(
        code, language, relative_path, line_offset
    )
    loops = LoopStructureAnalyzer().analyze(
        code, language, relative_path, line_offset
    )
    loop_behavior = LoopBehaviorAnalyzer().analyze(loops)

    evidence.append(
        "Logic analysis: "
        f"{len(conditions.conditions)} condition(s), "
        f"{len(structures.structures)} control structure(s), "
        f"{len(control_flow.graphs)} function control-flow graph(s), "
        f"{len(loops.loops)} loop(s)."
    )

    for node in control_flow.unreachable_nodes[:MAX_EVIDENCE_ITEMS]:
        evidence.append(
            "Control-flow analysis: unreachable code at "
            f"{_location_text(node.location)}."
        )

    for behavior in loop_behavior.behaviors[:MAX_EVIDENCE_ITEMS]:
        evidence.append(
            f"Loop finding [{behavior.severity.value}] "
            f"{_location_text(behavior.location)}: {behavior.message}"
        )

def _run_business_analysis(
    language: str,
    code: str,
    relative_path: str | None,
    line_offset: int,
    evidence: list[str],
) -> None:
    result = BusinessAnalysisEngine(language).analyze(
        code,
        relative_path=relative_path,
        line_offset=line_offset,
    )
    issues = result.logic_issue_detection.issues
    evidence.append(
        "Business analysis: "
        f"{result.total_entities} entity(ies), "
        f"{result.total_rules} rule(s), "
        f"{result.total_workflows} workflow(s), "
        f"{len(issues)} potential issue(s)."
    )

    for issue in issues[:MAX_EVIDENCE_ITEMS]:
        evidence.append(
            f"Business finding [{issue.severity}] "
            f"{_location_text(issue.location)}: {issue.title}. "
            f"{issue.description} Evidence: {'; '.join(issue.evidence[:3])}"
        )

class AnalysisPipeline:
    """Coordinate static analysis, optional RAG, LLM generation, and validation."""

    def __init__(
        self,
        rag_pipeline: RAGPipeline,
        generator: LLMGenerator,
        static_analysis_runner: Callable[..., StaticAnalysisResult] = (
            run_static_analysis
        ),
        weather_service: WeatherService | None = None,
    ) -> None:
        self.rag_pipeline = rag_pipeline
        self.generator = generator
        self.static_analysis_runner = static_analysis_runner
        self.weather_service = weather_service or WeatherService()

    async def analyze(self, debug_case: DebugCase) -> AnalysisPipelineResult:
        intent = route_intent(debug_case)
        if intent == AnalysisIntent.DATE_TIME:
            return self._date_time_response(debug_case)
        if intent == AnalysisIntent.WEATHER:
            return await self._weather_response(debug_case)
        social_answer = _social_response(debug_case.user_message)
        if social_answer is not None:
            return AnalysisPipelineResult(
                debug_case=debug_case,
                generated=GeneratedAnalysis(
                    answer=social_answer,
                    confidence=1.0,
                ),
                retrieved_chunks=[],
                findings=[],
                limitations=[],
            )
        if intent != AnalysisIntent.DEBUG:
            return await self._analyze_without_static_findings(
                debug_case,
                intent,
            )
        return await self._analyze(debug_case)

    @staticmethod
    def _date_time_response(
        debug_case: DebugCase,
    ) -> AnalysisPipelineResult:
        now = datetime.now().astimezone()
        weekdays = (
            "Thứ Hai",
            "Thứ Ba",
            "Thứ Tư",
            "Thứ Năm",
            "Thứ Sáu",
            "Thứ Bảy",
            "Chủ Nhật",
        )
        return AnalysisPipelineResult(
            debug_case=debug_case,
            generated=GeneratedAnalysis(
                answer=(
                    f"Hôm nay là {weekdays[now.weekday()]}, "
                    f"ngày {now:%d/%m/%Y}."
                ),
                confidence=1.0,
            ),
            retrieved_chunks=[],
            findings=[],
            limitations=[],
        )

    async def _weather_response(
        self,
        debug_case: DebugCase,
    ) -> AnalysisPipelineResult:
        location = extract_weather_location(debug_case.user_message)
        if location is None:
            answer = "Bạn muốn xem thời tiết ở thành phố hoặc khu vực nào?"
            confidence = 1.0
            limitations = []
        else:
            try:
                answer = await self.weather_service.current_weather(location)
                confidence = 1.0
                limitations = []
            except WeatherServiceError as exc:
                logger.warning(
                    "Weather lookup failed for request %s (%s)",
                    debug_case.request_id,
                    type(exc).__name__,
                )
                answer = (
                    "Mình chưa lấy được dữ liệu thời tiết hiện tại. "
                    f"{exc}"
                )
                confidence = None
                limitations = [str(exc)]

        return AnalysisPipelineResult(
            debug_case=debug_case,
            generated=GeneratedAnalysis(
                answer=answer,
                confidence=confidence,
            ),
            retrieved_chunks=[],
            findings=[],
            limitations=limitations,
        )

    async def _analyze_without_static_findings(
        self,
        debug_case: DebugCase,
        intent: AnalysisIntent,
    ) -> AnalysisPipelineResult:
        retrieved_chunks: list[dict[str, Any]] = []
        retrieved_context = ""
        limitations: list[str] = []
        if (
            debug_case.use_user_docs
            and intent
            in {
                AnalysisIntent.CODE_QUESTION,
                AnalysisIntent.FEATURE_REQUEST,
                AnalysisIntent.PROJECT_QUESTION,
            }
        ):
            try:
                retrieved_chunks = await self.rag_pipeline.retrieve_context(
                    session_id=str(debug_case.session_id),
                    query=debug_case.user_message,
                    top_k=5,
                )
                retrieved_context = _format_retrieved_context(retrieved_chunks)
            except RAGPipelineError:
                logger.warning(
                    "RAG retrieval failed for request %s; continuing without RAG",
                    debug_case.request_id,
                )
                limitations.append(
                    "Không thể truy xuất tài liệu tham khảo. "
                    "Câu trả lời sẽ tiếp tục không có ngữ cảnh RAG."
                )
        generated = await self.generator.generate(
            debug_case=debug_case,
            retrieved_context=retrieved_context or None,
        )
        return AnalysisPipelineResult(
            debug_case=debug_case,
            generated=generated,
            retrieved_chunks=retrieved_chunks,
            findings=[],
            limitations=[
                *limitations,
                *generated.analysis_limitations,
            ],
        )

    async def _analyze(self, debug_case: DebugCase) -> AnalysisPipelineResult:
        fast_syntax_result = _fast_python_syntax_hint(debug_case)
        if fast_syntax_result is not None:
            return fast_syntax_result

        try:
            static_result = await asyncio.to_thread(
                self.static_analysis_runner,
                debug_case.language,
                debug_case.code_context.content,
                debug_case.code_context.relative_path,
                debug_case.code_context.start_line,
                debug_case.raw_diagnostics,
            )
        except Exception as exc:
            logger.error(
                "Static analysis failed for request %s (%s)",
                debug_case.request_id,
                type(exc).__name__,
            )
            static_result = StaticAnalysisResult(
                code_analysis=None,
                evidence=[],
                limitations=[
                    "Không thể phân tích tĩnh đoạn mã. "
                    f"Phân tích sẽ tiếp tục ({type(exc).__name__})."
                ],
            )
        related_result = await asyncio.to_thread(
            analyze_related_files,
            debug_case.project_files,
            debug_case.code_context.relative_path,
            self.static_analysis_runner,
        )
        analyzed_files = [
            *(
                [static_result.code_analysis]
                if static_result.code_analysis is not None
                else []
            ),
            *related_result.analyses,
        ]
        (
            related_result.dependencies,
            related_result.findings,
        ) = analyze_cross_file_imports(analyzed_files)
        limitations = list(
            dict.fromkeys(
                [
                    *static_result.limitations,
                    *related_result.limitations,
                    *(
                        static_result.code_analysis.analysis_limitations
                        if static_result.code_analysis is not None
                        else []
                    ),
                ]
            )
        )
        debug_case = debug_case.model_copy(
            update={
                "code_analysis": static_result.code_analysis,
                "related_code_analysis": related_result.analyses,
                "cross_file_dependencies": related_result.dependencies,
                "analysis_context": [
                    *static_result.evidence,
                    *related_result.evidence,
                    *related_result.dependencies,
                ],
            }
        )
        preliminary_findings = deduplicate_findings(
            [
                *classify_findings(debug_case),
                *related_result.findings,
            ]
        )
        debug_case = debug_case.model_copy(
            update={"analysis_findings": preliminary_findings}
        )

        retrieved_chunks: list[dict[str, Any]] = []
        retrieved_context = ""
        if debug_case.use_user_docs:
            try:
                retrieved_chunks = await self.rag_pipeline.retrieve_context(
                    session_id=str(debug_case.session_id),
                    query=_build_retrieval_query(debug_case),
                    top_k=5,
                )
                retrieved_context = _format_retrieved_context(retrieved_chunks)
            except RAGPipelineError:
                logger.warning(
                    "RAG retrieval failed for request %s; continuing without RAG",
                    debug_case.request_id,
                )
                limitations.append(
                    "Không thể truy xuất tài liệu tham khảo. "
                    "Phân tích sẽ tiếp tục không có ngữ cảnh RAG."
                )

        generated = _fast_zero_division_analysis(debug_case)
        if generated is None:
            generated = _fast_parameter_zero_division_analysis(debug_case)
        if generated is None:
            generated = await self.generator.generate(
                debug_case=debug_case,
                retrieved_context=retrieved_context or None,
            )
        findings, calibration_notes = calibrate_findings(
            preliminary_findings,
            build_error_evidence(debug_case),
            has_document_evidence=bool(retrieved_chunks),
        )

        return AnalysisPipelineResult(
            debug_case=debug_case,
            generated=generated,
            retrieved_chunks=retrieved_chunks,
            findings=findings,
            limitations=[
                *limitations,
                *generated.analysis_limitations,
                *calibration_notes,
            ],
        )




def _build_retrieval_query(debug_case: DebugCase) -> str:
    parts = [
        debug_case.user_message,
        f"Programming language: {debug_case.language}",
        debug_case.code_context.content,
    ]
    error = debug_case.parsed_error
    if error:
        extra = error.model_extra or {}
        parts.extend(
            [
                error.error_category or "",
                error.error_type or "",
                error.error_message or str(extra.get("message") or ""),
            ]
        )
    return "\n".join(part for part in parts if part.strip())


def _format_retrieved_context(chunks: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        f"[Reference {index}]\n"
        f"Document: {chunk.get('source_name', 'Unknown')}\n"
        f"Content:\n{chunk.get('content', '')}"
        for index, chunk in enumerate(chunks, start=1)
    )


def build_references(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    references = []
    seen = set()
    for chunk in chunks:
        snippet = _make_snippet(chunk.get("content") or "")
        key = (chunk.get("document_id"), snippet)
        if not snippet or key in seen:
            continue
        seen.add(key)
        references.append(
            {
                "document_id": chunk.get("document_id"),
                "title": chunk.get("source_name") or "Retrieved document",
                "source": chunk.get("source_name") or "unknown",
                "programming_language": "plaintext",
                "snippet": snippet,
            }
        )
    return references


def _make_snippet(content: str, limit: int = 500) -> str:
    text = content.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    boundary = max(cut.rfind(" "), cut.rfind("\n"))
    if boundary > limit * 0.6:
        cut = cut[:boundary]
    return cut.rstrip() + "…"
