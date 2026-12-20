
from abc import ABC, abstractmethod

from ai_engine.schemas.code_analysis import (
    CodeFileAnalysis,
    SupportedLanguage,
)


class BaseAnalyzer(ABC):
    """Common interface for all language analyzers."""

    @property
    @abstractmethod
    def language(self) -> SupportedLanguage:
        """Return the language supported by this analyzer."""
        raise NotImplementedError

    @abstractmethod
    def analyze(
        self,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> CodeFileAnalysis:
        """Analyze source code without executing it."""
        raise NotImplementedError
