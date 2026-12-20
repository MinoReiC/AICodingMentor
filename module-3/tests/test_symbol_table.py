
import pytest

from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.symbol_table import SymbolTable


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


def test_add_and_get_all_symbols():
    table = SymbolTable()

    function = make_symbol("calculate", "function")
    variable = make_symbol("total", "variable")

    table.add(function)
    table.add(variable)

    assert len(table.symbols) == 2
    assert function in table.symbols
    assert variable in table.symbols


def test_find_all_symbols_by_name():
    table = SymbolTable()

    first = make_symbol("value", "variable", line=1)
    second = make_symbol("value", "variable", line=5)

    table.extend([first, second])

    result = table.find_all("value")

    assert len(result) == 2
    assert result == (first, second)


def test_find_by_qualified_name():
    table = SymbolTable()

    method = make_symbol(
        "run",
        "method",
        qualified_name="Animal.run",
        parent_symbol="Animal",
    )
    table.add(method)

    result = table.find_by_qualified_name("Animal.run")

    assert result == (method,)


def test_lookup_global_symbol():
    table = SymbolTable()

    variable = make_symbol("total", "variable")
    table.add(variable)

    assert table.lookup("total") is variable


def test_lookup_symbol_in_current_scope():
    table = SymbolTable()

    function = make_symbol(
        "calculate",
        "function",
        qualified_name="calculate",
    )
    variable = make_symbol(
        "result",
        "variable",
        qualified_name="calculate.result",
        parent_symbol="calculate",
    )

    table.extend([function, variable])

    assert table.lookup("result", scope="calculate") is variable


def test_lookup_parent_scope():
    table = SymbolTable()

    outer = make_symbol(
        "outer",
        "function",
        qualified_name="outer",
    )
    variable = make_symbol(
        "value",
        "variable",
        qualified_name="outer.value",
        parent_symbol="outer",
    )
    inner = make_symbol(
        "inner",
        "function",
        qualified_name="outer.inner",
        parent_symbol="outer",
    )

    table.extend([outer, variable, inner])

    assert table.lookup("value", scope="outer.inner") is variable


def test_inner_scope_shadows_parent_symbol():
    table = SymbolTable()

    outer = make_symbol(
        "outer",
        "function",
        qualified_name="outer",
    )
    outer_value = make_symbol(
        "value",
        "variable",
        qualified_name="outer.value",
        parent_symbol="outer",
        line=2,
    )
    inner = make_symbol(
        "inner",
        "function",
        qualified_name="outer.inner",
        parent_symbol="outer",
    )
    inner_value = make_symbol(
        "value",
        "variable",
        qualified_name="outer.inner.value",
        parent_symbol="outer.inner",
        line=5,
    )

    table.extend([outer, outer_value, inner, inner_value])

    result = table.lookup("value", scope="outer.inner")

    assert result is inner_value


def test_lookup_does_not_return_nested_symbol_from_global_scope():
    table = SymbolTable()

    function = make_symbol(
        "calculate",
        "function",
        qualified_name="calculate",
    )
    local_variable = make_symbol(
        "result",
        "variable",
        qualified_name="calculate.result",
        parent_symbol="calculate",
    )

    table.extend([function, local_variable])

    assert table.lookup("result") is None


def test_lookup_exact_qualified_name():
    table = SymbolTable()

    first = make_symbol(
        "run",
        "method",
        qualified_name="Animal.run",
        parent_symbol="Animal",
    )
    second = make_symbol(
        "run",
        "method",
        qualified_name="Vehicle.run",
        parent_symbol="Vehicle",
    )

    table.extend([first, second])

    assert table.lookup("Vehicle.run") is second


def test_duplicate_declarations_are_preserved():
    table = SymbolTable()

    first = make_symbol("count", "variable", line=1)
    second = make_symbol("count", "variable", line=3)

    table.extend([first, second])

    assert len(table.find_all("count")) == 2
    assert table.lookup("count") is first


def test_symbols_in_scope():
    table = SymbolTable()

    global_variable = make_symbol("global_value", "variable")
    function = make_symbol(
        "calculate",
        "function",
        qualified_name="calculate",
    )
    local_variable = make_symbol(
        "local_value",
        "variable",
        qualified_name="calculate.local_value",
        parent_symbol="calculate",
    )

    table.extend([global_variable, function, local_variable])

    result = table.symbols_in_scope("calculate")

    assert result == (local_variable,)


def test_lookup_unknown_symbol():
    table = SymbolTable()

    assert table.lookup("unknown") is None
    assert table.lookup("unknown", scope="calculate") is None


def test_empty_table():
    table = SymbolTable()

    assert table.symbols == ()
    assert table.find_all("anything") == ()
    assert table.lookup("anything") is None
