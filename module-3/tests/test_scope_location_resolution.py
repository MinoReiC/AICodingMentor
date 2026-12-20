
from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.scope_analyzer import ScopeAnalyzer


def location(start, end, path="main.py"):
    return CodeLocation(
        relative_path=path,
        start_line=start,
        start_column=0,
        end_line=end,
        end_column=0,
    )


def test_resolve_location_inside_function():
    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=location(1, 10),
        )
    ]

    analyzer = ScopeAnalyzer()
    analyzer.build(symbols)

    scope = analyzer.resolve_scope_at(location(5, 5))

    assert scope.scope_id == "calculate"


def test_resolve_nested_scope_prefers_deepest():
    symbols = [
        CodeSymbol(
            name="outer",
            kind="function",
            qualified_name="outer",
            location=location(1, 20),
        ),
        CodeSymbol(
            name="inner",
            kind="function",
            qualified_name="outer.inner",
            location=location(5, 10),
        ),
    ]

    analyzer = ScopeAnalyzer()
    analyzer.build(symbols)

    scope = analyzer.resolve_scope_at(location(7, 7))

    assert scope.scope_id == "outer.inner"


def test_resolve_location_outside_scope_returns_global():
    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=location(5, 10),
        )
    ]

    analyzer = ScopeAnalyzer()
    analyzer.build(symbols)

    scope = analyzer.resolve_scope_at(location(20, 20))

    assert scope.scope_id == "global"


def test_resolve_location_respects_file_path():
    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=location(1, 10, "main.py"),
        )
    ]

    analyzer = ScopeAnalyzer()
    analyzer.build(symbols)

    scope = analyzer.resolve_scope_at(
        location(5, 5, "other.py")
    )

    assert scope.scope_id == "global"
