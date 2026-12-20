
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from ai_engine.schemas.code_analysis import (
    CodeDiagnostic,
    CodeSymbol,
    SupportedLanguage,
)


# Variables are intentionally excluded because CodeSymbol alone
# cannot distinguish a declaration from a reassignment.
DECLARATION_KINDS = {
    "class",
    "function",
    "method",
    "parameter",
    "property",
}

OVERLOAD_LANGUAGES = {"java", "cpp"}


class DuplicateDeclarationDetector:
    """
    Detect duplicate declarations in the same lexical scope.

    Java and C++ functions/methods with different signatures
    are treated as valid overloads.
    """

    def detect(
        self,
        symbols: Iterable[CodeSymbol],
        language: SupportedLanguage,
    ) -> list[CodeDiagnostic]:
        groups: dict[tuple[str, str, str], list[CodeSymbol]] = defaultdict(list)

        for symbol in symbols:
            if symbol.kind not in DECLARATION_KINDS:
                continue

            scope_id = self._get_scope_id(symbol)

            groups[
                (scope_id, symbol.kind, symbol.name)
            ].append(symbol)

        diagnostics: list[CodeDiagnostic] = []

        for (_, kind, name), declarations in groups.items():
            ordered = sorted(
                declarations,
                key=lambda item: (
                    item.location.start_line,
                    item.location.start_column,
                ),
            )

            accepted: list[CodeSymbol] = []

            for declaration in ordered:
                duplicate_of = next(
                    (
                        previous
                        for previous in accepted
                        if self._is_duplicate(
                            previous,
                            declaration,
                            kind,
                            language,
                        )
                    ),
                    None,
                )

                if duplicate_of is None:
                    accepted.append(declaration)
                    continue

                diagnostics.append(
                    CodeDiagnostic(
                        code="duplicate-declaration",
                        message=(
                            f"Duplicate {kind} declaration: "
                            f"'{name}'. First declared at line "
                            f"{duplicate_of.location.start_line}."
                        ),
                        severity="error",
                        location=declaration.location,
                        source="static_analysis",
                    )
                )

        return sorted(
            diagnostics,
            key=lambda item: (
                item.location.start_line if item.location else 0,
                item.location.start_column if item.location else 0,
            ),
        )

    @staticmethod
    def _get_scope_id(symbol: CodeSymbol) -> str:
        if symbol.parent_symbol:
            return symbol.parent_symbol

        qualified_name = symbol.qualified_name

        if qualified_name and "." in qualified_name:
            return qualified_name.rsplit(".", 1)[0]

        return "global"

    @staticmethod
    def _is_duplicate(
        previous: CodeSymbol,
        current: CodeSymbol,
        kind: str,
        language: SupportedLanguage,
    ) -> bool:
        if kind in {"function", "method"}:
            if language in OVERLOAD_LANGUAGES:
                # Different signatures are valid overloads.
                return previous.signature == current.signature

        return True
