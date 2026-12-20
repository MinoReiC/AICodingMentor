
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import (
    CodeFileAnalysis,
    SupportedLanguage,
)

from .base import BaseAnalyzer
from .syntax_diagnostic_collector import (
    SyntaxDiagnosticCollector,
)


SUPPORTED_TREE_SITTER_LANGUAGES: tuple[SupportedLanguage, ...] = (
    "python",
    "java",
    "cpp",
    "javascript",
)


class TreeSitterAnalyzer(BaseAnalyzer):
    """
    Multi-language syntax analyzer powered by Tree-sitter.

    Responsibilities:
    - Parse source code.
    - Detect ERROR and MISSING syntax nodes.
    - Normalize source locations.
    - Return a common CodeFileAnalysis result.

    This analyzer does not execute source code.
    It does not verify semantic or logical correctness.
    """

    def __init__(self, language: SupportedLanguage) -> None:
        if language not in SUPPORTED_TREE_SITTER_LANGUAGES:
            raise ValueError(
                f"Unsupported Tree-sitter language: {language}"
            )

        self._language = language
        self._pack = Pack.default()
        self._parser = self._pack.parser(language)

        self._diagnostic_collector = (
            SyntaxDiagnosticCollector()
        )

    @property
    def language(self) -> SupportedLanguage:
        return self._language

    def analyze(
        self,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> CodeFileAnalysis:

        if line_offset < 1:
            raise ValueError(
                "line_offset must be >= 1"
            )

        if not code or not code.strip():
            return CodeFileAnalysis(
                language=self.language,
                relative_path=relative_path,
                status="failed",
                summary="No source code provided.",
                analysis_limitations=[
                    "Empty source code.",
                ],
            )

        source = code.encode("utf-8")

        try:
            tree = self._parser.parse(source)
        except Exception as exc:
            return CodeFileAnalysis(
                language=self.language,
                relative_path=relative_path,
                status="failed",
                summary="Tree-sitter parsing failed.",
                analysis_limitations=[
                    f"Parser error: {type(exc).__name__}: {exc}",
                ],
            )

        root_node = tree.root_node

        diagnostics = self._diagnostic_collector.collect(
            root_node=root_node,
            source=source,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        has_syntax_errors = (
            root_node.has_error or len(diagnostics) > 0
        )

        status = (
            "partial"
            if has_syntax_errors
            else "success"
        )

        return CodeFileAnalysis(
            language=self.language,
            relative_path=relative_path,
            status=status,
            diagnostics=diagnostics,
            summary=self._build_summary(diagnostics),
            analysis_limitations=[
                "Only syntax structure is analyzed.",
                "Semantic and type errors are not verified.",
                "Runtime behavior is not executed or verified.",
                "Logic correctness is not verified.",
                "Symbol and import extraction are not included.",
            ],
        )

    def _build_summary(
        self,
        diagnostics,
    ) -> str:

        error_count = len(diagnostics)

        if error_count == 0:
            return (
                f"Syntax analysis completed successfully "
                f"for {self.language}."
            )

        return (
            f"Syntax analysis found {error_count} "
            f"syntax diagnostic(s) in {self.language}."
        )
