
import pytest

from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.scope_analyzer import (
    ScopeAnalyzer,
)


def make_symbol(
    name: str,
    kind: str,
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
            end_column=10,
        ),
    )


def test_build_global_scope():
    analyzer = ScopeAnalyzer()

    analyzer.build([
        make_symbol("x", "variable"),
        make_symbol("calculate", "function"),
    ])

    assert analyzer.get_scope("global") is not None
    assert analyzer.resolve("x").found
    assert analyzer.resolve("calculate").found


def test_build_function_scope():
    analyzer = ScopeAnalyzer()

    analyzer.build([
        make_symbol(
            "calculate",
            "function",
            qualified_name="calculate",
        ),
        make_symbol(
            "result",
            "variable",
            parent_symbol="calculate",
        ),
    ])

    function_scope = analyzer.get_scope("calculate")

    assert function_scope is not None
    assert function_scope.scope_type == "function"
    assert analyzer.resolve("result", "calculate").found


def test_build_class_and_method_scope():
    analyzer = ScopeAnalyzer()

    analyzer.build([
        make_symbol(
            "User",
            "class",
            qualified_name="User",
        ),
        make_symbol(
            "get_name",
            "method",
            qualified_name="User.get_name",
        ),
        make_symbol(
            "self",
            "parameter",
            parent_symbol="User.get_name",
        ),
        make_symbol(
            "name",
            "variable",
            parent_symbol="User.get_name",
        ),
    ])

    class_scope = analyzer.get_scope("User")
    method_scope = analyzer.get_scope("User.get_name")

    assert class_scope is not None
    assert method_scope is not None
    assert method_scope.parent is class_scope
    assert analyzer.resolve("name", "User.get_name").found


def test_resolve_parent_scope():
    analyzer = ScopeAnalyzer()

    analyzer.build([
        make_symbol("global_var", "variable"),
        make_symbol(
            "run",
            "function",
            qualified_name="run",
        ),
    ])

    result = analyzer.resolve("global_var", "run")

    assert result.found
    assert result.resolved_scope is analyzer.global_scope
    assert result.is_local is False


def test_local_symbol_shadows_global_symbol():
    analyzer = ScopeAnalyzer()

    global_symbol = make_symbol(
        "value",
        "variable",
        line=1,
    )

    local_symbol = make_symbol(
        "value",
        "variable",
        parent_symbol="run",
        line=3,
    )

    analyzer.build([
        global_symbol,
        make_symbol(
            "run",
            "function",
            qualified_name="run",
        ),
        local_symbol,
    ])

    result = analyzer.resolve("value", "run")

    assert result.found
    assert result.symbol is local_symbol
    assert result.is_local is True
    assert result.shadowed_scopes == ("global",)


def test_unknown_symbol():
    analyzer = ScopeAnalyzer()
    analyzer.build([])

    result = analyzer.resolve("missing")

    assert result.found is False
    assert result.symbol is None
    assert result.resolved_scope is None


def test_unknown_scope_raises_error():
    analyzer = ScopeAnalyzer()
    analyzer.build([])

    with pytest.raises(KeyError):
        analyzer.resolve("x", "unknown_scope")


def test_get_visible_symbols_prefers_local_declaration():
    analyzer = ScopeAnalyzer()

    global_value = make_symbol("value", "variable")
    local_value = make_symbol(
        "value",
        "variable",
        parent_symbol="run",
        line=3,
    )
    global_other = make_symbol("other", "variable")

    analyzer.build([
        global_value,
        global_other,
        make_symbol(
            "run",
            "function",
            qualified_name="run",
        ),
        local_value,
    ])

    visible = analyzer.get_visible_symbols("run")

    assert visible["value"] is local_value
    assert visible["other"] is global_other


def test_rebuild_clears_previous_scopes():
    analyzer = ScopeAnalyzer()

    analyzer.build([
        make_symbol(
            "first",
            "function",
            qualified_name="first",
        ),
    ])

    assert analyzer.get_scope("first") is not None

    analyzer.build([
        make_symbol("x", "variable"),
    ])

    assert analyzer.get_scope("first") is None
    assert analyzer.resolve("x").found
