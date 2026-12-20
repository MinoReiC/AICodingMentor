
from ai_engine.schemas.code_analysis import (
    CodeFileAnalysis,
    SupportedLanguage,
)

from .base import BaseAnalyzer


class AnalyzerNotFoundError(LookupError):
    """Raised when no analyzer supports the requested language."""


class AnalyzerRegistry:
    """Register and retrieve analyzers by programming language."""

    def __init__(self) -> None:
        self._analyzers: dict[str, BaseAnalyzer] = {}

    def register(self, analyzer: BaseAnalyzer) -> None:
        language = analyzer.language

        if language in self._analyzers:
            raise ValueError(
                f"Analyzer for '{language}' is already registered."
            )

        self._analyzers[language] = analyzer

    def get(self, language: str) -> BaseAnalyzer:
        analyzer = self._analyzers.get(language)

        if analyzer is None:
            raise AnalyzerNotFoundError(
                f"No analyzer registered for '{language}'."
            )

        return analyzer

    def analyze(
        self,
        language: str,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> CodeFileAnalysis:
        analyzer = self.get(language)

        return analyzer.analyze(
            code=code,
            relative_path=relative_path,
            line_offset=line_offset,
        )

    @property
    def supported_languages(self) -> list[str]:
        return sorted(self._analyzers.keys())
