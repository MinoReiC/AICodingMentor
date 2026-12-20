
import pytest

from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.declaration_analyzer import (
    DeclarationAnalyzer,
)


@pytest.fixture
def analyzer():
    return DeclarationAnalyzer()


def make_location(line):
    return CodeLocation(
        start_line=line,
        start_column=0,
        end_line=line,
        end_column=10,
    )


def make_symbol(
    name,
    kind,
    line,
    qualified_name=None,
    parent_symbol=None,
):
    return CodeSymbol(
        name=name,
        kind=kind,
        qualified_name=qualified_name or name,
        parent_symbol=parent_symbol,
        location=make_location(line),
    )


def test_extract_variable_declarations(analyzer):
    symbols = [
        make_symbol("price", "variable", 1),
        make_symbol("quantity", "variable", 2),
    ]

    result = analyzer.analyze(symbols)

    assert result.declaration_count == 2
    assert result.shadowing_count == 0


def test_extract_function_declaration(analyzer):
    symbols = [
        make_symbol("calculate", "function", 1),
    ]

    result = analyzer.analyze(symbols)

    assert result.declarations[0].name == "calculate"
    assert result.declarations[0].declaration_type == "function"
    assert result.declarations[0].scope_id == "global"


def test_extract_parameter_declaration(analyzer):
    symbols = [
        make_symbol(
            "value",
            "parameter",
            1,
            qualified_name="calculate.value",
            parent_symbol="calculate",
        ),
    ]

    result = analyzer.analyze(symbols)

    assert result.declarations[0].declaration_type == "parameter"
    assert result.declarations[0].scope_id == "calculate"


def test_detect_variable_shadowing(analyzer):
    symbols = [
        make_symbol("total", "variable", 1),
        make_symbol(
            "calculate",
            "function",
            3,
        ),
        make_symbol(
            "total",
            "variable",
            4,
            qualified_name="calculate.total",
            parent_symbol="calculate",
        ),
    ]

    result = analyzer.analyze(symbols)

    assert result.shadowing_count == 1

    diagnostic = result.shadowing_diagnostics[0]

    assert diagnostic.code == "variable-shadowing"
    assert diagnostic.severity == "warning"
    assert diagnostic.location.start_line == 4


def test_different_names_do_not_shadow(analyzer):
    symbols = [
        make_symbol("total", "variable", 1),
        make_symbol("calculate", "function", 3),
        make_symbol(
            "result",
            "variable",
            4,
            qualified_name="calculate.result",
            parent_symbol="calculate",
        ),
    ]

    result = analyzer.analyze(symbols)

    assert result.shadowing_count == 0


def test_sibling_scopes_do_not_shadow(analyzer):
    symbols = [
        make_symbol("first", "function", 1),
        make_symbol("second", "function", 5),
        make_symbol(
            "value",
            "variable",
            2,
            qualified_name="first.value",
            parent_symbol="first",
        ),
        make_symbol(
            "value",
            "variable",
            6,
            qualified_name="second.value",
            parent_symbol="second",
        ),
    ]

    result = analyzer.analyze(symbols)

    assert result.shadowing_count == 0


def test_nested_scope_shadowing(analyzer):
    symbols = [
        make_symbol("outer", "function", 1),
        make_symbol(
            "value",
            "variable",
            2,
            qualified_name="outer.value",
            parent_symbol="outer",
        ),
        make_symbol(
            "inner",
            "function",
            3,
            qualified_name="outer.inner",
            parent_symbol="outer",
        ),
        make_symbol(
            "value",
            "variable",
            4,
            qualified_name="outer.inner.value",
            parent_symbol="outer.inner",
        ),
    ]

    result = analyzer.analyze(symbols)

    assert result.shadowing_count == 1
    assert result.shadowing_diagnostics[0].location.start_line == 4


def test_empty_symbols(analyzer):
    result = analyzer.analyze([])

    assert result.declarations == []
    assert result.shadowing_diagnostics == []


def test_unsupported_symbol_kind_is_ignored(analyzer):
    symbols = [
        make_symbol("unknown", "variable", 1),
    ]

    result = analyzer.analyze(symbols)

    assert result.declaration_count == 1
