
from __future__ import annotations

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation

from .loop_structure import (
    LoopControlStatement,
    LoopControlType,
    LoopStructure,
    LoopStructureAnalysisResult,
    LoopType,
)


class LoopStructureAnalyzer:
    """Extract loop structures and loop control statements using Tree-sitter."""

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    FOR_NODE_TYPES = {
        "for_statement",
    }

    FOR_EACH_NODE_TYPES = {
        "enhanced_for_statement",
        "for_range_loop",
    }

    FOR_IN_NODE_TYPES = {
        "for_in_statement",
    }

    WHILE_NODE_TYPES = {
        "while_statement",
    }

    DO_WHILE_NODE_TYPES = {
        "do_statement",
    }

    BREAK_NODE_TYPES = {
        "break_statement",
    }

    CONTINUE_NODE_TYPES = {
        "continue_statement",
    }

    FUNCTION_NODE_TYPES = {
        "function_definition",
        "function_declaration",
        "method_declaration",
        "constructor_declaration",
        "lambda_expression",
        "arrow_function",
    }

    def __init__(self) -> None:
        self.pack = Pack.default()

    def analyze(
        self,
        source: str,
        language: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> LoopStructureAnalysisResult:

        normalized_language = language.strip().lower()

        if normalized_language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")

        if line_offset < 1:
            raise ValueError(
                "line_offset must be greater than or equal to 1"
            )

        if not source or not source.strip():
            return LoopStructureAnalysisResult()

        parser = self.pack.parser(normalized_language)
        source_bytes = source.encode("utf-8")
        tree = parser.parse(source_bytes)

        self._next_id = 1

        loops: list[LoopStructure] = []
        control_statements: list[LoopControlStatement] = []

        self._visit(
            node=tree.root_node,
            source_bytes=source_bytes,
            language=normalized_language,
            relative_path=relative_path,
            line_offset=line_offset,
            loops=loops,
            control_statements=control_statements,
            parent_loop_id=None,
        )

        return LoopStructureAnalysisResult(
            loops=sorted(
                loops,
                key=lambda item: (
                    item.location.start_line,
                    item.location.start_column,
                ),
            ),
            control_statements=sorted(
                control_statements,
                key=lambda item: (
                    item.location.start_line,
                    item.location.start_column,
                ),
            ),
        )

    def _visit(
        self,
        node: Node,
        source_bytes: bytes,
        language: str,
        relative_path: str | None,
        line_offset: int,
        loops: list[LoopStructure],
        control_statements: list[LoopControlStatement],
        parent_loop_id: str | None,
    ) -> None:

        node_type = node.type
        current_loop_id = parent_loop_id

        # A new function creates a separate control-flow context.
        if node_type in self.FUNCTION_NODE_TYPES:
            parent_loop_id = None
            current_loop_id = None

        loop_type = self._detect_loop_type(node, language)

        if loop_type is not None:
            loop = self._create_loop(
                node=node,
                loop_type=loop_type,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                parent_id=parent_loop_id,
            )

            loops.append(loop)
            current_loop_id = loop.loop_id

        elif node_type in self.BREAK_NODE_TYPES:
            control_statements.append(
                LoopControlStatement(
                    control_type=LoopControlType.BREAK,
                    location=self._location(
                        node, relative_path, line_offset
                    ),
                    parent_loop_id=current_loop_id,
                )
            )

        elif node_type in self.CONTINUE_NODE_TYPES:
            control_statements.append(
                LoopControlStatement(
                    control_type=LoopControlType.CONTINUE,
                    location=self._location(
                        node, relative_path, line_offset
                    ),
                    parent_loop_id=current_loop_id,
                )
            )

        for child in node.children:
            self._visit(
                node=child,
                source_bytes=source_bytes,
                language=language,
                relative_path=relative_path,
                line_offset=line_offset,
                loops=loops,
                control_statements=control_statements,
                parent_loop_id=current_loop_id,
            )

    @classmethod
    def _detect_loop_type(
        cls,
        node: Node,
        language: str,
    ) -> LoopType | None:

        node_type = node.type

        if node_type in cls.DO_WHILE_NODE_TYPES:
            return LoopType.DO_WHILE

        if node_type in cls.WHILE_NODE_TYPES:
            return LoopType.WHILE

        if node_type in cls.FOR_EACH_NODE_TYPES:
            return LoopType.FOR_EACH

        if node_type in cls.FOR_IN_NODE_TYPES:
            if language == "javascript":
                tokens = {
                    child.type for child in node.children
                }

                if "of" in tokens or "in" in tokens:
                    return LoopType.FOR_EACH

            return LoopType.FOR

        if node_type in cls.FOR_NODE_TYPES:
            if language == "python":
                return LoopType.FOR_EACH

            return LoopType.FOR

        return None

    def _create_loop(
        self,
        node: Node,
        loop_type: LoopType,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        parent_id: str | None,
    ) -> LoopStructure:

        loop_id = f"loop_{self._next_id}"
        self._next_id += 1

        return LoopStructure(
            loop_type=loop_type,
            location=self._location(
                node,
                relative_path,
                line_offset,
            ),
            condition=self._extract_condition(
                node,
                source_bytes,
                loop_type,
            ),
            parent_id=parent_id,
            loop_id=loop_id,
        )

    @classmethod
    def _extract_condition(
        cls,
        node: Node,
        source_bytes: bytes,
        loop_type: LoopType,
    ) -> str | None:

        if loop_type == LoopType.DO_WHILE:
            field_names = ("condition",)
        elif loop_type == LoopType.WHILE:
            field_names = ("condition",)
        elif loop_type == LoopType.FOR_EACH:
            field_names = ("right", "value")
        else:
            field_names = ("condition",)

        for field_name in field_names:
            field_node = node.child_by_field_name(field_name)

            if field_node is not None:
                return cls._node_text(
                    field_node,
                    source_bytes,
                ).strip()

        # Fallback for grammars without named condition fields.
        if loop_type == LoopType.WHILE:
            for child in node.named_children:
                if child.type in {
                    "parenthesized_expression",
                    "comparison_operator",
                    "binary_expression",
                }:
                    return cls._node_text(
                        child, source_bytes
                    ).strip()

        if loop_type == LoopType.FOR_EACH:
            for child in reversed(node.named_children):
                if child.type not in {
                    "block",
                    "statement_block",
                    "compound_statement",
                }:
                    return cls._node_text(
                        child, source_bytes
                    ).strip()

        if loop_type == LoopType.FOR:
            # Classic for loops generally expose their condition
            # as the second expression in the loop header.
            named_children = [
                child for child in node.named_children
                if child.type not in {
                    "block",
                    "statement_block",
                    "compound_statement",
                }
            ]

            if len(named_children) >= 2:
                return cls._node_text(
                    named_children[1],
                    source_bytes,
                ).strip()

        return None

    @staticmethod
    def _node_text(
        node: Node,
        source_bytes: bytes,
    ) -> str:
        return source_bytes[
            node.start_byte:node.end_byte
        ].decode("utf-8", errors="replace")

    @staticmethod
    def _location(
        node: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> CodeLocation:

        return CodeLocation(
            relative_path=relative_path,
            start_line=node.start_point.row + line_offset,
            start_column=node.start_point.column,
            end_line=node.end_point.row + line_offset,
            end_column=node.end_point.column,
        )
