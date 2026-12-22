import re
from typing import Literal

from ai_engine.schemas.analysis_response import (
    ErrorCategory,
    ErrorLocation,
    Finding,
)
from ai_engine.schemas.debug_case import DebugCase
from ai_engine.services.analysis.evidence import (
    build_error_evidence,
    parse_editor_diagnostics,
)


_EXCEPTION_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception))\b")
_LINE_RE = re.compile(r"\blines?\s+(\d+)")
_FRAME_RE = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)')
_ERROR_TYPES = {
    "assertionerror",
    "attributeerror",
    "indentationerror",
    "indexerror",
    "keyerror",
    "nameerror",
    "referenceerror",
    "runtimeerror",
    "syntaxerror",
    "typeerror",
    "valueerror",
    "zerodivisionerror",
    "zerodivisionexception",
}
_NORMALIZED_CATEGORIES: dict[str, ErrorCategory] = {
    "SYNTAX": "SYNTAX",
    "TYPE": "TYPE",
    "NAME_RESOLUTION": "NAME_RESOLUTION",
    "RUNTIME": "RUNTIME",
    "LOGIC": "LOGIC",
}


def _category_for(
    error_type: str | None,
    error_category: str | None,
    code: str | None,
    message: str,
    source: str,
) -> ErrorCategory:
    normalized_type = (error_type or "").casefold()
    combined_text = " ".join(
        (error_type or "", code or "", message)
    )
    exception_match = _EXCEPTION_RE.search(combined_text)
    candidate_type = normalized_type or (
        exception_match.group(1).casefold() if exception_match else ""
    )
    text = " ".join(
        (error_type or "", error_category or "", code or "", message, source)
    ).casefold()

    if "syntax" in text or "parse error" in text or "parser" in source.casefold():
        return "SYNTAX"
    if "nameerror" in candidate_type or "referenceerror" in candidate_type:
        return "NAME_RESOLUTION"
    if any(term in text for term in ("undefined name", "undefined variable", "unresolved", "not defined")):
        return "NAME_RESOLUTION"
    if any(term in text for term in ("duplicate-declaration", "undeclared", "variable-shadowing")):
        return "NAME_RESOLUTION"
    if "typeerror" in candidate_type or "type error" in text or "type mismatch" in text:
        return "TYPE"
    normalized_category = (error_category or "").upper()
    if normalized_category in {"BUSINESS", "BUSINESS_RULE"}:
        return "BUSINESS_RULE"
    if normalized_category in {"ENVIRONMENT", "ENVIRONMENT_DEPENDENCY"}:
        return "ENVIRONMENT_DEPENDENCY"
    if "business" in source.casefold():
        return "BUSINESS_RULE"
    if any(term in source.casefold() for term in ("environment", "external", "dependency")):
        return "ENVIRONMENT_DEPENDENCY"
    if any(term in source.casefold() for term in ("logic", "control-flow")):
        return "LOGIC"
    if any(
        term in text
        for term in (
            "infinite loop",
            "loop",
            "missing-return",
            "mutable-default",
            "off-by-one",
            "unreachable",
        )
    ):
        return "LOGIC"
    if "semantic" in source.casefold():
        return "NAME_RESOLUTION"
    if (
        candidate_type in _ERROR_TYPES
        or candidate_type.endswith(("error", "exception"))
        or "runtime" in text
        or "traceback" in text
    ):
        return "RUNTIME"

    if "SYNTAX" in normalized_category:
        return "SYNTAX"
    if "TYPE" in normalized_category:
        return "TYPE"
    if "NAME" in normalized_category or "REFERENCE" in normalized_category:
        return "NAME_RESOLUTION"
    if "RUNTIME" in normalized_category:
        return "RUNTIME"
    return _NORMALIZED_CATEGORIES.get(normalized_category, "UNKNOWN")


def _error_type_for(
    error_type: str | None,
    category: ErrorCategory,
    message: str,
    code: str | None,
) -> str:
    if error_type and _EXCEPTION_RE.fullmatch(error_type):
        return error_type
    exception_match = _EXCEPTION_RE.search(message)
    if exception_match and _category_for(
        exception_match.group(1),
        None,
        None,
        "",
        "",
    ) == category:
        return exception_match.group(1)
    if code:
        return code
    return category


