
from __future__ import annotations

from dataclasses import dataclass

from ai_engine.schemas.code_analysis import (
    CodeDiagnostic,
    CodeLocation,
)
from ai_engine.services.analysis.semantic.scope_analyzer import (
    ScopeAnalyzer,
)


@dataclass(frozen=True)
class SymbolReference:
    """A reference to an identifier used in source code."""

    name: str
    scope_id: str = "global"
    location: CodeLocation | None = None


class UndefinedSymbolDetector:
    """Detect identifier references that cannot be resolved."""

    DIAGNOSTIC_CODE = "undefined-symbol"

    def __init__(
        self,
        scope_analyzer: ScopeAnalyzer,
    ) -> None:
        self.scope_analyzer = scope_analyzer

    def detect(
        self,
        references: list[SymbolReference],
    ) -> list[CodeDiagnostic]:
        """
        Detect undefined identifiers.

        A reference is considered undefined when it cannot be resolved
        from its current scope or any parent scope.
        """
        diagnostics: list[CodeDiagnostic] = []

        for reference in references:
            if not reference.name.strip():
                continue

            try:
                resolution = self.scope_analyzer.resolve(
                    name=reference.name,
                    scope_id=reference.scope_id,
                )
            except KeyError:
                diagnostics.append(
                    self._create_diagnostic(
                        reference,
                        f"Unknown scope '{reference.scope_id}' "
                        f"while resolving '{reference.name}'.",
                    )
                )
                continue

            if not resolution.found:
                diagnostics.append(
                    self._create_diagnostic(
                        reference,
                        f"Undefined symbol '{reference.name}'.",
                    )
                )

        return diagnostics

    def _create_diagnostic(
        self,
        reference: SymbolReference,
        message: str,
    ) -> CodeDiagnostic:
        return CodeDiagnostic(
            code=self.DIAGNOSTIC_CODE,
            message=message,
            severity="error",
            location=reference.location,
            source="static_analysis",
        )
