
from __future__ import annotations

from abc import ABC, abstractmethod

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation
from ai_engine.services.analysis.semantic.write_event import (
    WriteEvent,
)


class BaseWriteEventExtractor(ABC):
    """
    Base class for language-specific Tree-sitter write event extractors.

    Language-specific extractors are responsible for identifying
    declaration, assignment and update AST nodes.
    """

    def __init__(self, language: str) -> None:
        self.language = language
        self.parser = Pack.default().parser(language)

    def extract(
        self,
        source: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> list[WriteEvent]:
        if line_offset < 1:
            raise ValueError(
                "line_offset must be greater than or equal to 1"
            )

        tree = self.parser.parse(source.encode("utf-8"))

        events: list[WriteEvent] = []

        self._visit(
            node=tree.root_node,
            source=source,
            events=events,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        return self._deduplicate(events)

    def _visit(
        self,
        node: Node,
        source: str,
        events: list[WriteEvent],
        relative_path: str | None,
        line_offset: int,
    ) -> None:
        node_events = self._extract_node_events(
            node=node,
            source=source,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        events.extend(node_events)

        for child in node.children:
            self._visit(
                node=child,
                source=source,
                events=events,
                relative_path=relative_path,
                line_offset=line_offset,
            )

    @abstractmethod
    def _extract_node_events(
        self,
        node: Node,
        source: str,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        """
        Extract write events from a specific AST node.

        Each language-specific extractor implements this method.
        """

    def _create_event(
        self,
        name_node: Node,
        source: str,
        event_type: str,
        relative_path: str | None,
        line_offset: int,
        operator: str | None = None,
    ) -> WriteEvent:
        name = self._node_text(name_node, source).strip()

        return WriteEvent(
            name=name,
            event_type=event_type,
            location=self._location(
                name_node,
                relative_path,
                line_offset,
            ),
            operator=operator,
        )

    @staticmethod
    def _node_text(node: Node, source: str) -> str:
        source_bytes = source.encode("utf-8")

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

    @staticmethod
    def _field(
        node: Node,
        field_name: str,
    ) -> Node | None:
        return node.child_by_field_name(field_name)

    @staticmethod
    def _operator_text(node: Node, source: str) -> str | None:
        """
        Return the operator text when the AST node contains
        a recognizable assignment or update operator.
        """
        operator_types = {
            "=",
            "+=",
            "-=",
            "*=",
            "/=",
            "%=",
            "&=",
            "|=",
            "^=",
            "<<=",
            ">>=",
            "++",
            "--",
        }

        for child in node.children:
            if child.type in operator_types:
                return child.type

        return None

    @staticmethod
    def _deduplicate(
        events: list[WriteEvent],
    ) -> list[WriteEvent]:
        result: list[WriteEvent] = []
        seen: set[tuple] = set()

        for event in events:
            location = event.location

            key = (
                event.name,
                event.event_type,
                event.operator,
                location.relative_path,
                location.start_line,
                location.start_column,
                location.end_line,
                location.end_column,
            )

            if key not in seen:
                seen.add(key)
                result.append(event)

        return sorted(
            result,
            key=lambda event: (
                event.location.start_line,
                event.location.start_column,
                event.name,
            ),
        )
