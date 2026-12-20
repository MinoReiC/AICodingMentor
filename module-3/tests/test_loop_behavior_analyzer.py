
import pytest

from ai_engine.services.analysis.logic.loop_structure_analyzer import (
    LoopStructureAnalyzer,
)
from ai_engine.services.analysis.logic.loop_behavior_analyzer import (
    LoopBehaviorAnalyzer,
)
from ai_engine.services.analysis.logic.loop_behavior import (
    LoopBehaviorType,
)


@pytest.fixture
def analyzers():
    return LoopStructureAnalyzer(), LoopBehaviorAnalyzer()


def analyze(source, language, analyzers):
    structure_analyzer, behavior_analyzer = analyzers

    loop_result = structure_analyzer.analyze(
        source=source,
        language=language,
    )

    return behavior_analyzer.analyze(loop_result)


def test_detect_constant_true(analyzers):
    result = analyze(
        """
while True:
    print("hello")
""",
        "python",
        analyzers,
    )

    assert result.constant_true_count == 1
    assert result.possibly_infinite_count == 1


def test_detect_constant_false(analyzers):
    result = analyze(
        """
while False:
    print("hello")
""",
        "python",
        analyzers,
    )

    assert result.constant_false_count == 1


def test_detect_true_loop_with_break(analyzers):
    result = analyze(
        """
while True:
    break
""",
        "python",
        analyzers,
    )

    assert result.constant_true_count == 1
    assert result.has_exit_count == 1
    assert result.possibly_infinite_count == 0


def test_detect_javascript_constant_true(analyzers):
    result = analyze(
        """
while (true) {
    console.log("hello");
}
""",
        "javascript",
        analyzers,
    )

    assert result.constant_true_count == 1


def test_detect_java_constant_false(analyzers):
    result = analyze(
        """
class Main {
    void test() {
        while (false) {
            System.out.println("hello");
        }
    }
}
""",
        "java",
        analyzers,
    )

    assert result.constant_false_count == 1


def test_unknown_condition_is_not_classified(analyzers):
    result = analyze(
        """
while (x > 0):
    x -= 1
""",
        "python",
        analyzers,
    )

    assert result.behavior_count == 0


def test_empty_source(analyzers):
    result = analyze("", "python", analyzers)

    assert result.behavior_count == 0
