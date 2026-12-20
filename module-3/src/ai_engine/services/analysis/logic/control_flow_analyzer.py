
from __future__ import annotations

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation

from .control_flow import (
    CFGEdge,
    CFGEdgeType,
    CFGNode,
    CFGNodeType,
    ControlFlowAnalysisResult,
    ControlFlowGraph,
)


class ControlFlowAnalyzer:
    """Build control-flow graphs using Tree-sitter."""

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    FUNCTION_NODE_TYPES = {
        "function_definition",
        "function_declaration",
        "method_declaration",
        "constructor_declaration",
        "function_expression",
        "arrow_function",
    }

    RETURN_NODE_TYPES = {
        "return_statement",
    }

    BREAK_NODE_TYPES = {
        "break_statement",
    }

    CONTINUE_NODE_TYPES = {
        "continue_statement",
    }

    LOOP_NODE_TYPES = {
        "while_statement",
        "for_statement",
        "enhanced_for_statement",
        "for_range_loop",
        "for_in_statement",
        "do_statement",
    }

    SWITCH_NODE_TYPES = {
        "switch_statement",
        "switch_expression",
    }

    MATCH_NODE_TYPES = {
        "match_statement",
    }

    SWITCH_CASE_NODE_TYPES = {
        "switch_block_statement_group",
        "case_statement",
        "switch_case",
        "switch_default",
    }

    MATCH_CASE_NODE_TYPES = {
        "case_clause",
    }

    TRY_NODE_TYPES = {
        "try_statement",
    }

    CATCH_NODE_TYPES = {
        "catch_clause",
        "except_clause",
    }

    FINALLY_NODE_TYPES = {
        "finally_clause",
    }

    THROW_NODE_TYPES = {
        "throw_statement",
        "raise_statement",
    }

    BLOCK_NODE_TYPES = {
        "block",
        "statement_block",
        "compound_statement",
    }

    STATEMENT_NODE_TYPES = {
        "expression_statement",
        "assignment",
        "augmented_assignment",
        "assignment_expression",
        "augmented_assignment_expression",
        "variable_declaration",
        "lexical_declaration",
        "local_variable_declaration",
        "declaration",
        "update_expression",
        "call_expression",
        "call",
    }

    def __init__(self) -> None:
        self._next_node_id = 1
        self._exception_targets: list[list[CFGNode]] = []
        self._finally_targets: list[CFGNode] = []
        self._finally_continuations: list[
            list[tuple[CFGNode, CFGEdgeType]]
        ] = []

    # =========================================================
    # PUBLIC API
    # =========================================================

    def analyze(
        self,
        source: str,
        language: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> ControlFlowAnalysisResult:

        self._finally_continuations.clear()
        normalized_language = language.strip().lower()

        if normalized_language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        if line_offset < 1:
            raise ValueError(
                "line_offset must be greater than or equal to 1"
            )

        if not source or not source.strip():
            return ControlFlowAnalysisResult()

        source_bytes = source.encode("utf-8")

        pack = Pack.default()
        parser = pack.parser(normalized_language)
        tree = parser.parse(source_bytes)

        self._next_node_id = 1
        self._exception_targets.clear()
        self._finally_targets.clear()
        self._finally_continuations.clear()
        
        graphs: list[ControlFlowGraph] = []
        unreachable_nodes: list[CFGNode] = []

        functions = self._find_functions(tree.root_node)

        for function in functions:
            graph, unreachable = self._build_function_graph(
                function=function,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
            )

            graphs.append(graph)
            unreachable_nodes.extend(unreachable)

        return ControlFlowAnalysisResult(
            graphs=graphs,
            unreachable_nodes=unreachable_nodes,
        )

    # =========================================================
    # FUNCTION DISCOVERY
    # =========================================================

    def _find_functions(
        self,
        root: Node,
    ) -> list[Node]:

        functions: list[Node] = []

        def visit(node: Node) -> None:
            if node.type in self.FUNCTION_NODE_TYPES:
                functions.append(node)

            for child in node.named_children:
                visit(child)

        visit(root)

        return functions

    # =========================================================
    # FUNCTION GRAPH
    # =========================================================

    def _build_function_graph(
        self,
        function: Node,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
    ) -> tuple[ControlFlowGraph, list[CFGNode]]:

        nodes: list[CFGNode] = []
        edges: list[CFGEdge] = []
        unreachable: list[CFGNode] = []

        entry = self._create_node(
            CFGNodeType.ENTRY,
            function,
            source_bytes,
            relative_path,
            line_offset,
            text="ENTRY",
        )

        exit_node = self._create_node(
            CFGNodeType.EXIT,
            function,
            source_bytes,
            relative_path,
            line_offset,
            text="EXIT",
        )

        nodes.extend([entry, exit_node])

        body = self._get_function_body(function)

        if body is not None:
            statements = self._get_branch_statements(body)

            pending = self._build_sequence(
                statements=statements,
                incoming=[(entry, CFGEdgeType.NEXT)],
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=[],
            )

            self._connect(
                pending,
                exit_node,
                edges,
            )

        else:
            self._connect(
                [(entry, CFGEdgeType.NEXT)],
                exit_node,
                edges,
            )

        graph = ControlFlowGraph(
            nodes=nodes,
            edges=edges,
            entry_node_id=entry.node_id,
            exit_node_id=exit_node.node_id,
            function_name=self._function_name(
                function,
                source_bytes,
            ),
        )

        return graph, unreachable

    # =========================================================
    # SEQUENCE BUILDER
    # =========================================================

    def _build_sequence(
        self,
        statements: list[Node],
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        nodes: list[CFGNode],
        edges: list[CFGEdge],
        unreachable: list[CFGNode],
        exit_node: CFGNode,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        loop_stack: list[tuple[CFGNode, CFGNode]],
    ) -> list[tuple[CFGNode, CFGEdgeType]]:

        pending = incoming

        for statement in statements:

            # ---------------------------------------------
            # UNREACHABLE
            # ---------------------------------------------

            if not pending:
                unreachable_node = self._create_node(
                    CFGNodeType.STATEMENT,
                    statement,
                    source_bytes,
                    relative_path,
                    line_offset,
                    text=self._node_text(
                        statement,
                        source_bytes,
                    ),
                )

                unreachable.append(unreachable_node)
                continue

            # ---------------------------------------------
            # THROW / RAISE
            # ---------------------------------------------

            if statement.type in self.THROW_NODE_TYPES:
                throw_node = self._create_node(
                    CFGNodeType.THROW,
                    statement,
                    source_bytes,
                    relative_path,
                    line_offset,
                    text=self._node_text(
                        statement,
                        source_bytes,
                    ),
                )

                nodes.append(throw_node)

                self._connect(
                    pending,
                    throw_node,
                    edges,
                )

                # Route exception to the nearest active handlers.
                # Skip nested try blocks that have no catch handlers.
                active_targets = next(
                    (
                        targets
                        for targets in reversed(self._exception_targets)
                        if targets
                    ),
                    [],
                )

                if active_targets:
                    for target in active_targets:
                        edges.append(
                            CFGEdge(
                                source_id=throw_node.node_id,
                                target_id=target.node_id,
                                edge_type=CFGEdgeType.EXCEPTION,
                            )
                        )
                else:
                    edges.append(
                        CFGEdge(
                            source_id=throw_node.node_id,
                            target_id=exit_node.node_id,
                            edge_type=CFGEdgeType.THROW,
                        )
                    )

                # An exception must pass through the innermost
                # active finally block before normal propagation.
                if self._finally_targets:
                    finally_target = self._finally_targets[-1]

                    edges.append(
                        CFGEdge(
                            source_id=throw_node.node_id,
                            target_id=finally_target.node_id,
                            edge_type=CFGEdgeType.FINALLY,
                        )
                    )

                pending = []
                continue

            # ---------------------------------------------
            # RETURN
            # ---------------------------------------------

            if statement.type in self.RETURN_NODE_TYPES:
                return_node = self._create_node(
                    CFGNodeType.RETURN,
                    statement,
                    source_bytes,
                    relative_path,
                    line_offset,
                    text=self._node_text(statement, source_bytes),
                )
                nodes.append(return_node)
                self._connect(pending, return_node, edges)

                if self._finally_targets:
                    finally_target = self._finally_targets[-1]

                    edges.append(
                        CFGEdge(
                            source_id=return_node.node_id,
                            target_id=finally_target.node_id,
                            edge_type=CFGEdgeType.FINALLY,
                        )
                    )

                    if self._finally_continuations:
                        self._finally_continuations[-1].append(
                            (exit_node, CFGEdgeType.RETURN)
                        )
                else:
                    edges.append(
                        CFGEdge(
                            source_id=return_node.node_id,
                            target_id=exit_node.node_id,
                            edge_type=CFGEdgeType.RETURN,
                        )
                    )

                pending = []
                continue

            # ---------------------------------------------
            # BREAK
            # ---------------------------------------------

            if statement.type in self.BREAK_NODE_TYPES:
                break_node = self._create_node(
                    CFGNodeType.BREAK,
                    statement,
                    source_bytes,
                    relative_path,
                    line_offset,
                    text=self._node_text(statement, source_bytes),
                )
                nodes.append(break_node)
                self._connect(pending, break_node, edges)

                if loop_stack:
                    break_target, _ = loop_stack[-1]

                    if self._finally_targets:
                        finally_target = self._finally_targets[-1]

                        edges.append(
                            CFGEdge(
                                source_id=break_node.node_id,
                                target_id=finally_target.node_id,
                                edge_type=CFGEdgeType.FINALLY,
                            )
                        )

                        if self._finally_continuations:
                            self._finally_continuations[-1].append(
                                (break_target, CFGEdgeType.BREAK)
                            )
                    else:
                        edges.append(
                            CFGEdge(
                                source_id=break_node.node_id,
                                target_id=break_target.node_id,
                                edge_type=CFGEdgeType.BREAK,
                            )
                        )

                pending = []
                continue

            # ---------------------------------------------
            # CONTINUE
            # ---------------------------------------------

            if statement.type in self.CONTINUE_NODE_TYPES:
                continue_node = self._create_node(
                    CFGNodeType.CONTINUE,
                    statement,
                    source_bytes,
                    relative_path,
                    line_offset,
                    text=self._node_text(statement, source_bytes),
                )
                nodes.append(continue_node)
                self._connect(pending, continue_node, edges)

                if loop_stack:
                    _, continue_target = loop_stack[-1]

                    if self._finally_targets:
                        finally_target = self._finally_targets[-1]

                        edges.append(
                            CFGEdge(
                                source_id=continue_node.node_id,
                                target_id=finally_target.node_id,
                                edge_type=CFGEdgeType.FINALLY,
                            )
                        )

                        if self._finally_continuations:
                            self._finally_continuations[-1].append(
                                (continue_target, CFGEdgeType.CONTINUE)
                            )
                    else:
                        edges.append(
                            CFGEdge(
                                source_id=continue_node.node_id,
                                target_id=continue_target.node_id,
                                edge_type=CFGEdgeType.CONTINUE,
                            )
                        )

                pending = []
                continue
            # ---------------------------------------------
            # IF / ELSE
            # ---------------------------------------------

            if statement.type == "if_statement":
                pending = self._build_if(
                    statement=statement,
                    incoming=pending,
                    nodes=nodes,
                    edges=edges,
                    unreachable=unreachable,
                    exit_node=exit_node,
                    source_bytes=source_bytes,
                    relative_path=relative_path,
                    line_offset=line_offset,
                    loop_stack=loop_stack,
                )

                continue

            # ---------------------------------------------
            # SWITCH
            # ---------------------------------------------

            if statement.type in self.SWITCH_NODE_TYPES:
                pending = self._build_switch(
                    statement=statement,
                    incoming=pending,
                    nodes=nodes,
                    edges=edges,
                    unreachable=unreachable,
                    exit_node=exit_node,
                    source_bytes=source_bytes,
                    relative_path=relative_path,
                    line_offset=line_offset,
                    loop_stack=loop_stack,
                    is_match=False,
                )

                continue

            # ---------------------------------------------
            # PYTHON MATCH / CASE
            # ---------------------------------------------

            if statement.type in self.MATCH_NODE_TYPES:
                pending = self._build_switch(
                    statement=statement,
                    incoming=pending,
                    nodes=nodes,
                    edges=edges,
                    unreachable=unreachable,
                    exit_node=exit_node,
                    source_bytes=source_bytes,
                    relative_path=relative_path,
                    line_offset=line_offset,
                    loop_stack=loop_stack,
                    is_match=True,
                )

                continue

            # ---------------------------------------------
            # TRY / CATCH / FINALLY
            # ---------------------------------------------

            if statement.type in self.TRY_NODE_TYPES:
                pending = self._build_try(
                    statement=statement,
                    incoming=pending,
                    nodes=nodes,
                    edges=edges,
                    unreachable=unreachable,
                    exit_node=exit_node,
                    source_bytes=source_bytes,
                    relative_path=relative_path,
                    line_offset=line_offset,
                    loop_stack=loop_stack,
                )

                continue

            # ---------------------------------------------
            # LOOPS
            # ---------------------------------------------

            if statement.type in self.LOOP_NODE_TYPES:
                pending = self._build_loop(
                    statement=statement,
                    incoming=pending,
                    nodes=nodes,
                    edges=edges,
                    unreachable=unreachable,
                    exit_node=exit_node,
                    source_bytes=source_bytes,
                    relative_path=relative_path,
                    line_offset=line_offset,
                    loop_stack=loop_stack,
                )

                continue

            # ---------------------------------------------
            # NORMAL STATEMENT
            # ---------------------------------------------

            current_node = self._create_node(
                CFGNodeType.STATEMENT,
                statement,
                source_bytes,
                relative_path,
                line_offset,
                text=self._node_text(
                    statement,
                    source_bytes,
                ),
            )

            nodes.append(current_node)

            self._connect(
                pending,
                current_node,
                edges,
            )

            pending = [
                (current_node, CFGEdgeType.NEXT)
            ]

        return pending

    # =========================================================
    # IF / ELSE
    # =========================================================

    def _build_if(
        self,
        statement: Node,
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        nodes: list[CFGNode],
        edges: list[CFGEdge],
        unreachable: list[CFGNode],
        exit_node: CFGNode,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        loop_stack: list[tuple[CFGNode, CFGNode]],
    ) -> list[tuple[CFGNode, CFGEdgeType]]:

        condition_ast = statement.child_by_field_name(
            "condition"
        )

        condition_node = self._create_node(
            CFGNodeType.CONDITION,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text=self._node_text(
                condition_ast or statement,
                source_bytes,
            ),
        )

        nodes.append(condition_node)

        self._connect(
            incoming,
            condition_node,
            edges,
        )

        consequence = statement.child_by_field_name(
            "consequence"
        )

        alternative = statement.child_by_field_name(
            "alternative"
        )

        true_statements = self._get_branch_statements(
            consequence
        )

        false_statements = self._get_branch_statements(
            alternative
        )

        true_pending = self._build_sequence(
            statements=true_statements,
            incoming=[(condition_node, CFGEdgeType.TRUE)],
            nodes=nodes,
            edges=edges,
            unreachable=unreachable,
            exit_node=exit_node,
            source_bytes=source_bytes,
            relative_path=relative_path,
            line_offset=line_offset,
            loop_stack=loop_stack,
        )

        if alternative is not None:
            false_pending = self._build_sequence(
                statements=false_statements,
                incoming=[(condition_node, CFGEdgeType.FALSE)],
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=loop_stack,
            )
        else:
            false_pending = [
                (condition_node, CFGEdgeType.FALSE)
            ]

        return true_pending + false_pending

    # =========================================================
    # SWITCH / MATCH BUILDER
    # =========================================================

    def _build_switch(
        self,
        statement: Node,
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        nodes: list[CFGNode],
        edges: list[CFGEdge],
        unreachable: list[CFGNode],
        exit_node: CFGNode,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        loop_stack: list[tuple[CFGNode, CFGNode]],
        is_match: bool = False,
    ) -> list[tuple[CFGNode, CFGEdgeType]]:

        body_ast = statement.child_by_field_name("body")

        if is_match:
            subject_ast = statement.child_by_field_name(
                "subject"
            )
        else:
            subject_ast = (
                statement.child_by_field_name("condition")
                or statement.child_by_field_name("value")
            )

        switch_node = self._create_node(
            CFGNodeType.SWITCH,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text=self._node_text(
                subject_ast or statement,
                source_bytes,
            ),
        )

        after_switch = self._create_node(
            CFGNodeType.STATEMENT,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text="MATCH_EXIT" if is_match else "SWITCH_EXIT",
        )

        nodes.extend([
            switch_node,
            after_switch,
        ])

        self._connect(
            incoming,
            switch_node,
            edges,
        )

        if body_ast is None:
            return [(after_switch, CFGEdgeType.NEXT)]

        if is_match:
            cases = [
                child
                for child in body_ast.named_children
                if child.type in self.MATCH_CASE_NODE_TYPES
            ]
        else:
            cases = [
                child
                for child in body_ast.named_children
                if child.type in self.SWITCH_CASE_NODE_TYPES
            ]

        if not cases:
            edges.append(
                CFGEdge(
                    source_id=switch_node.node_id,
                    target_id=after_switch.node_id,
                    edge_type=CFGEdgeType.FALSE,
                )
            )

            return [(after_switch, CFGEdgeType.NEXT)]

        # A switch break exits the switch.
        # Continue still targets the surrounding loop.
        continue_target = (
            loop_stack[-1][1]
            if loop_stack
            else after_switch
        )

        nested_loop_stack = loop_stack + [
            (after_switch, continue_target)
        ]

        fallthrough_pending: list[
            tuple[CFGNode, CFGEdgeType]
        ] = []

        has_default = False

        for case_ast in cases:
            is_default = self._is_default_case(
                case_ast,
                source_bytes,
                is_match,
            )

            if is_default:
                has_default = True

            case_type = (
                CFGNodeType.DEFAULT
                if is_default
                else CFGNodeType.CASE
            )

            case_node = self._create_node(
                case_type,
                case_ast,
                source_bytes,
                relative_path,
                line_offset,
                text=self._node_text(
                    case_ast,
                    source_bytes,
                ),
            )

            nodes.append(case_node)

            # Switch dispatches to each possible case.
            edges.append(
                CFGEdge(
                    source_id=switch_node.node_id,
                    target_id=case_node.node_id,
                    edge_type=(
                        CFGEdgeType.DEFAULT
                        if is_default
                        else CFGEdgeType.CASE
                    ),
                    label=self._case_label(
                        case_ast,
                        source_bytes,
                        is_match,
                    ),
                )
            )

            # C-style switch supports fall-through.
            # Python match/case does not.
            if not is_match:
                self._connect(
                    fallthrough_pending,
                    case_node,
                    edges,
                )

            case_statements = self._get_case_statements(
                case_ast,
                source_bytes,
                is_match,
            )

            case_pending = self._build_sequence(
                statements=case_statements,
                incoming=[
                    (case_node, CFGEdgeType.NEXT)
                ],
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=nested_loop_stack,
            )

            if is_match:
                # Match cases do not fall through.
                self._connect(
                    case_pending,
                    after_switch,
                    edges,
                )
            else:
                fallthrough_pending = case_pending

        if not is_match:
            # Last case exits switch naturally.
            self._connect(
                fallthrough_pending,
                after_switch,
                edges,
            )

        if not has_default:
            # No case matched.
            edges.append(
                CFGEdge(
                    source_id=switch_node.node_id,
                    target_id=after_switch.node_id,
                    edge_type=CFGEdgeType.FALSE,
                )
            )

        return [
            (after_switch, CFGEdgeType.NEXT)
        ]

    # =========================================================
    # CASE HELPERS
    # =========================================================

    def _is_default_case(
        self,
        case_ast: Node,
        source_bytes: bytes,
        is_match: bool,
    ) -> bool:

        text = self._node_text(
            case_ast,
            source_bytes,
        )

        if is_match:
            for child in case_ast.named_children:
                if child.type == "case_pattern":
                    return (
                        self._node_text(
                            child,
                            source_bytes,
                        ) == "_"
                    )

            return text.lstrip().startswith("case _")

        if case_ast.type == "switch_default":
            return True

        if case_ast.type == "switch_block_statement_group":
            for child in case_ast.named_children:
                if child.type == "switch_label":
                    return self._node_text(
                        child,
                        source_bytes,
                    ).lstrip().startswith("default")

        if case_ast.type == "case_statement":
            return text.lstrip().startswith("default")

        return False

    def _case_label(
        self,
        case_ast: Node,
        source_bytes: bytes,
        is_match: bool,
    ) -> str:

        if is_match:
            for child in case_ast.named_children:
                if child.type == "case_pattern":
                    return self._node_text(
                        child,
                        source_bytes,
                    )

            return self._node_text(
                case_ast,
                source_bytes,
            )

        if case_ast.type == "switch_block_statement_group":
            for child in case_ast.named_children:
                if child.type == "switch_label":
                    return self._node_text(
                        child,
                        source_bytes,
                    )

        if case_ast.type == "case_statement":
            value = case_ast.child_by_field_name(
                "value"
            )

            if value is not None:
                return self._node_text(
                    value,
                    source_bytes,
                )

            return "default"

        if case_ast.type in {
            "switch_case",
            "switch_default",
        }:
            value = case_ast.child_by_field_name(
                "value"
            )

            if value is not None:
                return self._node_text(
                    value,
                    source_bytes,
                )

            return "default"

        return self._node_text(
            case_ast,
            source_bytes,
        )

    def _get_case_statements(
        self,
        case_ast: Node,
        source_bytes: bytes,
        is_match: bool,
    ) -> list[Node]:

        # Python match/case.
        if is_match:
            consequence = case_ast.child_by_field_name(
                "consequence"
            )

            return self._get_branch_statements(
                consequence
            )

        # Java switch.
        if case_ast.type == "switch_block_statement_group":
            statements: list[Node] = []

            for child in case_ast.named_children:
                if child.type == "switch_label":
                    continue

                if self._is_statement(child):
                    statements.append(child)

            return statements

        # C++ switch.
        if case_ast.type == "case_statement":
            value_node = case_ast.child_by_field_name(
                "value"
            )

            statements = []

            for child in case_ast.named_children:
                if (
                    value_node is not None
                    and child.start_byte == value_node.start_byte
                    and child.end_byte == value_node.end_byte
                ):
                    continue

                if self._is_statement(child):
                    statements.append(child)

            return statements

        # JavaScript switch.
        if case_ast.type in {
            "switch_case",
            "switch_default",
        }:
            statements = []

            for index, child in enumerate(case_ast.children):
                field = case_ast.field_name_for_child(index)

                if field == "body" and child.is_named:
                    if self._is_statement(child):
                        statements.append(child)

            return statements

        return []

    # =========================================================
    # TRY / CATCH / FINALLY
    # =========================================================

    def _build_try(
        self,
        statement: Node,
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        nodes: list[CFGNode],
        edges: list[CFGEdge],
        unreachable: list[CFGNode],
        exit_node: CFGNode,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        loop_stack: list[tuple[CFGNode, CFGNode]],
    ) -> list[tuple[CFGNode, CFGEdgeType]]:

        # ---------------------------------------------
        # FIND TRY / CATCH / ELSE / FINALLY AST NODES
        # ---------------------------------------------

        body_ast = statement.child_by_field_name("body")

        if body_ast is None:
            for child in statement.named_children:
                if child.type in self.BLOCK_NODE_TYPES:
                    body_ast = child
                    break

        catch_asts = [
            child
            for child in statement.named_children
            if child.type in self.CATCH_NODE_TYPES
        ]

        finally_ast = next(
            (
                child
                for child in statement.named_children
                if child.type in self.FINALLY_NODE_TYPES
            ),
            None,
        )

        else_ast = next(
            (
                child
                for child in statement.named_children
                if child.type == "else_clause"
            ),
            None,
        )

        # ---------------------------------------------
        # CREATE TRY NODES
        # ---------------------------------------------

        try_node = self._create_node(
            CFGNodeType.TRY,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text="TRY",
        )

        after_try = self._create_node(
            CFGNodeType.STATEMENT,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text="TRY_EXIT",
        )

        nodes.extend([try_node, after_try])
        self._connect(incoming, try_node, edges)

        # ---------------------------------------------
        # CREATE CATCH NODES
        # ---------------------------------------------

        catch_nodes: list[CFGNode] = []

        for catch_ast in catch_asts:
            catch_node = self._create_node(
                CFGNodeType.CATCH,
                catch_ast,
                source_bytes,
                relative_path,
                line_offset,
                text=self._node_text(catch_ast, source_bytes),
            )

            nodes.append(catch_node)
            catch_nodes.append(catch_node)

            edges.append(
                CFGEdge(
                    source_id=try_node.node_id,
                    target_id=catch_node.node_id,
                    edge_type=CFGEdgeType.EXCEPTION,
                )
            )

        # ---------------------------------------------
        # CREATE AND REGISTER FINALLY
        # ---------------------------------------------

        finally_node = None

        if finally_ast is not None:
            finally_node = self._create_node(
                CFGNodeType.FINALLY,
                finally_ast,
                source_bytes,
                relative_path,
                line_offset,
                text="FINALLY",
            )

            nodes.append(finally_node)
            self._finally_targets.append(finally_node)
            self._finally_continuations.append([])

        # ---------------------------------------------
        # BUILD TRY BODY
        # ---------------------------------------------

        body_statements = self._get_branch_statements(body_ast)

        self._exception_targets.append(catch_nodes)

        try:
            try_pending = self._build_sequence(
                statements=body_statements,
                incoming=[(try_node, CFGEdgeType.NEXT)],
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=loop_stack,
            )
        finally:
            self._exception_targets.pop()

        normal_pending = try_pending

        # ---------------------------------------------
        # BUILD ELSE
        # ---------------------------------------------

        if else_ast is not None and normal_pending:
            else_statements = self._get_branch_statements(else_ast)

            normal_pending = self._build_sequence(
                statements=else_statements,
                incoming=normal_pending,
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=loop_stack,
            )

        # ---------------------------------------------
        # BUILD CATCH BODIES
        # ---------------------------------------------

        catch_pending: list[tuple[CFGNode, CFGEdgeType]] = []

        for catch_ast, catch_node in zip(catch_asts, catch_nodes):
            catch_body = catch_ast.child_by_field_name("body")

            if catch_body is None:
                for child in catch_ast.named_children:
                    if child.type in self.BLOCK_NODE_TYPES:
                        catch_body = child
                        break

            catch_statements = self._get_branch_statements(catch_body)

            catch_result = self._build_sequence(
                statements=catch_statements,
                incoming=[(catch_node, CFGEdgeType.NEXT)],
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=loop_stack,
            )

            catch_pending.extend(catch_result)

        # ---------------------------------------------
        # BUILD FINALLY BODY
        # ---------------------------------------------

        all_normal_pending = normal_pending + catch_pending

        if finally_node is not None:
            # Capture abrupt-flow destinations belonging
            # to this finally block.
            continuations = self._finally_continuations.pop()
            self._finally_targets.pop()

            self._connect(
                all_normal_pending,
                finally_node,
                edges,
            )

            finally_body = finally_ast.child_by_field_name("body")

            if finally_body is None:
                for child in finally_ast.named_children:
                    if child.type in self.BLOCK_NODE_TYPES:
                        finally_body = child
                        break

            finally_statements = self._get_branch_statements(
                finally_body
            )

            finally_pending = self._build_sequence(
                statements=finally_statements,
                incoming=[(finally_node, CFGEdgeType.FINALLY)],
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=loop_stack,
            )

            # If finally itself returns, throws, breaks or
            # continues, it overrides the previous completion.
            if not finally_pending:
                return []

            # Normal completion of finally continues after try.
            self._connect(
                finally_pending,
                after_try,
                edges,
            )

            # Abrupt completion resumes after finally.
            for target_node, edge_type in continuations:
                for source_node, _ in finally_pending:
                    edges.append(
                        CFGEdge(
                            source_id=source_node.node_id,
                            target_id=target_node.node_id,
                            edge_type=edge_type,
                        )
                    )

        else:
            self._connect(
                all_normal_pending,
                after_try,
                edges,
            )

        return [(after_try, CFGEdgeType.NEXT)]


    # =========================================================
    # LOOP DISPATCHER
    # =========================================================

    def _build_loop(
        self,
        statement: Node,
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        nodes: list[CFGNode],
        edges: list[CFGEdge],
        unreachable: list[CFGNode],
        exit_node: CFGNode,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        loop_stack: list[tuple[CFGNode, CFGNode]],
    ) -> list[tuple[CFGNode, CFGEdgeType]]:

        if statement.type == "do_statement":
            return self._build_do_while(
                statement=statement,
                incoming=incoming,
                nodes=nodes,
                edges=edges,
                unreachable=unreachable,
                exit_node=exit_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                loop_stack=loop_stack,
            )

        return self._build_standard_loop(
            statement=statement,
            incoming=incoming,
            nodes=nodes,
            edges=edges,
            unreachable=unreachable,
            exit_node=exit_node,
            source_bytes=source_bytes,
            relative_path=relative_path,
            line_offset=line_offset,
            loop_stack=loop_stack,
        )

    # =========================================================
    # STANDARD LOOPS
    # =========================================================

    def _build_standard_loop(
        self,
        statement: Node,
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        nodes: list[CFGNode],
        edges: list[CFGEdge],
        unreachable: list[CFGNode],
        exit_node: CFGNode,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        loop_stack: list[tuple[CFGNode, CFGNode]],
    ) -> list[tuple[CFGNode, CFGEdgeType]]:

        initializer_ast = self._get_loop_initializer(
            statement
        )

        if initializer_ast is not None:
            initializer_node = self._create_node(
                CFGNodeType.STATEMENT,
                initializer_ast,
                source_bytes,
                relative_path,
                line_offset,
                text=self._node_text(
                    initializer_ast,
                    source_bytes,
                ),
            )

            nodes.append(initializer_node)

            self._connect(
                incoming,
                initializer_node,
                edges,
            )

            loop_incoming = [
                (initializer_node, CFGEdgeType.NEXT)
            ]
        else:
            loop_incoming = incoming

        condition_ast = statement.child_by_field_name(
            "condition"
        )

        condition_node = self._create_node(
            CFGNodeType.CONDITION,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text=self._node_text(
                condition_ast or statement,
                source_bytes,
            ),
        )

        after_loop_node = self._create_node(
            CFGNodeType.STATEMENT,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text="LOOP_EXIT",
        )

        nodes.extend([
            condition_node,
            after_loop_node,
        ])

        self._connect(
            loop_incoming,
            condition_node,
            edges,
        )

        update_ast = statement.child_by_field_name(
            "update"
        )

        update_node = None

        if update_ast is not None:
            update_node = self._create_node(
                CFGNodeType.STATEMENT,
                update_ast,
                source_bytes,
                relative_path,
                line_offset,
                text=self._node_text(
                    update_ast,
                    source_bytes,
                ),
            )

            nodes.append(update_node)

        continue_target = update_node or condition_node

        body_ast = statement.child_by_field_name(
            "body"
        )

        body_statements = self._get_branch_statements(
            body_ast
        )

        nested_loop_stack = loop_stack + [
            (after_loop_node, continue_target)
        ]

        body_pending = self._build_sequence(
            statements=body_statements,
            incoming=[
                (condition_node, CFGEdgeType.TRUE)
            ],
            nodes=nodes,
            edges=edges,
            unreachable=unreachable,
            exit_node=exit_node,
            source_bytes=source_bytes,
            relative_path=relative_path,
            line_offset=line_offset,
            loop_stack=nested_loop_stack,
        )

        if update_node is not None:
            self._connect(
                body_pending,
                update_node,
                edges,
            )

            edges.append(
                CFGEdge(
                    source_id=update_node.node_id,
                    target_id=condition_node.node_id,
                    edge_type=CFGEdgeType.LOOP_BACK,
                )
            )
        else:
            for source_node, _ in body_pending:
                edges.append(
                    CFGEdge(
                        source_id=source_node.node_id,
                        target_id=condition_node.node_id,
                        edge_type=CFGEdgeType.LOOP_BACK,
                    )
                )

        edges.append(
            CFGEdge(
                source_id=condition_node.node_id,
                target_id=after_loop_node.node_id,
                edge_type=CFGEdgeType.FALSE,
            )
        )

        return [
            (after_loop_node, CFGEdgeType.NEXT)
        ]


    # =========================================================
    # DO WHILE
    # =========================================================

    def _build_do_while(
        self,
        statement: Node,
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        nodes: list[CFGNode],
        edges: list[CFGEdge],
        unreachable: list[CFGNode],
        exit_node: CFGNode,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        loop_stack: list[tuple[CFGNode, CFGNode]],
    ) -> list[tuple[CFGNode, CFGEdgeType]]:

        body_ast = statement.child_by_field_name(
            "body"
        )

        condition_ast = statement.child_by_field_name(
            "condition"
        )

        body_entry = self._create_node(
            CFGNodeType.STATEMENT,
            body_ast or statement,
            source_bytes,
            relative_path,
            line_offset,
            text="DO_BODY",
        )

        condition_node = self._create_node(
            CFGNodeType.CONDITION,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text=self._node_text(
                condition_ast or statement,
                source_bytes,
            ),
        )

        after_loop_node = self._create_node(
            CFGNodeType.STATEMENT,
            statement,
            source_bytes,
            relative_path,
            line_offset,
            text="LOOP_EXIT",
        )

        nodes.extend([
            body_entry,
            condition_node,
            after_loop_node,
        ])

        self._connect(
            incoming,
            body_entry,
            edges,
        )

        body_statements = self._get_branch_statements(
            body_ast
        )

        nested_loop_stack = loop_stack + [
            (after_loop_node, condition_node)
        ]

        body_pending = self._build_sequence(
            statements=body_statements,
            incoming=[
                (body_entry, CFGEdgeType.NEXT)
            ],
            nodes=nodes,
            edges=edges,
            unreachable=unreachable,
            exit_node=exit_node,
            source_bytes=source_bytes,
            relative_path=relative_path,
            line_offset=line_offset,
            loop_stack=nested_loop_stack,
        )

        for source_node, _ in body_pending:
            edges.append(
                CFGEdge(
                    source_id=source_node.node_id,
                    target_id=condition_node.node_id,
                    edge_type=CFGEdgeType.LOOP_BACK,
                )
            )

        edges.append(
            CFGEdge(
                source_id=condition_node.node_id,
                target_id=body_entry.node_id,
                edge_type=CFGEdgeType.TRUE,
            )
        )

        edges.append(
            CFGEdge(
                source_id=condition_node.node_id,
                target_id=after_loop_node.node_id,
                edge_type=CFGEdgeType.FALSE,
            )
        )

        return [
            (after_loop_node, CFGEdgeType.NEXT)
        ]

    # =========================================================
    # LOOP INITIALIZER
    # =========================================================

    def _get_loop_initializer(
        self,
        loop: Node,
    ) -> Node | None:

        initializer = loop.child_by_field_name(
            "initializer"
        )

        if initializer is not None:
            return initializer

        if loop.type == "for_statement":
            for child in loop.named_children:
                if child.type in {
                    "local_variable_declaration",
                    "expression_statement",
                }:
                    return child

        return None

    # =========================================================
    # EDGE HELPERS
    # =========================================================

    def _connect(
        self,
        incoming: list[tuple[CFGNode, CFGEdgeType]],
        target: CFGNode,
        edges: list[CFGEdge],
    ) -> None:

        for source_node, edge_type in incoming:
            edges.append(
                CFGEdge(
                    source_id=source_node.node_id,
                    target_id=target.node_id,
                    edge_type=edge_type,
                )
            )

    # =========================================================
    # AST HELPERS
    # =========================================================

    def _get_branch_statements(
        self,
        branch: Node | None,
    ) -> list[Node]:

        if branch is None:
            return []

        if branch.type == "else_clause":
            body = branch.child_by_field_name("body")

            if body is not None:
                return self._get_branch_statements(body)

            for child in branch.named_children:
                if child.type in self.BLOCK_NODE_TYPES:
                    return self._get_branch_statements(child)

                if child.type == "if_statement":
                    return [child]

            return []

        if branch.type == "if_statement":
            return [branch]

        if branch.type in self.BLOCK_NODE_TYPES:
            return [
                child
                for child in branch.named_children
                if self._is_statement(child)
            ]

        return [
            branch
        ] if self._is_statement(branch) else []

    def _get_function_body(
        self,
        function: Node,
    ) -> Node | None:

        body = function.child_by_field_name("body")

        if body is not None:
            return body

        for child in function.named_children:
            if child.type in self.BLOCK_NODE_TYPES:
                return child

        return None

    @classmethod
    def _is_statement(
        cls,
        node: Node,
    ) -> bool:

        if node.type in cls.TRY_NODE_TYPES:
            return True

        if node.type in cls.FUNCTION_NODE_TYPES:
            return False

        if node.type in cls.BLOCK_NODE_TYPES:
            return False

        if node.type in cls.SWITCH_NODE_TYPES:
            return True

        if node.type in cls.MATCH_NODE_TYPES:
            return True

        return (
            node.type.endswith("_statement")
            or node.type in cls.STATEMENT_NODE_TYPES
            or node.type in cls.LOOP_NODE_TYPES
            or node.type in cls.THROW_NODE_TYPES
        )

    # =========================================================
    # NODE HELPERS
    # =========================================================

    def _create_node(
        self,
        node_type: CFGNodeType,
        ast_node: Node,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        text: str | None = None,
    ) -> CFGNode:

        node_id = f"cfg_{self._next_node_id}"
        self._next_node_id += 1

        return CFGNode(
            node_id=node_id,
            node_type=node_type,
            location=CodeLocation(
                relative_path=relative_path,
                start_line=(
                    ast_node.start_point.row + line_offset
                ),
                start_column=ast_node.start_point.column,
                end_line=(
                    ast_node.end_point.row + line_offset
                ),
                end_column=ast_node.end_point.column,
            ),
            text=text,
        )

    @staticmethod
    def _node_text(
        node: Node,
        source_bytes: bytes,
    ) -> str:

        return source_bytes[
            node.start_byte:node.end_byte
        ].decode(
            "utf-8",
            errors="replace",
        ).strip()


    @staticmethod
    def _function_name(
        function: Node,
        source_bytes: bytes,
    ) -> str | None:
        """
        Extract function name across supported Tree-sitter grammars.

        Most languages expose a direct `name` field.
        C++ commonly nests the name inside function_declarator.
        """

        # Python, Java, JavaScript and some C++ declarations.
        name_node = function.child_by_field_name("name")

        if name_node is not None:
            return source_bytes[
                name_node.start_byte:name_node.end_byte
            ].decode(
                "utf-8",
                errors="replace",
            ).strip()

        # C++: function_definition -> declarator -> function_declarator.
        declarator = function.child_by_field_name("declarator")

        if declarator is None:
            return None

        def find_function_identifier(node: Node) -> Node | None:
            if node.type in {
                "identifier",
                "field_identifier",
            }:
                return node

            # Follow nested declarators first to avoid selecting
            # unrelated identifiers from parameter declarations.
            nested_declarator = node.child_by_field_name("declarator")

            if nested_declarator is not None:
                result = find_function_identifier(nested_declarator)

                if result is not None:
                    return result

            for child in node.named_children:
                result = find_function_identifier(child)

                if result is not None:
                    return result

            return None

        name_node = find_function_identifier(declarator)

        if name_node is None:
            return None

        return source_bytes[
            name_node.start_byte:name_node.end_byte
        ].decode(
            "utf-8",
            errors="replace",
        ).strip()
