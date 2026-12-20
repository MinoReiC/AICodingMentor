
from __future__ import annotations

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation

from .control_structure import (
    ControlStructure,
    ControlStructureAnalysisResult,
    ControlStructureType,
)


class ControlStructureAnalyzer:
    """
    Extract control structures from source code using Tree-sitter.

    Supported languages:
    - Python
    - Java
    - C++
    - JavaScript
    """

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    IF_NODE_TYPES = {
        "if_statement",
    }

    ELIF_NODE_TYPES = {
        "elif_clause",
    }

    ELSE_NODE_TYPES = {
        "else_clause",
    }

    SWITCH_NODE_TYPES = {
        "switch_statement",
        "switch_expression",
    }

    CASE_NODE_TYPES = {
        "case_statement",
        "switch_case",
        "switch_label",
        "switch_default",
    }

    def __init__(self) -> None:
        self.pack = Pack.default()

    def analyze(
        self,
        source: str,
        language: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> ControlStructureAnalysisResult:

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
            return ControlStructureAnalysisResult()

        parser = self.pack.parser(normalized_language)
        source_bytes = source.encode("utf-8")
        tree = parser.parse(source_bytes)

        structures: list[ControlStructure] = []

        self._next_id = 1

        self._visit(
            node=tree.root_node,
            source_bytes=source_bytes,
            language=normalized_language,
            relative_path=relative_path,
            line_offset=line_offset,
            structures=structures,
            parent_id=None,
        )

        return ControlStructureAnalysisResult(
            structures=sorted(
                structures,
                key=lambda item: (
                    item.location.start_line,
                    item.location.start_column,
                ),
            )
        )

    def _visit(
        self,
        node: Node,
        source_bytes: bytes,
        language: str,
        relative_path: str | None,
        line_offset: int,
        structures: list[ControlStructure],
        parent_id: str | None,
    ) -> None:

        node_type = node.type
        current_parent_id = parent_id

        if node_type in self.IF_NODE_TYPES:
            structure = self._create_structure(
                node=node,
                structure_type=ControlStructureType.IF,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                parent_id=parent_id,
            )

            structures.append(structure)
            current_parent_id = structure.structure_id

        elif node_type in self.ELIF_NODE_TYPES:
            structure = self._create_structure(
                node=node,
                structure_type=ControlStructureType.ELIF,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                parent_id=parent_id,
            )

            structures.append(structure)
            current_parent_id = structure.structure_id

        elif node_type in self.ELSE_NODE_TYPES:
            structure = self._create_structure(
                node=node,
                structure_type=ControlStructureType.ELSE,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                parent_id=parent_id,
            )

            structures.append(structure)
            current_parent_id = structure.structure_id

        elif node_type in self.SWITCH_NODE_TYPES:
            structure = self._create_structure(
                node=node,
                structure_type=ControlStructureType.SWITCH,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                parent_id=parent_id,
            )

            structures.append(structure)
            current_parent_id = structure.structure_id

        elif node_type in self.CASE_NODE_TYPES:
            structure = self._create_structure(
                node=node,
                structure_type=ControlStructureType.CASE,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                parent_id=parent_id,
            )

            structures.append(structure)
            current_parent_id = structure.structure_id

        # Handle grammars such as Java where "else"
        # is represented as an anonymous token.
        alternative_node = node.child_by_field_name("alternative")

        else_structure_id = None

        if (
            node_type in self.IF_NODE_TYPES
            and alternative_node is not None
            and not any(
                child.type in self.ELSE_NODE_TYPES
                for child in node.children
            )
        ):
            else_token = next(
                (
                    child
                    for child in node.children
                    if child.type == "else"
                ),
                None,
            )

            if else_token is not None:
                else_structure = self._create_structure(
                    node=else_token,
                    structure_type=ControlStructureType.ELSE,
                    source_bytes=source_bytes,
                    relative_path=relative_path,
                    line_offset=line_offset,
                    parent_id=current_parent_id,
                )

                structures.append(else_structure)
                else_structure_id = else_structure.structure_id

        for child in node.children:
            child_parent_id = current_parent_id

            if (
                else_structure_id is not None
                and child == alternative_node
            ):
                child_parent_id = else_structure_id

            self._visit(
                node=child,
                source_bytes=source_bytes,
                language=language,
                relative_path=relative_path,
                line_offset=line_offset,
                structures=structures,
                parent_id=child_parent_id,
            )

    def _create_structure(
        self,
        node: Node,
        structure_type: ControlStructureType,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        parent_id: str | None,
    ) -> ControlStructure:

        structure_id = f"control_{self._next_id}"
        self._next_id += 1

        condition = self._extract_condition(
            node,
            source_bytes,
            structure_type,
        )

        return ControlStructure(
            structure_type=structure_type,
            location=self._location(
                node,
                relative_path,
                line_offset,
            ),
            condition=condition,
            parent_id=parent_id,
            structure_id=structure_id,
        )

    @staticmethod
    def _extract_condition(
        node: Node,
        source_bytes: bytes,
        structure_type: ControlStructureType,
    ) -> str | None:

        if node.type == "switch_default":
            return None

        if structure_type == ControlStructureType.ELSE:
            return None

        field_names = {
            ControlStructureType.IF: ("condition",),
            ControlStructureType.ELIF: ("condition",),
            ControlStructureType.SWITCH: (
                "condition",
                "value",
            ),
            ControlStructureType.CASE: (
                "value",
                "condition",
            ),
        }

        for field_name in field_names.get(
            structure_type,
            (),
        ):
            field_node = node.child_by_field_name(field_name)

        if field_node is not None:
            while (
                field_node.type == "parenthesized_expression"
                and len(field_node.named_children) == 1
            ):
                field_node = field_node.named_children[0]

            return ControlStructureAnalyzer._node_text(
                field_node,
                source_bytes,
            ).strip()

        # Fallback for grammars that do not expose
        # a condition through a named field.
        if structure_type in {
            ControlStructureType.IF,
            ControlStructureType.ELIF,
        }:
            for child in node.children:
                if child.type in {
                    "parenthesized_expression",
                    "boolean_expression",
                    "comparison_expression",
                }:
                    return ControlStructureAnalyzer._node_text(
                        child,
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
