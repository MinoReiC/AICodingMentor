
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


def test_detect_python_function(analyzer):
    result = analyzer.analyze(
        """
def greet():
    print("hello")
""",
        "python",
    )

    assert result.graph_count == 1
    assert result.graphs[0].function_name == "greet"


def test_create_entry_and_exit_nodes(analyzer):
    result = analyzer.analyze(
        """
def greet():
    print("hello")
""",
        "python",
    )

    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.ENTRY
        for node in graph.nodes
    )

    assert any(
        node.node_type == CFGNodeType.EXIT
        for node in graph.nodes
    )


def test_detect_return_statement(analyzer):
    result = analyzer.analyze(
        """
def calculate():
    return 10
""",
        "python",
    )

    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.RETURN
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.RETURN
        for edge in graph.edges
    )


def test_detect_unreachable_after_return(analyzer):
    result = analyzer.analyze(
        """
def calculate():
    return 10
    print("unreachable")
""",
        "python",
    )

    assert result.unreachable_count >= 1


def test_detect_java_method(analyzer):
    result = analyzer.analyze(
        """
class Main {
    int calculate() {
        return 10;
    }
}
""",
        "java",
    )

    assert result.graph_count == 1
    assert result.graphs[0].function_name == "calculate"


def test_detect_cpp_function(analyzer):
    result = analyzer.analyze(
        """
int calculate() {
    return 10;
}
""",
        "cpp",
    )

    assert result.graph_count == 1


def test_detect_javascript_function(analyzer):
    result = analyzer.analyze(
        """
function calculate() {
    return 10;
}
""",
        "javascript",
    )

    assert result.graph_count == 1


def test_multiple_functions(analyzer):
    result = analyzer.analyze(
        """
def first():
    return 1

def second():
    return 2
""",
        "python",
    )

    assert result.graph_count == 2


def test_empty_source(analyzer):
    result = analyzer.analyze("", "python")

    assert result.graph_count == 0
    assert result.total_node_count == 0


def test_unsupported_language(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze("def hello(): pass", "ruby")


def test_line_offset(analyzer):
    result = analyzer.analyze(
        """
def calculate():
    return 10
""",
        "python",
        line_offset=10,
    )

    graph = result.graphs[0]

    assert all(
        node.location.start_line >= 10
        for node in graph.nodes
    )

def test_detect_if_condition(analyzer):
    source = """
def calculate(x):
    if x > 0:
        return 1
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONDITION
        for node in graph.nodes
    )


def test_detect_true_and_false_edges(analyzer):
    source = """
def calculate(x):
    if x > 0:
        return 1
    else:
        return -1
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    edge_types = {edge.edge_type for edge in graph.edges}

    assert CFGEdgeType.TRUE in edge_types
    assert CFGEdgeType.FALSE in edge_types


def test_both_if_branches_return(analyzer):
    source = """
def calculate(x):
    if x > 0:
        return 1
    else:
        return -1
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    return_nodes = [
        node for node in graph.nodes
        if node.node_type == CFGNodeType.RETURN
    ]

    assert len(return_nodes) == 2

    return_edges = [
        edge for edge in graph.edges
        if edge.edge_type == CFGEdgeType.RETURN
    ]

    assert len(return_edges) == 2


def test_statement_after_if_else(analyzer):
    source = """
def calculate(x):
    if x > 0:
        print("positive")
    else:
        print("negative")

    return 0
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.RETURN
        for node in graph.nodes
    )


def test_if_without_else(analyzer):
    source = """
def calculate(x):
    if x > 0:
        return 1

    return 0
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    return_nodes = [
        node for node in graph.nodes
        if node.node_type == CFGNodeType.RETURN
    ]

    assert len(return_nodes) == 2


def test_nested_if(analyzer):
    source = """
def calculate(x):
    if x > 0:
        if x > 10:
            return 2
        else:
            return 1
    else:
        return 0
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    conditions = [
        node for node in graph.nodes
        if node.node_type == CFGNodeType.CONDITION
    ]

    assert len(conditions) == 2


def test_detect_while_loop(analyzer):
    source = """
def test():
    while x > 0:
        print(x)
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONDITION
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.LOOP_BACK
        for edge in graph.edges
    )


def test_detect_for_loop(analyzer):
    source = """
def test():
    for i in range(10):
        print(i)
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    assert any(
        edge.edge_type == CFGEdgeType.LOOP_BACK
        for edge in graph.edges
    )


def test_detect_break(analyzer):
    source = """
def test():
    while x > 0:
        if x == 5:
            break
        x -= 1
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.BREAK
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.BREAK
        for edge in graph.edges
    )


def test_detect_continue(analyzer):
    source = """
def test():
    while x > 0:
        if x == 5:
            continue
        x -= 1
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    assert any(
        node.node_type == CFGNodeType.CONTINUE
        for node in graph.nodes
    )

    assert any(
        edge.edge_type == CFGEdgeType.CONTINUE
        for edge in graph.edges
    )


def test_nested_loops(analyzer):
    source = """
def test():
    for i in range(3):
        while x > 0:
            break
"""
    result = analyzer.analyze(source, "python")
    graph = result.graphs[0]

    conditions = [
        node for node in graph.nodes
        if node.node_type == CFGNodeType.CONDITION
    ]

    assert len(conditions) == 2
