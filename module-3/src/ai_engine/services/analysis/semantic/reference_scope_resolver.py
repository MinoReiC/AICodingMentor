
from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from ai_engine.schemas.code_analysis import CodeSymbol

from .scope_analyzer import ScopeAnalyzer
from .undefined_symbol_detector import SymbolReference


SCOPE_SYMBOL_KINDS = {"class", "function", "method"}


class ReferenceScopeResolver:
    def __init__(self, scope_analyzer: ScopeAnalyzer) -> None:
        self.scope_analyzer = scope_analyzer

    def resolve(
        self,
        references: Iterable[SymbolReference],
        symbols: Iterable[CodeSymbol],
    ) -> list[SymbolReference]:
        symbols = list(symbols)
        scope_symbols = self._get_scope_symbols(symbols)

        resolved = []

        for reference in references:
            scope_id = self._find_innermost_scope(
                reference,
                scope_symbols,
            )

            resolved.append(
                replace(reference, scope_id=scope_id)
            )

        return resolved

    def _get_scope_symbols(
        self,
        symbols: Iterable[CodeSymbol],
    ) -> list[CodeSymbol]:
        result = []

        for symbol in symbols:
            if symbol.kind not in SCOPE_SYMBOL_KINDS:
                continue

            scope_id = symbol.qualified_name or symbol.name

            if self.scope_analyzer.get_scope(scope_id) is not None:
                result.append(symbol)

        return result

    def _find_innermost_scope(
        self,
        reference: SymbolReference,
        scope_symbols: list[CodeSymbol],
    ) -> str:
        if reference.location is None:
            return "global"

        candidates = [
            symbol
            for symbol in scope_symbols
            if self._contains_location(
                symbol.location,
                reference.location,
            )
        ]

        if not candidates:
            return "global"

        candidates.sort(
            key=lambda symbol: (
                self._scope_size(symbol),
                -(symbol.qualified_name or symbol.name).count("."),
            )
        )

        return candidates[0].qualified_name or candidates[0].name


    @staticmethod
    def _contains_location(scope_location, reference_location) -> bool:
        # Avoid matching symbols from another file.
        if (
            scope_location.relative_path
            and reference_location.relative_path
            and scope_location.relative_path != reference_location.relative_path
        ):
            return False

        # First check the line range.
        if not (
            scope_location.start_line
            <= reference_location.start_line
            and reference_location.end_line
            <= scope_location.end_line
        ):
            return False

        # A column value of 0 at the end of a scope may mean
        # that only line-level location information is available.
        if (
            reference_location.start_line == scope_location.start_line
            and scope_location.start_column > 0
            and reference_location.start_column < scope_location.start_column
        ):
            return False

        if (
            reference_location.end_line == scope_location.end_line
            and scope_location.end_column > 0
            and reference_location.end_column > scope_location.end_column
        ):
            return False

        return True

    @staticmethod
    def _scope_size(symbol: CodeSymbol) -> tuple[int, int]:
        location = symbol.location

        return (
            location.end_line - location.start_line,
            location.end_column - location.start_column,
        )
