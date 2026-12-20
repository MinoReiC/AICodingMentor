
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal

from ai_engine.schemas.code_analysis import (
    CodeDiagnostic,
    CodeLocation,
    CodeSymbol,
)
from ai_engine.services.analysis.semantic.write_event import (
    WriteEvent,
    WriteEventAnalysisResult,
)
from ai_engine.services.analysis.semantic.write_events.write_event_analyzer import (
    WriteEventAnalyzer,
)


DeclarationType = Literal[
    "variable",
    "parameter",
    "function",
    "method",
    "class",
    "property",
]


@dataclass(frozen=True)
class DeclarationRecord:
    name: str
    declaration_type: DeclarationType
    scope_id: str
    qualified_name: str | None
    location: CodeLocation
    symbol: CodeSymbol


@dataclass
class DeclarationAnalysisResult:
    declarations: list[DeclarationRecord]
    shadowing_diagnostics: list[CodeDiagnostic]
    write_event_analysis: WriteEventAnalysisResult | None = None

    @property
    def declaration_count(self) -> int:
        return len(self.declarations)

    @property
    def shadowing_count(self) -> int:
        return len(self.shadowing_diagnostics)

    @property
    def write_event_count(self) -> int:
        if self.write_event_analysis is None:
            return 0
        return self.write_event_analysis.event_count

    @property
    def assignment_count(self) -> int:
        if self.write_event_analysis is None:
            return 0
        return self.write_event_analysis.assignment_count

    @property
    def update_count(self) -> int:
        if self.write_event_analysis is None:
            return 0
        return self.write_event_analysis.update_count


class DeclarationAnalyzer:
    """
    Analyze declarations, lexical shadowing and variable write events.

    CodeSymbol objects provide declaration information.
    WriteEvent objects provide assignment/update information.
    """

    SUPPORTED_KINDS = {
        "variable",
        "parameter",
        "function",
        "method",
        "class",
        "property",
    }

    SCOPE_KINDS = {"class", "function", "method"}

    def __init__(self) -> None:
        self.write_event_analyzer = WriteEventAnalyzer()

    def analyze(
        self,
        symbols: Iterable[CodeSymbol],
        write_events: Iterable[WriteEvent] | None = None,
        language: str | None = None,
    ) -> DeclarationAnalysisResult:
        items = list(symbols)

        declarations = [
            self._to_declaration(symbol)
            for symbol in items
            if symbol.kind in self.SUPPORTED_KINDS
        ]

        parent_scopes = self._build_parent_scopes(items)

        shadowing_diagnostics = self._detect_shadowing(
            declarations,
            parent_scopes,
        )

        write_event_analysis = None

        if write_events is not None:
            if language is None:
                raise ValueError(
                    "language is required when write_events are provided"
                )

            write_event_analysis = self.write_event_analyzer.analyze(
                events=write_events,
                language=language,
                symbols=items,
            )

        return DeclarationAnalysisResult(
            declarations=declarations,
            shadowing_diagnostics=shadowing_diagnostics,
            write_event_analysis=write_event_analysis,
        )

    def _to_declaration(
        self,
        symbol: CodeSymbol,
    ) -> DeclarationRecord:
        return DeclarationRecord(
            name=symbol.name,
            declaration_type=symbol.kind,
            scope_id=self._get_declaration_scope(symbol),
            qualified_name=symbol.qualified_name,
            location=symbol.location,
            symbol=symbol,
        )

    def _get_declaration_scope(
        self,
        symbol: CodeSymbol,
    ) -> str:
        if symbol.parent_symbol:
            return symbol.parent_symbol

        qualified_name = symbol.qualified_name

        if qualified_name and "." in qualified_name:
            return qualified_name.rsplit(".", 1)[0]

        return "global"

    def _build_parent_scopes(
        self,
        symbols: list[CodeSymbol],
    ) -> dict[str, str]:
        parent_scopes = {"global": ""}

        scope_symbols = [
            symbol
            for symbol in symbols
            if symbol.kind in self.SCOPE_KINDS
        ]

        scope_symbols.sort(
            key=lambda symbol: (
                (symbol.qualified_name or symbol.name).count(".")
            )
        )

        for symbol in scope_symbols:
            scope_id = symbol.qualified_name or symbol.name

            if symbol.parent_symbol:
                parent_id = symbol.parent_symbol
            elif "." in scope_id:
                parent_id = scope_id.rsplit(".", 1)[0]
            else:
                parent_id = "global"

            parent_scopes[scope_id] = parent_id

        return parent_scopes

    def _detect_shadowing(
        self,
        declarations: list[DeclarationRecord],
        parent_scopes: dict[str, str],
    ) -> list[CodeDiagnostic]:
        # Separate declarations by file and name.
        declarations_by_file_and_name: dict[
            tuple[str, str],
            list[DeclarationRecord],
        ] = {}

        for declaration in declarations:
            file_path = declaration.location.relative_path or ""

            key = (file_path, declaration.name)

            declarations_by_file_and_name.setdefault(
                key, []
            ).append(declaration)

        diagnostics = []

        for (file_path, name), records in declarations_by_file_and_name.items():
            records_by_scope: dict[
                str, list[DeclarationRecord]
            ] = {}

            for record in records:
                records_by_scope.setdefault(
                    record.scope_id, []
                ).append(record)

            for current in records:
                current_scope = current.scope_id
                visited: set[str] = set()

                # Walk from the current scope toward its ancestors.
                # The first matching declaration is the nearest one.
                while current_scope and current_scope not in visited:
                    visited.add(current_scope)

                    parent_scope = parent_scopes.get(current_scope)

                    if parent_scope is None:
                        break

                    candidates = records_by_scope.get(
                        parent_scope, []
                    )

                    if candidates:
                        previous = candidates[0]

                        diagnostics.append(
                            CodeDiagnostic(
                                code="variable-shadowing",
                                message=(
                                    f"'{name}' declared in scope "
                                    f"'{current.scope_id}' shadows "
                                    f"the declaration in scope "
                                    f"'{previous.scope_id}'."
                                ),
                                severity="warning",
                                location=current.location,
                                source="static_analysis",
                            )
                        )

                        break

                    current_scope = parent_scope

        return sorted(
            diagnostics,
            key=lambda diagnostic: (
                diagnostic.location.relative_path or ""
                if diagnostic.location else "",
                diagnostic.location.start_line
                if diagnostic.location else 0,
                diagnostic.location.start_column
                if diagnostic.location else 0,
            ),
        )

    @staticmethod
    def _is_ancestor_scope(
        ancestor_id: str,
        child_id: str,
        parent_scopes: dict[str, str],
    ) -> bool:
        if ancestor_id == child_id:
            return False

        visited = set()
        current = child_id

        while current and current not in visited:
            visited.add(current)

            parent = parent_scopes.get(current)

            if parent is None:
                return False

            if parent == ancestor_id:
                return True

            current = parent

        return False
