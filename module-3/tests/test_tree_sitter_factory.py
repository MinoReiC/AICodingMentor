from ai_engine.services.analysis.analyzers.tree_sitter_factory import (
    create_tree_sitter_registry,
)


def test_factory_registers_all_supported_languages():
    registry = create_tree_sitter_registry()

    assert registry.supported_languages == [
        "cpp",
        "java",
        "javascript",
        "python",
    ]


def test_factory_returns_python_analyzer():
    registry = create_tree_sitter_registry()

    analyzer = registry.get("python")

    assert analyzer.language == "python"


def test_factory_returns_java_analyzer():
    registry = create_tree_sitter_registry()

    analyzer = registry.get("java")

    assert analyzer.language == "java"


def test_factory_returns_cpp_analyzer():
    registry = create_tree_sitter_registry()

    analyzer = registry.get("cpp")

    assert analyzer.language == "cpp"


def test_factory_returns_javascript_analyzer():
    registry = create_tree_sitter_registry()

    analyzer = registry.get("javascript")

    assert analyzer.language == "javascript"


def test_factory_analyzes_code_independently():
    registry = create_tree_sitter_registry()

    result = registry.analyze(
        language="python",
        code="def add(a, b):\n    return a + b\n",
        relative_path="main.py",
    )

    assert result.status == "success"
    assert result.language == "python"
    assert result.relative_path == "main.py"