from ai_engine.schemas.code_analysis import CodeFileAnalysis

MAX_SYMBOLS = 30
MAX_IMPORTS = 15
MAX_DIAGNOSTICS = 20


def _where(location) -> str:
    if location is None:
        return "unknown line"
    if location.start_line == location.end_line:
        return f"line {location.start_line}"
    return f"lines {location.start_line}-{location.end_line}"


def format_code_analysis(
    analysis: CodeFileAnalysis | None,
    error_line: int | None = None,
) -> str:
    """Rút gọn kết quả AST thành văn bản cho prompt."""

    if analysis is None:
        return "Not available."

    lines = [f"Status: {analysis.status}"]

    if analysis.summary:
        lines.append(f"Summary: {analysis.summary}")

    structure = [
        s for s in analysis.symbols
        if s.kind in {"class", "function", "method"}
    ]
    if structure:
        lines.append("Structure:")
        for symbol in structure[:MAX_SYMBOLS]:
            label = symbol.signature or symbol.qualified_name or symbol.name
            lines.append(f"- {symbol.kind} {label} ({_where(symbol.location)})")
        if len(structure) > MAX_SYMBOLS:
            lines.append(f"- ... and {len(structure) - MAX_SYMBOLS} more")

    if analysis.imports:
        modules = [item.module for item in analysis.imports[:MAX_IMPORTS]]
        lines.append("Imports: " + ", ".join(modules))

    def matches_error_line(diagnostic) -> bool:
        location = diagnostic.location
        return (
            error_line is not None
            and location is not None
            and location.start_line <= error_line <= location.end_line
        )

    if analysis.diagnostics:
        ordered = sorted(
            analysis.diagnostics,
            key=lambda d: (
                not matches_error_line(d),
                d.location.start_line if d.location else 0,
            ),
        )
        lines.append("Findings (static, program not executed):")
        for diagnostic in ordered[:MAX_DIAGNOSTICS]:
            tag = (
                "  <-- MATCHES REPORTED ERROR LINE"
                if matches_error_line(diagnostic)
                else ""
            )
            lines.append(
                f"- [{diagnostic.severity}] {diagnostic.code or 'finding'} at "
                f"{_where(diagnostic.location)} ({diagnostic.source}): "
                f"{diagnostic.message}{tag}"
            )
    elif analysis.status == "success":
        lines.append(
            "Findings: none detected by the built-in static checks "
            "(this does not prove the code is correct)."
        )

    if analysis.analysis_limitations:
        lines.append("Limitations:")
        lines.extend(f"- {item}" for item in analysis.analysis_limitations)

    return "\n".join(lines)