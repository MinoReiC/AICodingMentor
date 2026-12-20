
from ai_engine.services.analysis.analyzers.tree_sitter_base import (
    TreeSitterAnalyzer,
)


def test_valid_javascript_code():
    analyzer = TreeSitterAnalyzer("javascript")

    result = analyzer.analyze(
        "function add(a, b) { return a + b; }",
        relative_path="main.js",
    )

    assert result.status == "success"
    assert result.language == "javascript"
    assert result.relative_path == "main.js"
    assert result.diagnostics == []


def test_invalid_javascript_code():
    analyzer = TreeSitterAnalyzer("javascript")

    result = analyzer.analyze(
        "function add(a, b) { return a + ; }",
        relative_path="main.js",
    )

    assert result.status == "partial"
    assert len(result.diagnostics) > 0
    assert all(
        diagnostic.source == "parser"
        for diagnostic in result.diagnostics
    )


def test_valid_java_code():
    analyzer = TreeSitterAnalyzer("java")

    result = analyzer.analyze(
        "class Main { public static void main(String[] args) {} }"
    )

    assert result.status == "success"


def test_valid_python_code():
    analyzer = TreeSitterAnalyzer("python")

    result = analyzer.analyze(
        "def add(a, b):\n    return a + b\n"
    )

    assert result.status == "success"


def test_empty_code():
    analyzer = TreeSitterAnalyzer("javascript")

    result = analyzer.analyze("")

    assert result.status == "failed"


def test_line_offset():
    analyzer = TreeSitterAnalyzer("javascript")

    result = analyzer.analyze(
        "function add(a, b) { return a + ; }",
        relative_path="main.js",
        line_offset=10,
    )

    assert result.status == "partial"
    assert all(
        diagnostic.location.start_line >= 10
        for diagnostic in result.diagnostics
        if diagnostic.location is not None
    )
