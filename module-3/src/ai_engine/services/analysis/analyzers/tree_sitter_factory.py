from ai_engine.services.analysis.analyzers.registry import (
    AnalyzerRegistry,
)

from ai_engine.services.analysis.analyzers.tree_sitter_base import (
    TreeSitterAnalyzer,
    SUPPORTED_TREE_SITTER_LANGUAGES,
)


def create_tree_sitter_registry() -> AnalyzerRegistry:
    """
    Create an independent registry containing all
    supported Tree-sitter syntax analyzers.
    """

    registry = AnalyzerRegistry()

    for language in SUPPORTED_TREE_SITTER_LANGUAGES:
        registry.register(
            TreeSitterAnalyzer(language)
        )

    return registry