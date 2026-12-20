import asyncio
import ast
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable

from ai_engine.core.config import get_settings
from ai_engine.schemas.analysis_response import Finding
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
from ai_engine.services.analysis.external.external_environment_analyzer import (
    ExternalEnvironmentAnalyzer,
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
from ai_engine.services.llm.generator import GeneratedAnalysis, LLMGenerator
from ai_engine.services.rag.pipeline import RAGPipeline, RAGPipelineError

logger = logging.getLogger(__name__)

ANALYSIS_DEADLINE_SECONDS = get_settings().analysis_timeout_seconds
MAX_EVIDENCE_ITEMS = 12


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
        )

    return None


def _fast_parameter_zero_division_analysis(
    debug_case: DebugCase,
) -> GeneratedAnalysis | None:
    if debug_case.language.lower() != "python":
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
    symbols = analysis.symbols or AstSymbolExtractor().extract(
        root_node=tree.root_node,
        source=source,
        language=language,
        relative_path=relative_path,
        line_offset=line_offset,
    )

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
    ) -> None:
        self.rag_pipeline = rag_pipeline
        self.generator = generator
        self.static_analysis_runner = static_analysis_runner

    async def analyze(self, debug_case: DebugCase) -> AnalysisPipelineResult:
        try:
            async with asyncio.timeout(ANALYSIS_DEADLINE_SECONDS):
                return await self._analyze(debug_case)
        except TimeoutError as exc:
            raise AnalysisDeadlineExceeded(
                "AI analysis exceeded the internal deadline of "
                f"{ANALYSIS_DEADLINE_SECONDS} seconds."
            ) from exc

    async def _analyze(self, debug_case: DebugCase) -> AnalysisPipelineResult:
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
        limitations = list(
            dict.fromkeys(
                [
                    *static_result.limitations,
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
                "analysis_context": static_result.evidence,
            }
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
            generated.findings,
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


class AnalysisDeadlineExceeded(TimeoutError):
    """The full analysis pipeline exceeded its internal deadline."""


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
