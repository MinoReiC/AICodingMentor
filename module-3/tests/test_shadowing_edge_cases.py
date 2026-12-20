
from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.declaration_analyzer import (
    DeclarationAnalyzer,
)


def make_symbol(name, kind, qualified_name, line, path="main.py"):
    return CodeSymbol(
        name=name,
        kind=kind,
        qualified_name=qualified_name,
        location=CodeLocation(
            relative_path=path,
            start_line=line,
            start_column=0,
            end_line=line,
            end_column=len(name),
        ),
    )


def test_shadowing_in_nested_scope():
    symbols = [
        make_symbol("outer", "function", "outer", 1),
        make_symbol("inner", "function", "outer.inner", 3),
        make_symbol("price", "variable", "outer", 2),
        make_symbol("price", "variable", "outer.inner", 4),
    ]

    result = DeclarationAnalyzer().analyze(symbols)

    assert result.shadowing_count == 1
    assert result.shadowing_diagnostics[0].code == "variable-shadowing"


def test_same_name_in_different_files_is_not_shadowing():
    symbols = [
        make_symbol("price", "variable", "price", 1, "a.py"),
        make_symbol("price", "variable", "price", 1, "b.py"),
    ]

    result = DeclarationAnalyzer().analyze(symbols)

    assert result.shadowing_count == 0


def test_same_scope_is_not_shadowing():
    symbols = [
        make_symbol("price", "variable", "price", 1),
        make_symbol("price", "variable", "price", 2),
    ]

    result = DeclarationAnalyzer().analyze(symbols)

    assert result.shadowing_count == 0


def test_nearest_ancestor_is_reported():
    symbols = [
        make_symbol("outer", "function", "outer", 1),
        make_symbol("middle", "function", "outer.middle", 3),
        make_symbol("inner", "function", "outer.middle.inner", 5),
        make_symbol("price", "variable", "outer", 2),
        make_symbol("price", "variable", "outer.middle", 4),
        make_symbol("price", "variable", "outer.middle.inner", 6),
    ]

    result = DeclarationAnalyzer().analyze(symbols)

    inner_diagnostics = [
        diagnostic
        for diagnostic in result.shadowing_diagnostics
        if diagnostic.location.start_line == 6
    ]

    assert len(inner_diagnostics) == 1
    assert "outer.middle" in inner_diagnostics[0].message
