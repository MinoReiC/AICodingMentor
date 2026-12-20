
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
            "java",
            """
class Main {
    void test() {
        do {
            x--;
        } while (x > 0);
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    do {
        x--;
    } while (x > 0);
}
""",
        ),
        (
            "javascript",
            """
function test() {
    do {
        x--;
    } while (x > 0);
}
""",
        ),
    ],
)
def test_detect_do_while(analyzer, language, source):
    result = analyzer.analyze(source, language)
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONDITION
        and node.text == "(x > 0)"
        for node in graph.nodes
    )

    assert any(
        node.text == "DO_BODY"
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
        do {
            x--;
        } while (x > 0);
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    do {
        x--;
    } while (x > 0);
}
""",
        ),
        (
            "javascript",
            """
function test() {
    do {
        x--;
    } while (x > 0);
}
""",
        ),
    ],
)
def test_do_while_executes_body_before_condition(
    analyzer,
    language,
    source,
):
    result = analyzer.analyze(source, language)
    graph = result.graphs[0]

    body_entry = next(
        node for node in graph.nodes
        if node.text == "DO_BODY"
    )

    condition = next(
        node for node in graph.nodes
        if node.node_type == CFGNodeType.CONDITION
    )

    entry_edges = [
        edge for edge in graph.edges
        if edge.target_id == body_entry.node_id
    ]

    assert entry_edges

    assert not any(
        edge.source_id == graph.entry_node_id
        and edge.target_id == condition.node_id
        for edge in graph.edges
    )


def test_do_while_continue_targets_condition(analyzer):
    source = """
function test() {
    do {
        if (x > 5) {
            continue;
        }
        x--;
    } while (x > 0);
}
"""

    result = analyzer.analyze(source, "javascript")
    graph = result.graphs[0]

    continue_node = next(
        node for node in graph.nodes
        if node.node_type == CFGNodeType.CONTINUE
    )

    condition = next(
        node for node in graph.nodes
        if node.node_type == CFGNodeType.CONDITION
    )

    assert any(
        edge.source_id == continue_node.node_id
        and edge.target_id == condition.node_id
        and edge.edge_type == CFGEdgeType.CONTINUE
        for edge in graph.edges
    )
