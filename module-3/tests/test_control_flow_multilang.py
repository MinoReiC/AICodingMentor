
import pytest

from ai_engine.services.analysis.logic.control_flow_analyzer import (
    ControlFlowAnalyzer,
)
from ai_engine.services.analysis.logic.control_flow import (
    CFGNodeType,
    CFGEdgeType,
)


@pytest.fixture
def analyzer():
    return ControlFlowAnalyzer()


@pytest.mark.parametrize(
    "language, source",
    [
        (
            "python",
            """
def test():
    while x > 0:
        print(x)
""",
        ),
        (
            "java",
            """
class Main {
    void test() {
        while (x > 0) {
            System.out.println(x);
        }
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    while (x > 0) {
        print(x);
    }
}
""",
        ),
        (
            "javascript",
            """
function test() {
    while (x > 0) {
        console.log(x);
    }
}
""",
        ),
    ],
)
def test_while_loop_all_languages(analyzer, language, source):
    result = analyzer.analyze(source, language)
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONDITION
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.LOOP_BACK
        for edge in graph.edges
    )


@pytest.mark.parametrize(
    "language, source",
    [
        (
            "python",
            """
def test():
    for i in range(10):
        print(i)
""",
        ),
        (
            "java",
            """
class Main {
    void test() {
        for (int i = 0; i < 10; i++) {
            System.out.println(i);
        }
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    for (int i = 0; i < 10; i++) {
        print(i);
    }
}
""",
        ),
        (
            "javascript",
            """
function test() {
    for (let i = 0; i < 10; i++) {
        console.log(i);
    }
}
""",
        ),
    ],
)
def test_for_loop_all_languages(analyzer, language, source):
    result = analyzer.analyze(source, language)
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONDITION
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.LOOP_BACK
        for edge in graph.edges
    )


@pytest.mark.parametrize(
    "language, source",
    [
        (
            "java",
            """
class Main {
    void test() {
        for (int value : values) {
            System.out.println(value);
        }
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    for (int value : values) {
        print(value);
    }
}
""",
        ),
        (
            "javascript",
            """
function test() {
    for (const value of values) {
        console.log(value);
    }
}
""",
        ),
    ],
)
def test_for_each_all_languages(analyzer, language, source):
    result = analyzer.analyze(source, language)
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONDITION
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.LOOP_BACK
        for edge in graph.edges
    )


@pytest.mark.parametrize(
    "language, source",
    [
        (
            "python",
            """
def test():
    while x > 0:
        break
""",
        ),
        (
            "java",
            """
class Main {
    void test() {
        while (x > 0) {
            break;
        }
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    while (x > 0) {
        break;
    }
}
""",
        ),
        (
            "javascript",
            """
function test() {
    while (x > 0) {
        break;
    }
}
""",
        ),
    ],
)
def test_break_all_languages(analyzer, language, source):
    result = analyzer.analyze(source, language)
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.BREAK
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.BREAK
        for edge in graph.edges
    )


@pytest.mark.parametrize(
    "language, source",
    [
        (
            "python",
            """
def test():
    while x > 0:
        continue
""",
        ),
        (
            "java",
            """
class Main {
    void test() {
        while (x > 0) {
            continue;
        }
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    while (x > 0) {
        continue;
    }
}
""",
        ),
        (
            "javascript",
            """
function test() {
    while (x > 0) {
        continue;
    }
}
""",
        ),
    ],
)
def test_continue_all_languages(analyzer, language, source):
    result = analyzer.analyze(source, language)
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONTINUE
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.CONTINUE
        for edge in graph.edges
    )
