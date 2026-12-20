
import pytest

from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.scope_analyzer import ScopeAnalyzer
from ai_engine.services.analysis.semantic.undefined_symbol_detector import (
    SymbolReference,
)
from ai_engine.services.analysis.semantic.reference_scope_resolver import (
    ReferenceScopeResolver,
)


def make_location(start_line, end_line, start_column=0, end_column=0):
    return CodeLocation(
        start_line=start_line,
        start_column=start_column,
        end_line=end_line,
        end_column=end_column,
    )


@pytest.fixture
def setup_resolver():
    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            parent_symbol=None,
            location=make_location(3, 5),
        ),
        CodeSymbol(
            name="Calculator",
            kind="class",
            qualified_name="Calculator",
            parent_symbol=None,
            location=make_location(7, 12),
        ),
        CodeSymbol(
            name="add",
            kind="method",
            qualified_name="Calculator.add",
            parent_symbol="Calculator",
            location=make_location(8, 10),
        ),
    ]

    analyzer = ScopeAnalyzer()
    analyzer.build(symbols)

    resolver = ReferenceScopeResolver(analyzer)

    return resolver, symbols


def test_reference_inside_function_gets_function_scope(setup_resolver):
    resolver, symbols = setup_resolver

    references = [
        SymbolReference(
            name="quantity",
            location=make_location(4, 4, 11, 19),
        )
    ]

    result = resolver.resolve(references, symbols)

    assert result[0].scope_id == "calculate"


def test_reference_inside_method_gets_method_scope(setup_resolver):
    resolver, symbols = setup_resolver

    references = [
        SymbolReference(
            name="value",
            location=make_location(9, 9, 15, 20),
        )
    ]

    result = resolver.resolve(references, symbols)

    assert result[0].scope_id == "Calculator.add"


def test_reference_inside_class_but_outside_method_gets_class_scope(
    setup_resolver,
):
    resolver, symbols = setup_resolver

    references = [
        SymbolReference(
            name="shared_value",
            location=make_location(11, 11, 4, 16),
        )
    ]

    result = resolver.resolve(references, symbols)

    assert result[0].scope_id == "Calculator"


def test_reference_outside_all_scopes_gets_global(setup_resolver):
    resolver, symbols = setup_resolver

    references = [
        SymbolReference(
            name="global_value",
            location=make_location(1, 1, 0, 12),
        )
    ]

    result = resolver.resolve(references, symbols)

    assert result[0].scope_id == "global"


def test_nested_scope_uses_innermost_scope(setup_resolver):
    resolver, symbols = setup_resolver

    references = [
        SymbolReference(
            name="item",
            location=make_location(9, 9, 15, 19),
        )
    ]

    result = resolver.resolve(references, symbols)

    assert result[0].scope_id == "Calculator.add"


def test_reference_without_location_gets_global(setup_resolver):
    resolver, symbols = setup_resolver

    references = [
        SymbolReference(name="unknown")
    ]

    result = resolver.resolve(references, symbols)

    assert result[0].scope_id == "global"


def test_original_reference_is_not_modified(setup_resolver):
    resolver, symbols = setup_resolver

    reference = SymbolReference(
        name="quantity",
        location=make_location(4, 4, 11, 19),
    )

    result = resolver.resolve([reference], symbols)

    assert reference.scope_id == "global"
    assert result[0].scope_id == "calculate"
