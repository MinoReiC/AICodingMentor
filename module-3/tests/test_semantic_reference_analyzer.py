
import pytest

from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol

from ai_engine.services.analysis.semantic.scope_analyzer import (
    ScopeAnalyzer,
)
from ai_engine.services.analysis.semantic.undefined_symbol_detector import (
    UndefinedSymbolDetector,
)
from ai_engine.services.analysis.semantic.reference_scope_resolver import (
    ReferenceScopeResolver,
)
from ai_engine.services.analysis.semantic.semantic_reference_analyzer import (
    SemanticReferenceAnalyzer,
)
from ai_engine.services.analysis.semantic.references.python_reference_extractor import (
    PythonReferenceExtractor,
)


def make_location(start_line, end_line, start_column=0, end_column=0):
    return CodeLocation(
        start_line=start_line,
        start_column=start_column,
        end_line=end_line,
        end_column=end_column,
    )


@pytest.fixture
def analyzer():
    scope_analyzer = ScopeAnalyzer()

    return SemanticReferenceAnalyzer(
        reference_extractor=PythonReferenceExtractor(),
        scope_analyzer=scope_analyzer,
        scope_resolver=ReferenceScopeResolver(scope_analyzer),
        undefined_symbol_detector=UndefinedSymbolDetector(
            scope_analyzer
        ),
    )


def test_detect_undefined_symbol(analyzer):
    source = """price = 100

def calculate():
    quantity = 5
    return price * quantity * discount
"""

    symbols = [
        CodeSymbol(
            name="price",
            kind="variable",
            qualified_name="price",
            location=make_location(1, 1),
        ),
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=make_location(3, 5),
        ),
        CodeSymbol(
            name="quantity",
            kind="variable",
            qualified_name="calculate.quantity",
            parent_symbol="calculate",
            location=make_location(4, 4),
        ),
    ]

    result = analyzer.analyze(
        source=source,
        symbols=symbols,
        relative_path="example.py",
    )

    undefined_names = {
        reference.name
        for reference in result.references
        if any(
            diagnostic.code == "undefined-symbol"
            and diagnostic.location == reference.location
            for diagnostic in result.diagnostics
        )
    }

    assert "discount" in undefined_names
    assert "price" not in undefined_names
    assert "quantity" not in undefined_names


def test_references_inside_function_have_function_scope(analyzer):
    source = """def calculate():
    return total
"""

    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=make_location(1, 2),
        ),
    ]

    result = analyzer.analyze(source, symbols)

    total_reference = next(
        reference
        for reference in result.references
        if reference.name == "total"
    )

    assert total_reference.scope_id == "calculate"


def test_empty_source_returns_empty_result(analyzer):
    result = analyzer.analyze(
        source="",
        symbols=[],
    )

    assert result.references == []
    assert result.diagnostics == []
    assert result.total_references == 0
    assert result.undefined_count == 0


def test_invalid_line_offset_raises_error(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze(
            source="value = unknown",
            symbols=[],
            line_offset=0,
        )


def test_result_contains_reference_statistics(analyzer):
    source = """def calculate():
    return unknown_value
"""

    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=make_location(1, 2),
        ),
    ]

    result = analyzer.analyze(source, symbols)

    assert result.total_references >= 1
    assert result.undefined_count >= 1
    assert result.resolved_count == (
        result.total_references - result.undefined_count
    )
