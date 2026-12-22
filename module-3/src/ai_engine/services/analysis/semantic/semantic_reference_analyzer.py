
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Protocol

from ai_engine.schemas.code_analysis import CodeDiagnostic, CodeSymbol

from .scope_analyzer import ScopeAnalyzer
from .reference_scope_resolver import ReferenceScopeResolver
from .undefined_symbol_detector import (
    SymbolReference,
    UndefinedSymbolDetector,
)


class ReferenceExtractorProtocol(Protocol):
    def extract(
        self,
        source: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> list[SymbolReference]:
        ...


@dataclass(frozen=True)
class SemanticReferenceAnalysis:
    references: list[SymbolReference]
    diagnostics: list[CodeDiagnostic]

    @property
    def total_references(self) -> int:
        return len(self.references)

    @property
    def undefined_count(self) -> int:
        return sum(
            1
            for diagnostic in self.diagnostics
            if diagnostic.code == "undefined-symbol"
        )

    @property
    def resolved_count(self) -> int:
        return self.total_references - self.undefined_count


class SemanticReferenceAnalyzer:
    """
    Coordinates reference extraction, scope resolution
    and undefined-symbol detection.

    This analyzer is independent from the API and AI Engine.
    """

    def __init__(
        self,
        reference_extractor: ReferenceExtractorProtocol,
        scope_analyzer: ScopeAnalyzer,
        scope_resolver: ReferenceScopeResolver,
        undefined_symbol_detector: UndefinedSymbolDetector,
    ) -> None:
        self.reference_extractor = reference_extractor
        self.scope_analyzer = scope_analyzer
        self.scope_resolver = scope_resolver
        self.undefined_symbol_detector = undefined_symbol_detector

    def analyze(
        self,
        source: str,
        symbols: Iterable[CodeSymbol],
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> SemanticReferenceAnalysis:
        if not source.strip():
            return SemanticReferenceAnalysis(
                references=[],
                diagnostics=[],
            )

        if line_offset < 1:
            raise ValueError("line_offset must be greater than or equal to 1")

        symbol_list = list(symbols)

        # 1. Build the lexical scope tree from extracted declarations.
        self.scope_analyzer.build(symbol_list)

        # 2. Extract identifier references from source code.
        references = self.reference_extractor.extract(
            source=source,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        # 3. Assign each reference to its innermost scope.
        scoped_references = self.scope_resolver.resolve(
            references=references,
            symbols=symbol_list,
        )

        # 4. Detect references that cannot be resolved.
        builtin_names = getattr(
            self.reference_extractor,
            "BUILTIN_NAMES",
            frozenset(),
        )
        diagnostics = self.undefined_symbol_detector.detect(
            [
                reference
                for reference in scoped_references
                if reference.name not in builtin_names
            ]
        )

        return SemanticReferenceAnalysis(
            references=scoped_references,
            diagnostics=diagnostics,
        )
