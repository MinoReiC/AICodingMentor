
from ai_engine.schemas.code_analysis import (
    CodeDiagnostic,
)

from .location_mapper import LocationMapper


class SyntaxDiagnosticCollector:
    """
    Collect syntax diagnostics from a Tree-sitter syntax tree.

    Detects:
    - ERROR nodes: invalid or unrecognized syntax.
    - MISSING nodes: syntax elements expected by the grammar
      but absent from the source code.
    """

    def collect(
        self,
        root_node,
        source: bytes,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> list[CodeDiagnostic]:

        mapper = LocationMapper(
            source=source,
            line_offset=line_offset,
        )

        diagnostics: list[CodeDiagnostic] = []
        stack = [root_node]

        while stack:
            node = stack.pop()

            if node.is_error or node.is_missing:
                diagnostics.append(
                    self._create_diagnostic(
                        node=node,
                        source=source,
                        mapper=mapper,
                        relative_path=relative_path,
                    )
                )

            # Preserve source traversal order.
            stack.extend(reversed(node.children))

        diagnostics.sort(
            key=lambda diagnostic: (
                diagnostic.location.start_line
                if diagnostic.location else 0,
                diagnostic.location.start_column
                if diagnostic.location else 0,
                diagnostic.code or "",
            )
        )

        return diagnostics

    def _create_diagnostic(
        self,
        node,
        source: bytes,
        mapper: LocationMapper,
        relative_path: str | None,
    ) -> CodeDiagnostic:

        is_missing = node.is_missing

        if is_missing:
            code = "syntax-missing-node"
            message = self._missing_message(node)
        else:
            code = "syntax-error"
            message = self._error_message(node)

        location = mapper.to_code_location(
            start_point=node.start_point,
            end_point=node.end_point,
            relative_path=relative_path,
        )

        return CodeDiagnostic(
            code=code,
            message=message,
            severity="error",
            location=location,
            source="parser",
        )

    @staticmethod
    def _missing_message(node) -> str:
        return f"Missing syntax element: {node.type}"

    @staticmethod
    def _error_message(node) -> str:
        node_text = node.text

        if node_text:
            snippet = node_text.decode(
                "utf-8",
                errors="replace",
            ).strip()

            if snippet:
                if len(snippet) > 80:
                    snippet = snippet[:77] + "..."

                return f"Invalid syntax near: {snippet!r}"

        return "Invalid syntax detected."
