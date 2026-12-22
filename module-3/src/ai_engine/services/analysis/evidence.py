import re
from dataclasses import dataclass, field
from typing import Any

from ai_engine.schemas.analysis_response import Finding
from ai_engine.schemas.code_analysis import CodeDiagnostic, CodeLocation
from ai_engine.schemas.debug_case import DebugCase

FRAME_RE = re.compile(
    r'File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<function>\S+))?'
)
EXCEPTION_RE = re.compile(
    r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception))(?::\s*(?P<message>.*))?$"
)
SEVERITIES = {"error": "error", "0": "error", "warning": "warning", "1": "warning"}

# Một kết luận được coi là "có căn cứ" nếu nằm trong khoảng này quanh dòng lỗi.
PROXIMITY = 2
MAX_EDITOR_ERRORS_SHOWN = 5


@dataclass(frozen=True)
class EditorDiagnostic:
    line: int | None
    severity: str  # "error" | "warning" | "info"
    message: str
    code: str | None = None


@dataclass
class ErrorEvidence:
    error_type: str | None = None
    error_message: str | None = None
    error_line: int | None = None  # dòng Backend (Error Parser) báo
    exception_type: str | None = None  # ngoại lệ cuối cùng trong terminal_log
    traceback_line: int | None = None  # frame trong chính tệp này, sâu nhất
    editor_diagnostics: list[EditorDiagnostic] = field(default_factory=list)
    static_findings: list[tuple[str, int, int]] = field(default_factory=list)
    parser_lines: list[int] = field(default_factory=list)
    function_ranges: list[tuple[int, int]] = field(default_factory=list)
    has_execution_trace: bool = False

    @property
    def reported_line(self) -> int | None:
        if self.error_line is not None:
            return self.error_line
        return self.traceback_line

    @property
    def editor_error_lines(self) -> list[int]:
        return sorted(
            {d.line for d in self.editor_diagnostics
             if d.severity == "error" and d.line is not None}
        )

    @property
    def hard_lines(self) -> set[int]:
        """Dòng có bằng chứng cứng: lỗi được báo, traceback, trình soạn thảo, parser."""
        lines = {
            self.error_line, self.traceback_line,
            *self.editor_error_lines, *self.parser_lines,
        }
        return {n for n in lines if n is not None}

    def supports(self, line: int) -> bool:
        """`line` có nằm gần, hoặc cùng hàm với, một dòng có bằng chứng cứng không."""
        for hard in self.hard_lines:
            if abs(hard - line) <= PROXIMITY:
                return True
            for start, end in self.function_ranges:
                if start <= line <= end and start <= hard <= end:
                    return True
        return False

    def agreeing_sources(self) -> list[str]:
        line = self.reported_line
        if line is None:
            return []

        sources = []
        if line in (self.error_line, self.traceback_line):
            sources.append("runtime/error report")
        if line in self.editor_error_lines:
            sources.append("editor diagnostic")
        if line in self.parser_lines or any(
            start <= line <= end for _, start, end in self.static_findings
        ):
            sources.append("static analysis")
        return sources


