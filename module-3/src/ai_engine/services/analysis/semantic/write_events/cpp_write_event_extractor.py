
from __future__ import annotations

from tree_sitter import Node

from ai_engine.services.analysis.semantic.write_event import WriteEvent
from ai_engine.services.analysis.semantic.write_events.base_write_event_extractor import (
    BaseWriteEventExtractor,
)


class CppWriteEventExtractor(BaseWriteEventExtractor):
    """Extract variable write events from C++ AST."""

    DECLARATION_TYPES = {
        "init_declarator",
        "parameter_declaration",
    }

    ASSIGNMENT_TYPES = {
        "assignment_expression",
    }

    UPDATE_TYPES = {
        "update_expression",
    }

    def __init__(self) -> None:
        super().__init__("cpp")

    def _extract_node_events(
        self,
        node: Node,
        source: str,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        events: list[WriteEvent] = []

        if node.type in self.DECLARATION_TYPES:
            declarator = node.child_by_field_name("declarator")

            events.extend(
                self._extract_declarator(
                    declarator,
                    source,
                    relative_path,
                    line_offset,
                )
            )

        elif node.type == "assignment_expression":
            target = node.child_by_field_name("left")
            operator = self._operator_text(node, source)

            events.extend(
                self._extract_target(
                    target,
                    source,
                    "assignment" if operator == "=" else "update",
                    operator,
                    relative_path,
                    line_offset,
                )
            )

        elif node.type == "update_expression":
            target = node.child_by_field_name("argument")

            if target is None and node.named_children:
                target = node.named_children[0]

            events.extend(
                self._extract_target(
                    target,
                    source,
                    "update",
                    self._operator_text(node, source),
                    relative_path,
                    line_offset,
                )
            )

        return events

    def _extract_declarator(
        self,
        node: Node | None,
        source: str,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        if node is None:
            return []

        if node.type in {
            "identifier",
            "field_identifier",
        }:
            return [
                self._create_event(
                    node,
                    source,
                    "declaration",
                    relative_path,
                    line_offset,
                )
            ]

        if node.type in {
            "pointer_declarator",
            "reference_declarator",
            "array_declarator",
            "init_declarator",
            "parenthesized_declarator",
        }:
            declarator = node.child_by_field_name("declarator")

            if declarator is None:
                declarator = next(
                    (
                        child
                        for child in node.named_children
                        if child.type.endswith("declarator")
                        or child.type in {
                            "identifier",
                            "field_identifier",
                        }
                    ),
                    None,
                )

            return self._extract_declarator(
                declarator,
                source,
                relative_path,
                line_offset,
            )

        # Function declarators are not local variable declarations.
        if node.type == "function_declarator":
            return []

        return []

    def _extract_target(
        self,
        node: Node | None,
        source: str,
        event_type: str,
        operator: str | None,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        if node is None:
            return []

        if node.type in {
            "identifier",
            "field_identifier",
        }:
            return [
                self._create_event(
                    node,
                    source,
                    event_type,
                    relative_path,
                    line_offset,
                    operator,
                )
            ]

        # Do not treat member or array expressions as local variables.
        return []
