
import pytest

from ai_engine.services.analysis.logic.control_flow import (
    CFGEdgeType,
    CFGNodeType,
)
from ai_engine.services.analysis.logic.control_flow_analyzer import (
    ControlFlowAnalyzer,
)


@pytest.fixture
def analyzer():
    return ControlFlowAnalyzer()


def analyze_code(analyzer, source, language):
    result = analyzer.analyze(
        source=source,
        language=language,
    )

    assert result.graph_count >= 1

    return result.graphs[0]


def nodes_of_type(graph, node_type):
    return [
        node
        for node in graph.nodes
        if node.node_type == node_type
    ]


def edges_of_type(graph, edge_type):
    return [
        edge
        for edge in graph.edges
        if edge.edge_type == edge_type
    ]


def has_edge(graph, source_id, target_id, edge_type):
    return any(
        edge.source_id == source_id
        and edge.target_id == target_id
        and edge.edge_type == edge_type
        for edge in graph.edges
    )


# =========================================================
# 1. BASIC TRY / CATCH / FINALLY
# =========================================================

@pytest.mark.parametrize(
    "language,source",
    [
        (
            "python",
            """
def test():
    try:
        x = 10
    except Exception:
        x = 20
    finally:
        x = 30
""",
        ),
        (
            "java",
            """
class Demo {
    void test() {
        try {
            int x = 10;
        } catch (Exception e) {
            int x = 20;
        } finally {
            int x = 30;
        }
    }
}
""",
        ),
        (
            "cpp",
            """
void test() {
    try {
        int x = 10;
    } catch (...) {
        int y = 20;
    }
}
""",
        ),
        (
            "javascript",
            """
function test() {
    try {
        let x = 10;
    } catch (e) {
        let y = 20;
    } finally {
        let z = 30;
    }
}
""",
        ),
    ],
)
def test_try_catch_finally_nodes(
    analyzer,
    language,
    source,
):
    graph = analyze_code(
        analyzer,
        source,
        language,
    )

    assert nodes_of_type(
        graph,
        CFGNodeType.TRY,
    )

    assert nodes_of_type(
        graph,
        CFGNodeType.CATCH,
    )

    if language != "cpp":
        assert nodes_of_type(
            graph,
            CFGNodeType.FINALLY,
        )


# =========================================================
# 2. PYTHON RAISE
# =========================================================

def test_python_raise_creates_throw_node(analyzer):
    source = """
def test():
    raise ValueError("Something went wrong")
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    throw_nodes = nodes_of_type(
        graph,
        CFGNodeType.THROW,
    )

    assert len(throw_nodes) == 1

    assert "raise" in throw_nodes[0].text


# =========================================================
# 3. JAVA THROW
# =========================================================

def test_java_throw_creates_throw_node(analyzer):
    source = """
class Demo {
    void test() {
        throw new RuntimeException();
    }
}
"""

    graph = analyze_code(
        analyzer,
        source,
        "java",
    )

    throw_nodes = nodes_of_type(
        graph,
        CFGNodeType.THROW,
    )

    assert len(throw_nodes) == 1

    assert "throw" in throw_nodes[0].text


# =========================================================
# 4. CPP THROW
# =========================================================

def test_cpp_throw_creates_throw_node(analyzer):
    source = """
void test() {
    throw 10;
}
"""

    graph = analyze_code(
        analyzer,
        source,
        "cpp",
    )

    throw_nodes = nodes_of_type(
        graph,
        CFGNodeType.THROW,
    )

    assert len(throw_nodes) == 1


# =========================================================
# 5. JAVASCRIPT THROW
# =========================================================

def test_javascript_throw_creates_throw_node(analyzer):
    source = """
function test() {
    throw new Error("Something went wrong");
}
"""

    graph = analyze_code(
        analyzer,
        source,
        "javascript",
    )

    throw_nodes = nodes_of_type(
        graph,
        CFGNodeType.THROW,
    )

    assert len(throw_nodes) == 1


# =========================================================
# 6. EXCEPTION EDGE
# =========================================================

def test_python_raise_connects_to_except(analyzer):
    source = """
def test():
    try:
        raise ValueError("error")
    except ValueError:
        print("caught")
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    throw_nodes = nodes_of_type(
        graph,
        CFGNodeType.THROW,
    )

    catch_nodes = nodes_of_type(
        graph,
        CFGNodeType.CATCH,
    )

    assert len(throw_nodes) == 1
    assert len(catch_nodes) == 1

    assert has_edge(
        graph,
        throw_nodes[0].node_id,
        catch_nodes[0].node_id,
        CFGEdgeType.EXCEPTION,
    )


# =========================================================
# 7. MULTIPLE EXCEPT HANDLERS
# =========================================================

def test_python_multiple_except_handlers(analyzer):
    source = """
def test():
    try:
        raise ValueError("error")
    except ValueError:
        print("value error")
    except TypeError:
        print("type error")
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    catch_nodes = nodes_of_type(
        graph,
        CFGNodeType.CATCH,
    )

    assert len(catch_nodes) == 2

    exception_edges = edges_of_type(
        graph,
        CFGEdgeType.EXCEPTION,
    )

    assert len(exception_edges) >= 2


# =========================================================
# 8. JAVA MULTIPLE CATCH HANDLERS
# =========================================================

def test_java_multiple_catch_handlers(analyzer):
    source = """
class Demo {
    void test() {
        try {
            throw new RuntimeException();
        } catch (IllegalArgumentException e) {
            System.out.println("A");
        } catch (RuntimeException e) {
            System.out.println("B");
        }
    }
}
"""

    graph = analyze_code(
        analyzer,
        source,
        "java",
    )

    catch_nodes = nodes_of_type(
        graph,
        CFGNodeType.CATCH,
    )

    assert len(catch_nodes) == 2


# =========================================================
# 9. FINALLY FLOW
# =========================================================

def test_finally_has_incoming_and_outgoing_edges(analyzer):
    source = """
