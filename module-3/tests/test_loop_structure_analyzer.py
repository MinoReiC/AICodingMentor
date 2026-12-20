
import pytest

from ai_engine.services.analysis.logic.loop_structure import (
    LoopType,
    LoopControlType,
)
from ai_engine.services.analysis.logic.loop_structure_analyzer import (
    LoopStructureAnalyzer,
)


@pytest.fixture
def analyzer():
    return LoopStructureAnalyzer()


def test_detect_python_loops(analyzer):
    source = """
for i in range(10):
    while i > 0:
        i -= 1
"""

    result = analyzer.analyze(source, "python")

    assert result.loop_count == 2
    assert result.for_each_count == 1
    assert result.while_count == 1


def test_detect_java_loops(analyzer):
    source = """
class Main {
    void test() {
        for (int i = 0; i < 10; i++) {
            work();
        }

        for (String item : items) {
            work();
        }

        while (true) {
            break;
        }

        do {
            work();
        } while (true);
    }
}
"""

    result = analyzer.analyze(source, "java")

    assert result.loop_count == 4
    assert result.for_count == 1
    assert result.for_each_count == 1
    assert result.while_count == 1
    assert result.do_while_count == 1


def test_detect_cpp_loops(analyzer):
    source = """
int main() {
    for (int i = 0; i < 10; i++) {
        work();
    }

    for (int item : items) {
        work(item);
    }

    while (true) {
        break;
    }

    do {
        work();
    } while (true);
}
"""

    result = analyzer.analyze(source, "cpp")

    assert result.loop_count == 4
    assert result.for_count == 1
    assert result.for_each_count == 1
    assert result.while_count == 1
    assert result.do_while_count == 1


def test_detect_javascript_loops(analyzer):
    source = """
function test(items) {
    for (let i = 0; i < 10; i++) {
        work();
    }

    for (const item of items) {
        work(item);
    }

    for (const key in items) {
        work(key);
    }

    while (true) {
        break;
    }

    do {
        work();
    } while (true);
}
"""

    result = analyzer.analyze(source, "javascript")

    assert result.loop_count == 5
    assert result.for_count == 1
    assert result.for_each_count == 2
    assert result.while_count == 1
    assert result.do_while_count == 1


def test_detect_break_and_continue(analyzer):
    source = """
for i in range(10):
    if i == 5:
        break
    continue
"""

    result = analyzer.analyze(source, "python")

    assert result.break_count == 1
    assert result.continue_count == 1


def test_nested_loop_parent_relationship(analyzer):
    source = """
for i in range(10):
    while i > 0:
        for j in range(5):
            pass
"""

    result = analyzer.analyze(source, "python")

    assert result.loop_count == 3

    outer, middle, inner = result.loops

    assert outer.parent_id is None
    assert middle.parent_id == outer.loop_id
    assert inner.parent_id == middle.loop_id


def test_break_belongs_to_nearest_loop(analyzer):
    source = """
for i in range(10):
    while i > 0:
        break
    break
"""

    result = analyzer.analyze(source, "python")

    assert result.loop_count == 2
    assert result.break_count == 2

    outer, inner = result.loops

    break_statements = result.control_statements

    assert break_statements[0].parent_loop_id == inner.loop_id
    assert break_statements[1].parent_loop_id == outer.loop_id


def test_empty_source(analyzer):
    result = analyzer.analyze("", "python")

    assert result.loop_count == 0
    assert result.break_count == 0
    assert result.continue_count == 0


def test_unsupported_language(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze("for x in y: pass", "ruby")


def test_line_offset(analyzer):
    source = """
for i in range(10):
    pass
"""

    result = analyzer.analyze(
        source,
        "python",
        relative_path="main.py",
        line_offset=10,
    )

    assert result.loop_count == 1
    assert result.loops[0].location.start_line == 11
    assert result.loops[0].location.relative_path == "main.py"