def _basename(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").split("/")[-1]


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 1 else None


def _first(item: dict, *keys: str) -> Any:
    for key in keys:
        if item.get(key) is not None:
            return item[key]
    return None


def parse_traceback(
    terminal_log: str | None,
    relative_path: str | None,
) -> tuple[int | None, str | None]:
    """Trả về (dòng của frame sâu nhất trong tệp đang xét, loại ngoại lệ cuối)."""

    if not terminal_log:
        return None, None

    lines = terminal_log.splitlines()

    wanted = _basename(relative_path) if relative_path else None
    traceback_line = None
    if wanted:
        for text in lines:
            match = FRAME_RE.search(text)
            if match and _basename(match["file"]) == wanted:
                traceback_line = int(match["line"])  # frame sau cùng thắng

    exception_type = None
    for text in reversed(lines):
        match = EXCEPTION_RE.match(text.strip())
        if match:
            exception_type = match["type"]
            break

    return traceback_line, exception_type


def parse_editor_diagnostics(raw: list[dict[str, Any]] | None) -> list[EditorDiagnostic]:
    """Chuẩn hóa diagnostics của VS Code; chấp nhận vài cách đặt tên trường."""

    parsed = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue

        line = _as_int(_first(item, "line", "start_line", "startLine"))
        raw_severity = _first(item, "severity", "level")
        severity = SEVERITIES.get(
            "" if raw_severity is None else str(raw_severity).strip().lower(),
            "info",
        )
        message = str(_first(item, "message") or "").strip()

        code = _first(item, "code")
        if isinstance(code, dict):
            code = code.get("value")
        code = str(code) if code is not None else None

        if not message and line is None:
            continue

        parsed.append(EditorDiagnostic(line, severity, message, code))

    return parsed


def editor_diagnostics_to_code_diagnostics(
    raw: list[dict[str, Any]] | None,
    relative_path: str | None = None,
) -> list[CodeDiagnostic]:
    """Convert normalized VS Code diagnostics into the shared analysis schema.

    Backend Contract 2 line numbers are 1-indexed. Diagnostics without a line
    are retained without a location rather than assigned a fabricated one.
    """

    converted: list[CodeDiagnostic] = []
    for item in parse_editor_diagnostics(raw):
        location = (
            CodeLocation(
                relative_path=relative_path,
                start_line=item.line,
                end_line=item.line,
            )
            if item.line is not None
            else None
        )
        converted.append(
            CodeDiagnostic(
                code=item.code,
                message=item.message or "IDE diagnostic without a message",
                severity=item.severity,
                location=location,
                source="editor",
            )
        )
    return converted


def build_error_evidence(debug_case: DebugCase) -> ErrorEvidence:
    error = debug_case.parsed_error
    extra = (error.model_extra or {}) if error else {}

    evidence = ErrorEvidence(
        error_type=error.error_type if error else None,
        # Contract 2 trong SRS dùng "message"; schema hiện tại dùng "error_message".
        error_message=(error.error_message or extra.get("message")) if error else None,
        error_line=error.error_line if error else None,
        editor_diagnostics=parse_editor_diagnostics(debug_case.raw_diagnostics),
        has_execution_trace=debug_case.execution_trace is not None,
    )

    evidence.traceback_line, evidence.exception_type = parse_traceback(
        debug_case.terminal_log,
        debug_case.code_context.relative_path,
    )

    analysis = debug_case.code_analysis
    if analysis is not None:
        for diagnostic in analysis.diagnostics:
            location = diagnostic.location
            if location is None:
                continue
            if diagnostic.source == "parser" and diagnostic.severity == "error":
                evidence.parser_lines.append(location.start_line)
            elif diagnostic.source == "static_analysis":
                evidence.static_findings.append(
                    (diagnostic.code or "finding", location.start_line, location.end_line)
                )

        evidence.function_ranges = [
            (s.location.start_line, s.location.end_line)
            for s in analysis.symbols
            if s.kind in {"function", "method"}
        ]

    return evidence


def format_error_evidence(evidence: ErrorEvidence) -> str:
    """Tóm tắt bằng chứng và mức đồng thuận giữa các nguồn, cho prompt."""

    lines = []

    has_report = (
        evidence.error_type or evidence.error_message
        or evidence.error_line is not None
        or evidence.traceback_line is not None
        or evidence.exception_type
    )
    errors = [d for d in evidence.editor_diagnostics if d.severity == "error"]

    if not has_report and not errors and not evidence.parser_lines:
        lines.append(
            "- No error information was provided. Do not report a CONFIRMED error."
        )

    if evidence.error_type or evidence.error_message or evidence.error_line is not None:
        described = " - ".join(
            part for part in (evidence.error_type, evidence.error_message) if part
        )
        where = (
            f" (line {evidence.error_line}, from the Backend error parser)"
            if evidence.error_line is not None else ""
        )
        lines.append(f"- Reported error: {described or 'unknown'}{where}")

    if evidence.traceback_line is not None or evidence.exception_type:
        parts = []
        if evidence.traceback_line is not None:
            parts.append(
                f"innermost frame in this file is line {evidence.traceback_line}"
            )
        if evidence.exception_type:
            parts.append(f"final exception {evidence.exception_type}")
        lines.append("- Terminal log: " + "; ".join(parts))

    if errors:
        shown = "; ".join(
            f"line {d.line}: {d.message}" if d.line else d.message
            for d in errors[:MAX_EDITOR_ERRORS_SHOWN]
        )
        lines.append(f"- Editor diagnostics (errors): {shown}")
    else:
        lines.append("- Editor diagnostics (errors): none provided")

    reported = evidence.reported_line
    if reported is not None:
        here = [code for code, s, e in evidence.static_findings if s <= reported <= e]
        if here:
            lines.append(f"- Static findings on line {reported}: {', '.join(here)}")

        sources = evidence.agreeing_sources()
        lines.append(
            f"- Sources agreeing on line {reported}: "
            f"{', '.join(sources) or 'none'} ({len(sources)} of 3 independent kinds)"
        )

    if (
        evidence.error_line is not None
        and evidence.traceback_line is not None
        and evidence.error_line != evidence.traceback_line
    ):
        lines.append(
            f"- NOTE: the Backend error line ({evidence.error_line}) differs from "
            f"the innermost frame in this file ({evidence.traceback_line}); "
            "treat the exact line as uncertain."
        )

    lines.append(
        "- Execution Trace: "
        + ("provided" if evidence.has_execution_trace else "not provided")
    )

    return "\n".join(lines)


def calibrate_findings(
    findings: list[Finding],
    evidence: ErrorEvidence,
    has_document_evidence: bool = False,
) -> tuple[list[Finding], list[str]]:
    """Trần an toàn một chiều: chỉ hạ CONFIRMED xuống SUSPECTED khi thiếu căn cứ.

    Không bao giờ tự nâng trạng thái. Khi có tài liệu RAG thì bỏ qua, vì lỗi
    nghiệp vụ được xác nhận bằng tài liệu chứ không bằng dòng lỗi.
    """

    if has_document_evidence:
        return list(findings), []

    result: list[Finding] = []
    notes: list[str] = []

    for finding in findings:
        line = finding.error_location.line if finding.error_location else None

        if finding.finding_status == "CONFIRMED":
            has_direct_evidence_source = bool(
                {"editor", "editor_diagnostic", "terminal_traceback"}
                & set(finding.sources)
            )
            supported = has_direct_evidence_source or (
                evidence.supports(line)
                if line is not None
                else bool(evidence.hard_lines)
            )
            if not supported:
                finding = finding.model_copy(update={"finding_status": "SUSPECTED"})
                where = f"tại dòng {line} " if line is not None else ""
                notes.append(
                    f"Kết luận {where}được hạ từ CONFIRMED xuống SUSPECTED vì "
                    "không có lỗi thực thi hay chẩn đoán nào ở gần vị trí đó."
                )

        result.append(finding)

    return result, notes