def test():
    try:
        x = 10
    except Exception:
        x = 20
    finally:
        x = 30
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    finally_nodes = nodes_of_type(
        graph,
        CFGNodeType.FINALLY,
    )

    assert len(finally_nodes) == 1

    finally_node = finally_nodes[0]

    incoming = graph.get_incoming_edges(
        finally_node.node_id
    )

    outgoing = graph.get_outgoing_edges(
        finally_node.node_id
    )

    assert incoming
    assert outgoing


# =========================================================
# 10. UNHANDLED EXCEPTION
# =========================================================

def test_unhandled_python_raise_reaches_function_exit(analyzer):
    source = """
def test():
    raise RuntimeError("unhandled")
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    throw_nodes = nodes_of_type(
        graph,
        CFGNodeType.THROW,
    )

    assert len(throw_nodes) == 1

    assert has_edge(
        graph,
        throw_nodes[0].node_id,
        graph.exit_node_id,
        CFGEdgeType.THROW,
    )


# =========================================================
# 11. NESTED TRY
# =========================================================

def test_nested_try_creates_multiple_try_nodes(analyzer):
    source = """
def test():
    try:
        try:
            raise ValueError("inner")
        except ValueError:
            print("inner caught")
    except Exception:
        print("outer caught")
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    try_nodes = nodes_of_type(
        graph,
        CFGNodeType.TRY,
    )

    catch_nodes = nodes_of_type(
        graph,
        CFGNodeType.CATCH,
    )

    assert len(try_nodes) == 2
    assert len(catch_nodes) == 2


# =========================================================
# 12. NORMAL FLOW AFTER TRY
# =========================================================

def test_normal_flow_continues_after_try(analyzer):
    source = """
def test():
    try:
        x = 10
    except Exception:
        x = 20

    y = 30
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    assert any(
        node.text == "y = 30"
        for node in graph.nodes
    )


# =========================================================
# 13. CFG VALIDATION
# =========================================================

def test_exception_graph_is_valid(analyzer):
    source = """
def test():
    try:
        raise ValueError("error")
    except ValueError:
        print("caught")
    finally:
        print("finished")
"""

    graph = analyze_code(
        analyzer,
        source,
        "python",
    )

    errors = graph.validate()

    assert errors == []


def test_nested_try_without_inner_catch_reaches_outer_catch(analyzer):
    source = """
def test():
    try:
        try:
            raise ValueError("inner")
        finally:
            print("inner finally")
    except Exception:
        print("outer caught")
"""

    graph = analyze_code(analyzer, source, "python")

    throw_nodes = nodes_of_type(graph, CFGNodeType.THROW)
    catch_nodes = nodes_of_type(graph, CFGNodeType.CATCH)

    assert len(throw_nodes) == 1
    assert len(catch_nodes) == 1

    assert has_edge(
        graph,
        throw_nodes[0].node_id,
        catch_nodes[0].node_id,
        CFGEdgeType.EXCEPTION,
    )


def test_raise_inside_try_reaches_finally(analyzer):
    source = """
def test():
    try:
        raise ValueError("error")
    finally:
        print("cleanup")
"""

    graph = analyze_code(analyzer, source, "python")

    throw_nodes = nodes_of_type(graph, CFGNodeType.THROW)
    finally_nodes = nodes_of_type(graph, CFGNodeType.FINALLY)

    assert len(throw_nodes) == 1
    assert len(finally_nodes) == 1

    assert has_edge(
        graph,
        throw_nodes[0].node_id,
        finally_nodes[0].node_id,
        CFGEdgeType.FINALLY,
    )
def test_return_inside_try_reaches_finally(analyzer):
    source = """
def test():
    try:
        return 1
    finally:
        print("cleanup")
"""
    graph = analyze_code(analyzer, source, "python")

    return_nodes = nodes_of_type(graph, CFGNodeType.RETURN)
    finally_nodes = nodes_of_type(graph, CFGNodeType.FINALLY)

    assert len(return_nodes) == 1
    assert len(finally_nodes) == 1
    assert has_edge(
        graph,
        return_nodes[0].node_id,
        finally_nodes[0].node_id,
        CFGEdgeType.FINALLY,
    )


def test_break_inside_try_reaches_finally(analyzer):
    source = """
def test():
    while True:
        try:
            break
        finally:
            print("cleanup")
"""
    graph = analyze_code(analyzer, source, "python")

    break_nodes = nodes_of_type(graph, CFGNodeType.BREAK)
    finally_nodes = nodes_of_type(graph, CFGNodeType.FINALLY)

    assert len(break_nodes) == 1
    assert len(finally_nodes) == 1
    assert has_edge(
        graph,
        break_nodes[0].node_id,
        finally_nodes[0].node_id,
        CFGEdgeType.FINALLY,
    )


def test_continue_inside_try_reaches_finally(analyzer):
    source = """
def test():
    while True:
        try:
            continue
        finally:
            print("cleanup")
"""
    graph = analyze_code(analyzer, source, "python")

    continue_nodes = nodes_of_type(graph, CFGNodeType.CONTINUE)
    finally_nodes = nodes_of_type(graph, CFGNodeType.FINALLY)

    assert len(continue_nodes) == 1
    assert len(finally_nodes) == 1
    assert has_edge(
        graph,
        continue_nodes[0].node_id,
        finally_nodes[0].node_id,
        CFGEdgeType.FINALLY,
    )