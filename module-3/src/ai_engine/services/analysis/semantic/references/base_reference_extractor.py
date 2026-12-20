
from __future__ import annotations

from abc import ABC, abstractmethod

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation
from ai_engine.services.analysis.semantic.undefined_symbol_detector import (
    SymbolReference,
)


class BaseReferenceExtractor(ABC):
    """Base class for language-specific Tree-sitter reference extractors."""

    def __init__(self, language: str) -> None:
        self.language = language
        self.parser = Pack.default().parser(language)

    def extract(
        self,
        source: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> list[SymbolReference]:
        if line_offset < 1:
            raise ValueError("line_offset must be greater than or equal to 1")

        tree = self.parser.parse(source.encode("utf-8"))
        references: list[SymbolReference] = []

        self._visit(
            node=tree.root_node,
            source=source,
            references=references,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        return self._deduplicate(references)

    def _visit(
        self,
        node: Node,
        source: str,
        references: list[SymbolReference],
        relative_path: str | None,
        line_offset: int,
    ) -> None:
        if self._is_reference(node):
            name = self._node_text(node, source)

            if name and self._should_include(node, source):
                references.append(
                    SymbolReference(
                        name=name,
                        scope_id="global",
                        location=self._location(
                            node,
                            relative_path,
                            line_offset,
                        ),
                    )
                )

        for child in node.children:
            self._visit(
                child,
                source,
                references,
                relative_path,
                line_offset,
            )

    @abstractmethod
    def _is_reference(self, node: Node) -> bool:
        """Return whether this node can represent an identifier reference."""

    @abstractmethod
    def _should_include(self, node: Node, source: str) -> bool:
        """Exclude declarations and non-reference identifier positions."""

    @staticmethod
    def _node_text(node: Node, source: str) -> str:
        return source.encode("utf-8")[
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
    def _is_field_name(node: Node, field_name: str) -> bool:
        parent = node.parent
        if parent is None:
            return False

        field_node = parent.child_by_field_name(field_name)
        return field_node == node

    @staticmethod
    def _has_ancestor_type(
        node: Node,
        node_types: set[str],
        max_depth: int = 4,
    ) -> bool:
        current = node.parent
        depth = 0

        while current is not None and depth < max_depth:
            if current.type in node_types:
                return True

            current = current.parent
            depth += 1

        return False

    @staticmethod
    def _deduplicate(
        references: list[SymbolReference],
    ) -> list[SymbolReference]:
        result: list[SymbolReference] = []
        seen: set[tuple] = set()

        for reference in references:
            location = reference.location

            key = (
                reference.name,
                reference.scope_id,
                location.relative_path if location else None,
                location.start_line if location else None,
                location.start_column if location else None,
                location.end_line if location else None,
                location.end_column if location else None,
            )

            if key not in seen:
                seen.add(key)
                result.append(reference)

        return result
