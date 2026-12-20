
import pytest

from tree_sitter_language_pack import Pack

from ai_engine.services.analysis.analyzers.ast_symbol_extractor import (
    AstSymbolExtractor,
)


@pytest.fixture
def parser_pack():
    return Pack.default()


def extract_symbols(code, language, line_offset=1):
    pack = Pack.default()
    parser = pack.parser(language)

    source = code.encode("utf-8")
    tree = parser.parse(source)

    extractor = AstSymbolExtractor()

    return extractor.extract(
        root_node=tree.root_node,
        source=source,
        language=language,
        relative_path=f"sample.{language}",
        line_offset=line_offset,
    )


def test_extract_python_function():
    symbols = extract_symbols(
        "def add(a, b):\n    return a + b\n",
        "python",
    )

    functions = [
        item for item in symbols
        if item.kind == "function"
    ]

    assert any(item.name == "add" for item in functions)


def test_extract_python_class_and_method():
    code = (
        "class Calculator:\n"
        "    def add(self, a, b):\n"
        "        return a + b\n"
    )

    symbols = extract_symbols(code, "python")

    assert any(
        item.name == "Calculator"
        and item.kind == "class"
        for item in symbols
    )

    assert any(
        item.name == "add"
        and item.kind == "method"
        for item in symbols
    )


def test_extract_javascript_function():
    code = "function calculate(a, b) { return a + b; }"

    symbols = extract_symbols(code, "javascript")

    assert any(
        item.name == "calculate"
        and item.kind == "function"
        for item in symbols
    )


def test_extract_javascript_class_method():
    code = (
        "class Calculator { "
        "add(a, b) { return a + b; } "
        "}"
    )

    symbols = extract_symbols(code, "javascript")

    assert any(
        item.name == "Calculator"
        and item.kind == "class"
        for item in symbols
    )

    assert any(
        item.name == "add"
        and item.kind == "method"
        for item in symbols
    )


def test_extract_java_class_and_method():
    code = (
        "class Calculator { "
        "int add(int a, int b) { return a + b; } "
        "}"
    )

    symbols = extract_symbols(code, "java")

    assert any(
        item.name == "Calculator"
        and item.kind == "class"
        for item in symbols
    )

    assert any(
        item.name == "add"
        and item.kind == "method"
        for item in symbols
    )


def test_extract_cpp_function():
    code = (
        "int add(int a, int b) { "
        "return a + b; "
        "}"
    )

    symbols = extract_symbols(code, "cpp")

    assert any(
        item.name == "add"
        and item.kind == "function"
        for item in symbols
    )


def test_symbol_location_respects_line_offset():
    code = (
        "\n"
        "def calculate():\n"
        "    return 1\n"
    )

    symbols = extract_symbols(
        code,
        "python",
        line_offset=20,
    )

    function = next(
        item for item in symbols
        if item.name == "calculate"
    )

    assert function.location.start_line == 21


def test_symbol_has_qualified_name():
    code = (
        "class Calculator:\n"
        "    def add(self):\n"
        "        return 1\n"
    )

    symbols = extract_symbols(code, "python")

    method = next(
        item for item in symbols
        if item.name == "add"
    )

    assert method.qualified_name == "Calculator.add"
    assert method.parent_symbol == "Calculator"


def test_extract_python_parameters():
    symbols = extract_symbols(
        "def add(a, b):\n    return a + b\n",
        "python",
    )

    parameters = [
        item for item in symbols
        if item.kind == "parameter"
    ]

    parameter_names = {item.name for item in parameters}

    assert {"a", "b"}.issubset(parameter_names)


def test_extract_python_variable():
    symbols = extract_symbols(
        "def calculate():\n"
        "    result = 100\n"
        "    return result\n",
        "python",
    )

    variables = [
        item for item in symbols
        if item.kind == "variable"
    ]

    assert any(
        item.name == "result"
        for item in variables
    )


def test_extract_javascript_variable():
    symbols = extract_symbols(
        "const total = 100;",
        "javascript",
    )

    assert any(
        item.name == "total"
        and item.kind == "variable"
        for item in symbols
    )