def _traceback_location(case: DebugCase) -> tuple[str | None, int | None]:
    analyzed_paths = [
        path
        for path in [
            case.code_context.relative_path,
            *(analysis.relative_path for analysis in case.related_code_analysis),
        ]
        if path
    ]
    normalized_paths = {
        path.replace("\\", "/").strip("/").casefold(): path
        for path in analyzed_paths
    }
    basename_counts: dict[str, int] = {}
    for path in normalized_paths:
        basename = path.rsplit("/", 1)[-1]
        basename_counts[basename] = basename_counts.get(basename, 0) + 1

    match_path = None
    match_line = None
    for log_line in (case.terminal_log or "").splitlines():
        frame = _FRAME_RE.search(log_line)
        if not frame:
            continue
        frame_path = frame.group("file").replace("\\", "/").casefold()
        exact_matches = [
            (path, relative_path)
            for path, relative_path in normalized_paths.items()
            if frame_path == path or frame_path.endswith("/" + path)
        ]
        if len(exact_matches) == 1:
            match_path = exact_matches[0][1]
            match_line = int(frame.group("line"))
            continue

        basename = frame_path.rsplit("/", 1)[-1]
        if basename_counts.get(basename) == 1:
            match_path = next(
                path
                for path in normalized_paths
                if path.rsplit("/", 1)[-1] == basename
            )
            match_path = normalized_paths[match_path]
            match_line = int(frame.group("line"))

    return match_path, match_line


def _finding(
    *,
    error_type: str | None,
    error_category: str | None = None,
    code: str | None = None,
    message: str,
    source: str,
    relative_path: str | None,
    line: int | None,
    status: Literal["CONFIRMED", "SUSPECTED", "INSUFFICIENT_EVIDENCE"],
    confidence: float,
    evidence: str | None = None,
) -> Finding:
    category = _category_for(error_type, error_category, code, message, source)
    return Finding(
        category=category,
        error_type=_error_type_for(error_type, category, message, code),
        error_code=code,
        error_location=(
            ErrorLocation(relative_path=relative_path, line=line) if line else None
        ),
        root_cause=f"Phát hiện {category} qua {source}: {message.strip()}",
        finding_status=status,
        confidence=confidence,
        evidence=[(evidence or message).strip()[:500]],
        sources=[source],
    )


def _static_findings(case: DebugCase) -> list[Finding]:
    findings: list[Finding] = []
    analyses = [
        analysis
        for analysis in [case.code_analysis, *case.related_code_analysis]
        if analysis is not None
    ]
    for analysis in analyses:
        path = analysis.relative_path or case.code_context.relative_path
        for diagnostic in analysis.diagnostics:
            if diagnostic.severity not in {"error", "warning"}:
                continue
            line = diagnostic.location.start_line if diagnostic.location else None
            editor_error = (
                diagnostic.source == "editor" and diagnostic.severity == "error"
            )
            findings.append(
                _finding(
                    error_type=None,
                    code=diagnostic.code,
                    message=diagnostic.message,
                    source=diagnostic.source,
                    relative_path=path,
                    line=line,
                    status="CONFIRMED" if editor_error else "SUSPECTED",
                    confidence=(
                        0.92
                        if editor_error
                        else 0.72
                        if diagnostic.severity == "error"
                        else 0.62
                    ),
                )
            )

    for item in case.analysis_context:
        lowered = item.casefold()
        if "no patterns detected" in lowered or "no findings" in lowered:
            continue
        relative_path = case.code_context.relative_path
        evidence_item = item
        if item.startswith("[") and "] " in item:
            path_end = item.find("] ")
            relative_path = item[1:path_end]
            evidence_item = item[path_end + 2 :]
        if evidence_item.startswith("Semantic finding"):
            source = "semantic_analysis"
        elif evidence_item.startswith("Loop finding") or evidence_item.startswith(
            "Control-flow analysis: unreachable"
        ):
            source = "logic_analysis"
        elif evidence_item.startswith("Business finding"):
            source = "business_analysis"
        elif evidence_item.startswith(
            (
                "external API/library:",
                "file I/O:",
                "network I/O:",
                "database:",
                "environment:",
            )
        ):
            source = "environment_analysis"
        else:
            continue

        line_match = _LINE_RE.search(evidence_item)
        line = int(line_match.group(1)) if line_match else None
        findings.append(
            _finding(
                error_type=None,
                message=evidence_item,
                source=source,
                relative_path=relative_path,
                line=line,
                status="SUSPECTED",
                confidence=0.65,
                evidence=evidence_item,
            )
        )
    return findings


