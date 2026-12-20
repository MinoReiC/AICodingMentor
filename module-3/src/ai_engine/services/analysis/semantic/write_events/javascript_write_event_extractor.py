
from __future__ import annotations

from tree_sitter import Node

from ai_engine.services.analysis.semantic.write_event import WriteEvent
from ai_engine.services.analysis.semantic.write_events.base_write_event_extractor import (
    BaseWriteEventExtractor,
)


class JavaScriptWriteEventExtractor(BaseWriteEventExtractor):
    DECLARATION_TYPES = {
        "variable_declarator",
    }

    ASSIGNMENT_TYPES = {
        "assignment_expression",
        "augmented_assignment_expression",
    }

    UPDATE_TYPES = {
        "update_expression",
    }

    LOOP_DECLARATION_KINDS = {
        "const",
        "let",
        "var",
    }

    def __init__(self):
        super().__init__("javascript")

    def _extract_node_events(
        self,
        node: Node,
        source: str,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        events: list[WriteEvent] = []

        # Variable declarations: let price = 100;
        if node.type in self.DECLARATION_TYPES:
            target = node.child_by_field_name("name")

            events.extend(
                self._extract_target(
                    target,
                    source,
                    "declaration",
                    None,
                    relative_path,
                    line_offset,
                )
            )

        # Normal and augmented assignments.
        # Examples: price = 100; price += 50;
        elif node.type in self.ASSIGNMENT_TYPES:
            target = node.child_by_field_name("left")
            operator = self._operator_text(node, source)

            event_type = (
                "assignment"
                if operator == "="
                else "update"
            )

            events.extend(
                self._extract_target(
                    target,
                    source,
                    event_type,
                    operator,
                    relative_path,
                    line_offset,
                )
            )

        # Increment / decrement: count++; --count;
        elif node.type in self.UPDATE_TYPES:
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

        # For-in / for-of:
        # for (const item of items) {}
        # for (item of items) {}
        elif node.type == "for_in_statement":
            target = node.child_by_field_name("left")
            kind = node.child_by_field_name("kind")

            if target is not None:
                is_declaration = (
                    kind is not None
                    and kind.type in self.LOOP_DECLARATION_KINDS
                )

                event_type = (
                    "declaration"
                    if is_declaration
                    else "assignment"
                )

                events.extend(
                    self._extract_target(
                        target,
                        source,
                        event_type,
                        "for",
                        relative_path,
                        line_offset,
                    )
                )

        return events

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

        if node.type == "identifier":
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

        # Destructuring targets.
        if node.type in {
            "array_pattern",
            "object_pattern",
            "pair_pattern",
            "assignment_pattern",
            "rest_pattern",
        }:
            events: list[WriteEvent] = []

            for child in node.named_children:
                events.extend(
                    self._extract_target(
                        child,
                        source,
                        event_type,
                        operator,
                        relative_path,
                        line_offset,
                    )
                )

            return events

        # Ignore member expressions and subscript expressions.
        return []
