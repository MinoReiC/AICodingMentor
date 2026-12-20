
import pytest

from ai_engine.services.analysis.logic.condition_analyzer import (
    ConditionAnalyzer,
)
from ai_engine.services.analysis.logic.condition_analysis import (
    ConditionType,
)


@pytest.fixture
def analyzer():
    return ConditionAnalyzer()


def test_detect_python_comparison(analyzer):
    result = analyzer.analyze(
        """
if age >= 18:
    print("adult")
""",
        "python",
    )

    assert result.comparison_count >= 1


def test_detect_python_logical_operator(analyzer):
    result = analyzer.analyze(
        """
if age >= 18 and active:
    print("allowed")
""",
        "python",
    )

    assert result.logical_count >= 1
    assert result.comparison_count >= 1


def test_detect_python_boolean_literal(analyzer):
    result = analyzer.analyze(
        """
if True:
    print("yes")
""",
        "python",
    )

    assert result.boolean_literal_count >= 1
    assert result.constant_count >= 1


def test_detect_java_comparison(analyzer):
    result = analyzer.analyze(
        """
class Main {
    void test(int age) {
        if (age >= 18) {
            System.out.println("adult");
        }
    }
}
""",
        "java",
    )

    assert result.comparison_count >= 1


def test_detect_java_logical_operator(analyzer):
    result = analyzer.analyze(
        """
class Main {
    void test(int age, boolean active) {
        if (age >= 18 && active) {
            System.out.println("allowed");
        }
    }
}
""",
        "java",
    )

    assert result.logical_count >= 1
    assert result.comparison_count >= 1


def test_detect_cpp_comparison(analyzer):
    result = analyzer.analyze(
        """
int main() {
    int age = 20;
    if (age >= 18) {
        return 1;
    }
}
""",
        "cpp",
    )

    assert result.comparison_count >= 1


def test_detect_cpp_logical_operator(analyzer):
    result = analyzer.analyze(
        """
int main() {
    int age = 20;
    bool active = true;
    if (age >= 18 && active) {
        return 1;
    }
}
""",
        "cpp",
    )

    assert result.logical_count >= 1


def test_detect_javascript_comparison(analyzer):
    result = analyzer.analyze(
        """
const age = 20;
if (age >= 18) {
    console.log("adult");
}
""",
        "javascript",
    )

    assert result.comparison_count >= 1


def test_detect_javascript_logical_operator(analyzer):
    result = analyzer.analyze(
        """
const age = 20;
const active = true;

if (age >= 18 && active) {
    console.log("allowed");
}
""",
        "javascript",
    )

    assert result.logical_count >= 1


def test_detect_nested_conditions(analyzer):
    result = analyzer.analyze(
        """
if age >= 18 and active:
    print("allowed")
""",
        "python",
    )

    assert result.condition_count >= 2


def test_detect_unary_condition(analyzer):
    result = analyzer.analyze(
        """
if not active:
    print("inactive")
""",
        "python",
    )

    assert result.unary_count >= 1


def test_empty_source(analyzer):
    result = analyzer.analyze("", "python")

    assert result.condition_count == 0


def test_unsupported_language(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze("if True: pass", "ruby")


def test_line_offset(analyzer):
    result = analyzer.analyze(
        """
if age >= 18:
    print("adult")
""",
        "python",
        line_offset=10,
    )

    assert result.condition_count >= 1
    assert all(
        item.location.start_line >= 10
        for item in result.conditions
    )