def classify_findings(case: DebugCase) -> list[Finding]:
    """Create deterministic preliminary findings from diagnostics and analyzer evidence."""
    findings = _static_findings(case)
    parsed_diagnostics = parse_editor_diagnostics(case.raw_diagnostics)
    for diagnostic in parsed_diagnostics:
        is_error = diagnostic.severity == "error"
        findings.append(
            _finding(
                error_type=None,
                code=diagnostic.code,
                message=diagnostic.message,
                source="editor_diagnostic",
                relative_path=case.code_context.relative_path,
                line=diagnostic.line,
                status="CONFIRMED" if is_error else "SUSPECTED",
                confidence=0.92 if is_error else 0.68,
            )
        )

    error = build_error_evidence(case)
    if error.exception_type:
        traceback_path, traceback_line = _traceback_location(case)
        traceback_line = traceback_line or error.traceback_line
        if traceback_line and traceback_path is None:
            traceback_path = case.code_context.relative_path
        message = next(
            (
                line.strip()
                for line in reversed((case.terminal_log or "").splitlines())
                if _EXCEPTION_RE.search(line.strip())
            ),
            error.exception_type,
        )
        findings.append(
            _finding(
                error_type=error.exception_type,
                message=message,
                source="terminal_traceback",
                relative_path=traceback_path,
                line=traceback_line,
                status="CONFIRMED",
                confidence=0.96,
                evidence=message,
            )
        )

    if case.parsed_error and case.parsed_error.error_type:
        parsed_type = case.parsed_error.error_type
        generic_reporters = {
            "editor",
            "eslint",
            "mypy",
            "pylance",
            "pyright",
            "python",
            "tsserver",
        }
        has_editor_diagnostic_on_line = any(
            diagnostic.line == case.parsed_error.error_line
            for diagnostic in parsed_diagnostics
        )
        is_generic_error = parsed_type.casefold() in {
            "logic_or_manual",
            "unknown",
            "terminalerror",
        }
        is_generic_reporter = (
            has_editor_diagnostic_on_line
            and parsed_type.casefold() in generic_reporters
        )
        if not is_generic_error and not is_generic_reporter:
            findings.append(
                _finding(
                    error_type=parsed_type,
                    error_category=case.parsed_error.error_category,
                    message=case.parsed_error.error_message or parsed_type,
                    source="reported_error",
                    relative_path=case.code_context.relative_path,
                    line=case.parsed_error.error_line,
                    status="SUSPECTED",
                    confidence=0.70,
                )
            )

    return deduplicate_findings(findings)


def deduplicate_findings(findings: list[Finding]) -> list[Finding]:
    merged: dict[tuple[str, str, int | None], Finding] = {}
    status_rank = {"INSUFFICIENT_EVIDENCE": 0, "SUSPECTED": 1, "CONFIRMED": 2}

    for finding in findings:
        line = finding.error_location.line if finding.error_location else None
        key = (finding.category, finding.error_type.casefold(), line)
        current = merged.get(key)
        if current is None:
            merged[key] = finding
            continue

        current.finding_status = max(
            (current.finding_status, finding.finding_status),
            key=lambda status: status_rank[status],
        )
        current.confidence = max(current.confidence, finding.confidence)
        current.sources = list(dict.fromkeys([*current.sources, *finding.sources]))
        current.evidence = list(dict.fromkeys([*current.evidence, *finding.evidence]))[:5]

    return sorted(
        merged.values(),
        key=lambda finding: (
            -status_rank[finding.finding_status],
            -finding.confidence,
            finding.error_location.relative_path or ""
            if finding.error_location
            else "",
            finding.error_location.line or 0
            if finding.error_location
            else 0,
            finding.error_type,
        ),
    )
