
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .database_analyzer import (
    DatabaseAnalysisResult,
    DatabaseAnalyzer,
)
from .environment_config_analyzer import (
    EnvironmentConfigAnalysisResult,
    EnvironmentConfigAnalyzer,
)
from .external_api_library import (
    ExternalAnalysisResult,
    ExternalApiLibraryAnalyzer,
)
from .file_io_analyzer import (
    FileIOAnalysisResult,
    FileIOAnalyzer,
)
from .network_io_analyzer import (
    NetworkIOAnalysisResult,
    NetworkIOAnalyzer,
)


SupportedExternalLanguage = Literal[
    "python",
    "java",
    "cpp",
    "javascript",
]


@dataclass
class ExternalEnvironmentAnalysisResult:
    """Combined result from all external environment analyzers."""

    language: SupportedExternalLanguage
    external_api_library: ExternalAnalysisResult
    file_io: FileIOAnalysisResult
    network_io: NetworkIOAnalysisResult
    database: DatabaseAnalysisResult
    environment_config: EnvironmentConfigAnalysisResult

    @property
    def results(self) -> tuple:
        """Return all individual analysis results."""
        return (
            self.external_api_library,
            self.file_io,
            self.network_io,
            self.database,
            self.environment_config,
        )

    @property
    def total_findings(self) -> int:
        """Count findings stored in list attributes of each result."""
        total = 0

        for result in self.results:
            for value in vars(result).values():
                if isinstance(value, list):
                    total += len(value)

        return total

    @property
    def has_findings(self) -> bool:
        """Return whether any analyzer detected findings."""
        return self.total_findings > 0


class ExternalEnvironmentAnalyzer:
    """Coordinate all external environment analyzers."""

    SUPPORTED_LANGUAGES = (
        "python",
        "java",
        "cpp",
        "javascript",
    )

    def __init__(self, language: str) -> None:
        if language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}. "
                f"Supported languages: {', '.join(self.SUPPORTED_LANGUAGES)}"
            )

        self.language = language

        self.external_api_library_analyzer = (
            ExternalApiLibraryAnalyzer(language)
        )
        self.file_io_analyzer = FileIOAnalyzer(language)
        self.network_io_analyzer = NetworkIOAnalyzer(language)
        self.database_analyzer = DatabaseAnalyzer(language)
        self.environment_config_analyzer = EnvironmentConfigAnalyzer(
            language
        )

    def analyze(
        self,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> ExternalEnvironmentAnalysisResult:
        """Run all external environment analyses on the source code."""

        common_arguments = {
            "code": code,
            "relative_path": relative_path,
            "line_offset": line_offset,
        }

        external_api_library = (
            self.external_api_library_analyzer.analyze(
                **common_arguments
            )
        )

        file_io = self.file_io_analyzer.analyze(
            **common_arguments
        )

        network_io = self.network_io_analyzer.analyze(
            **common_arguments
        )

        database = self.database_analyzer.analyze(
            **common_arguments
        )

        environment_config = (
            self.environment_config_analyzer.analyze(
                **common_arguments
            )
        )

        return ExternalEnvironmentAnalysisResult(
            language=self.language,
            external_api_library=external_api_library,
            file_io=file_io,
            network_io=network_io,
            database=database,
            environment_config=environment_config,
        )
