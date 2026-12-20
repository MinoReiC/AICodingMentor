
from __future__ import annotations

from tree_sitter import Node

from ai_engine.services.analysis.semantic.write_event import (
    WriteEvent,
)
from ai_engine.services.analysis.semantic.write_events.base_write_event_extractor import (
    BaseWriteEventExtractor,
)


class JavaWriteEventExtractor(BaseWriteEventExtractor):
    """Extract variable write events from Java AST."""

    DECLARATION_TYPES = {
        "variable_declarator",
        "formal_parameter",
        "spread_parameter",
        "catch_formal_parameter",
    }

    ASSIGNMENT_TYPES = {
        "assignment_expression",
    }

    UPDATE_TYPES = {
        "update_expression",
    }

    def __init__(self) -> None:
        super().__init__("java")

    def _extract_node_events(
        self,
        node: Node,
        source: str,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        events: list[WriteEvent] = []

        if node.type in self.DECLARATION_TYPES:
            name_node = node.child_by_field_name("name")

            if name_node is not None:
                events.append(
                    self._create_event(
                        name_node,
                        source,
                        "declaration",
                        relative_path,
                        line_offset,
                    )
                )

        elif node.type in self.ASSIGNMENT_TYPES:
            left = node.child_by_field_name("left")
            operator = self._operator_text(node, source)

            events.extend(
                self._extract_target_events(
                    left,
                    source,
                    "assignment" if operator == "=" else "update",
                    operator,
                    relative_path,
                    line_offset,
                )
            )

        elif node.type in self.UPDATE_TYPES:
            argument = node.child_by_field_name("argument")

            if argument is None and node.named_children:
                argument = node.named_children[0]

            events.extend(
                self._extract_target_events(
                    argument,
                    source,
                    "update",
                    self._operator_text(node, source),
                    relative_path,
                    line_offset,
                )
            )

        return events

    def _extract_target_events(
        self,
        target: Node | None,
        source: str,
        event_type: str,
        operator: str | None,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        if target is None:
            return []

        if target.type in {"identifier", "type_identifier"}:
            return [
                self._create_event(
                    target,
                    source,
                    event_type,
                    relative_path,
                    line_offset,
                    operator,
                )
            ]

        # Field access and array access are not local variable declarations.
        return []
