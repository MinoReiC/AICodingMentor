
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ai_engine.schemas.code_analysis import CodeLocation


class CFGNodeType(str, Enum):
    """Types of nodes in a Control Flow Graph."""

    ENTRY = "entry"
    EXIT = "exit"

    STATEMENT = "statement"
    CONDITION = "condition"

    RETURN = "return"
    BREAK = "break"
    CONTINUE = "continue"

    SWITCH = "switch"
    CASE = "case"
    DEFAULT = "default"

    THROW = "throw"

    TRY = "try"
    CATCH = "catch"
    FINALLY = "finally"

    MERGE = "merge"


class CFGEdgeType(str, Enum):
    """Types of control-flow edges."""

    NEXT = "next"

    TRUE = "true"
    FALSE = "false"

    LOOP_BACK = "loop_back"

    BREAK = "break"
    CONTINUE = "continue"
    RETURN = "return"

    CASE = "case"
    DEFAULT = "default"

    EXCEPTION = "exception"
    FINALLY = "finally"

    THROW = "throw"


@dataclass
class CFGNode:
    """A node representing an operation in the CFG."""

    node_id: str
    node_type: CFGNodeType

    location: Optional[CodeLocation] = None
    text: Optional[str] = None

    @property
    def line(self) -> Optional[int]:
        if self.location is None:
            return None

        return self.location.start_line

    @property
    def column(self) -> Optional[int]:
        if self.location is None:
            return None

        return self.location.start_column


@dataclass
class CFGEdge:
    """A directed edge between two CFG nodes."""

    source_id: str
    target_id: str

    edge_type: CFGEdgeType = CFGEdgeType.NEXT

    label: Optional[str] = None


@dataclass
class ControlFlowGraph:
    """Control Flow Graph representing one function."""

    nodes: list[CFGNode] = field(default_factory=list)
    edges: list[CFGEdge] = field(default_factory=list)

    entry_node_id: Optional[str] = None
    exit_node_id: Optional[str] = None
    function_name: Optional[str] = None

    @property
    def node_count(self) -> int:
        return len(self.nodes)

    @property
    def edge_count(self) -> int:
        return len(self.edges)

    @property
    def node_ids(self) -> set[str]:
        return {
            node.node_id
            for node in self.nodes
        }

    @property
    def entry_node(self) -> Optional[CFGNode]:
        return self.get_node(self.entry_node_id)

    @property
    def exit_node(self) -> Optional[CFGNode]:
        return self.get_node(self.exit_node_id)

    def get_node(
        self,
        node_id: Optional[str],
    ) -> Optional[CFGNode]:

        if node_id is None:
            return None

        for node in self.nodes:
            if node.node_id == node_id:
                return node

        return None

    def get_outgoing_edges(
        self,
        node_id: str,
    ) -> list[CFGEdge]:

        return [
            edge
            for edge in self.edges
            if edge.source_id == node_id
        ]

    def get_incoming_edges(
        self,
        node_id: str,
    ) -> list[CFGEdge]:

        return [
            edge
            for edge in self.edges
            if edge.target_id == node_id
        ]

    def get_successors(
        self,
        node_id: str,
    ) -> list[CFGNode]:

        result: list[CFGNode] = []

        for edge in self.get_outgoing_edges(node_id):
            node = self.get_node(edge.target_id)

            if node is not None:
                result.append(node)

        return result

    def get_predecessors(
        self,
        node_id: str,
    ) -> list[CFGNode]:

        result: list[CFGNode] = []

        for edge in self.get_incoming_edges(node_id):
            node = self.get_node(edge.source_id)

            if node is not None:
                result.append(node)

        return result

    def validate(self) -> list[str]:
        """Return structural CFG validation errors."""

        errors: list[str] = []
        node_ids = self.node_ids

        if self.entry_node_id is None:
            errors.append("Missing entry node.")

        elif self.entry_node_id not in node_ids:
            errors.append("Entry node does not exist.")

        if self.exit_node_id is None:
            errors.append("Missing exit node.")

        elif self.exit_node_id not in node_ids:
            errors.append("Exit node does not exist.")

        if len(node_ids) != len(self.nodes):
            errors.append("Duplicate node IDs detected.")

        for edge in self.edges:

            if edge.source_id not in node_ids:
                errors.append(
                    f"Unknown edge source: {edge.source_id}"
                )

            if edge.target_id not in node_ids:
                errors.append(
                    f"Unknown edge target: {edge.target_id}"
                )

        return errors

    def reachable_node_ids(self) -> set[str]:
        """Find nodes reachable from the entry node."""

        if self.entry_node_id not in self.node_ids:
            return set()

        visited: set[str] = set()
        stack = [self.entry_node_id]

        while stack:

            current_id = stack.pop()

            if current_id in visited:
                continue

            visited.add(current_id)

            for edge in self.get_outgoing_edges(current_id):

                if edge.target_id not in visited:
                    stack.append(edge.target_id)

        return visited

    def unreachable_nodes(self) -> list[CFGNode]:
        """Return graph nodes unreachable from entry."""

        reachable = self.reachable_node_ids()

        return [
            node
            for node in self.nodes
            if node.node_id not in reachable
        ]


@dataclass
class ControlFlowAnalysisResult:
    """Result of control-flow analysis across functions."""

    graphs: list[ControlFlowGraph] = field(default_factory=list)

    unreachable_nodes: list[CFGNode] = field(
        default_factory=list
    )

    @property
    def graph_count(self) -> int:
        return len(self.graphs)

    @property
    def total_node_count(self) -> int:
        return sum(
            graph.node_count
            for graph in self.graphs
        )

    @property
    def total_edge_count(self) -> int:
        return sum(
            graph.edge_count
            for graph in self.graphs
        )

    @property
    def unreachable_count(self) -> int:
        return len(self.unreachable_nodes)

    @property
    def validation_errors(self) -> list[str]:
        errors: list[str] = []

        for graph in self.graphs:

            for error in graph.validate():
                errors.append(
                    f"{graph.function_name or '<anonymous>'}: {error}"
                )

        return errors

    @property
    def is_valid(self) -> bool:
        return not self.validation_errors
