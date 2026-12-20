
from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.scope_analyzer import (
    ScopeAnalyzer,
)
from ai_engine.services.analysis.semantic.undefined_symbol_detector import (
    SymbolReference,
    UndefinedSymbolDetector,
)


def make_symbol(
    name: str,
    kind: str = "variable",
    qualified_name: str | None = None,
    parent_symbol: str | None = None,
    line: int = 1,
) -> CodeSymbol:
    return CodeSymbol(
        name=name,
        kind=kind,
        qualified_name=qualified_name,
        parent_symbol=parent_symbol,
        location=CodeLocation(
            relative_path="main.py",
            start_line=line,
            start_column=0,
            end_line=line,
            end_column=len(name),
        ),
    )


def make_reference(
    name: str,
    scope_id: str = "global",
    line: int = 1,
) -> SymbolReference:
    return SymbolReference(
        name=name,
        scope_id=scope_id,
        location=CodeLocation(
            relative_path="main.py",
            start_line=line,
            start_column=0,
            end_line=line,
            end_column=len(name),
        ),
    )


def create_detector(symbols: list[CodeSymbol]):
    analyzer = ScopeAnalyzer()
    analyzer.build(symbols)

    return UndefinedSymbolDetector(analyzer)


def test_detect_undefined_global_symbol():
    detector = create_detector([
        make_symbol("result"),
    ])

    diagnostics = detector.detect([
        make_reference("result"),
        make_reference("missing"),
    ])

    assert len(diagnostics) == 1
    assert diagnostics[0].code == "undefined-symbol"
    assert "missing" in diagnostics[0].message


def test_declared_symbol_is_not_reported():
    detector = create_detector([
        make_symbol("price"),
        make_symbol("quantity"),
    ])

    diagnostics = detector.detect([
        make_reference("price"),
        make_reference("quantity"),
    ])

    assert diagnostics == []


def test_detect_undefined_symbol_inside_function():
    detector = create_detector([
        make_symbol(
            "calculate",
            kind="function",
            qualified_name="calculate",
        ),
        make_symbol(
            "result",
            parent_symbol="calculate",
        ),
    ])

    diagnostics = detector.detect([
        make_reference("result", "calculate"),
        make_reference("unknown", "calculate"),
    ])

    assert len(diagnostics) == 1
    assert "unknown" in diagnostics[0].message


def test_resolve_symbol_from_parent_scope():
    detector = create_detector([
        make_symbol("global_value"),
        make_symbol(
            "calculate",
            kind="function",
            qualified_name="calculate",
        ),
    ])

    diagnostics = detector.detect([
        make_reference("global_value", "calculate"),
    ])

    assert diagnostics == []


def test_local_symbol_shadows_global_symbol():
    detector = create_detector([
        make_symbol("value"),
        make_symbol(
            "calculate",
            kind="function",
            qualified_name="calculate",
        ),
        make_symbol(
            "value",
            parent_symbol="calculate",
            line=3,
        ),
    ])

    diagnostics = detector.detect([
        make_reference("value", "calculate"),
    ])

    assert diagnostics == []


def test_diagnostic_contains_reference_location():
    detector = create_detector([])

    reference = make_reference(
        "unknown_variable",
        line=10,
    )

    diagnostics = detector.detect([reference])

    assert len(diagnostics) == 1
    assert diagnostics[0].location is not None
    assert diagnostics[0].location.start_line == 10
    assert diagnostics[0].location.relative_path == "main.py"


def test_unknown_scope_is_reported():
    detector = create_detector([])

    diagnostics = detector.detect([
        make_reference("value", "missing_scope"),
    ])

    assert len(diagnostics) == 1
    assert "Unknown scope" in diagnostics[0].message


def test_empty_reference_name_is_ignored():
    detector = create_detector([])

    diagnostics = detector.detect([
        make_reference(""),
        make_reference("   "),
    ])

    assert diagnostics == []


def test_multiple_undefined_symbols():
    detector = create_detector([])

    diagnostics = detector.detect([
        make_reference("first", line=1),
        make_reference("second", line=2),
        make_reference("third", line=3),
    ])

    assert len(diagnostics) == 3
    assert all(
        diagnostic.code == "undefined-symbol"
        for diagnostic in diagnostics
    )


def test_diagnostic_severity_and_source():
    detector = create_detector([])

    diagnostics = detector.detect([
        make_reference("missing"),
    ])

    assert diagnostics[0].severity == "error"
    assert diagnostics[0].source == "static_analysis"
