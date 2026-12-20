
from __future__ import annotations

from tree_sitter import Node

from ai_engine.services.analysis.semantic.write_event import (
    WriteEvent,
)
from ai_engine.services.analysis.semantic.write_events.base_write_event_extractor import (
    BaseWriteEventExtractor,
)


class PythonWriteEventExtractor(BaseWriteEventExtractor):
    """Extract variable write events from Python AST."""

    TARGET_CONTAINER_TYPES = {
        "tuple",
        "list",
        "pattern_list",
        "pattern_tuple",
        "list_pattern",
        "tuple_pattern",
        "list_splat",
        "tuple_splat",
        "splat_pattern",
    }

    def __init__(self) -> None:
        super().__init__("python")

    def _extract_node_events(
        self,
        node: Node,
        source: str,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        events: list[WriteEvent] = []

        if node.type == "assignment":
            target = node.child_by_field_name("left")

            events.extend(
                self._events_from_target(
                    target,
                    source,
                    "assignment",
                    "=",
                    relative_path,
                    line_offset,
                )
            )

        elif node.type == "augmented_assignment":
            target = node.child_by_field_name("left")
            operator = self._operator_text(node, source)

            events.extend(
                self._events_from_target(
                    target,
                    source,
                    "update",
                    operator,
                    relative_path,
                    line_offset,
                )
            )

        elif node.type == "named_expression":
            target = node.child_by_field_name("name")

            if target is None:
                target = node.child_by_field_name("left")

            events.extend(
                self._events_from_target(
                    target,
                    source,
                    "assignment",
                    ":=",
                    relative_path,
                    line_offset,
                )
            )

        elif node.type in {
            "for_statement",
            "for_in_clause",
        }:
            target = node.child_by_field_name("left")

            events.extend(
                self._events_from_target(
                    target,
                    source,
                    "assignment",
                    "for",
                    relative_path,
                    line_offset,
                )
            )

        elif node.type == "delete_statement":
            # Deletion is not a write event in this model.
            pass

        return events

    def _events_from_target(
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

        names = self._target_identifiers(target)

        return [
            self._create_event(
                name_node=name_node,
                source=source,
                event_type=event_type,
                relative_path=relative_path,
                line_offset=line_offset,
                operator=operator,
            )
            for name_node in names
        ]

    def _target_identifiers(
        self,
        node: Node,
    ) -> list[Node]:
        """
        Extract identifiers that are actual assignment targets.

        Attribute names and subscript expressions are intentionally
        excluded because they are not variable declarations.
        """
        if node.type == "identifier":
            return [node]

        if node.type not in self.TARGET_CONTAINER_TYPES:
            return []

        result: list[Node] = []

        for child in node.named_children:
            result.extend(
                self._target_identifiers(child)
            )

        return result
