
import pytest

from ai_engine.schemas.code_analysis import CodeFileAnalysis
from ai_engine.services.analysis.analyzers import (
    AnalyzerNotFoundError,
    AnalyzerRegistry,
    BaseAnalyzer,
)


class FakePythonAnalyzer(BaseAnalyzer):

    @property
    def language(self):
        return "python"

    def analyze(
        self,
        code,
        relative_path=None,
        line_offset=1,
    ):
        return CodeFileAnalysis(
            language="python",
            relative_path=relative_path,
            status="success",
            summary="Fake Python analysis",
        )


def test_register_and_get_analyzer():
    registry = AnalyzerRegistry()
    analyzer = FakePythonAnalyzer()

    registry.register(analyzer)

    assert registry.get("python") is analyzer


def test_register_duplicate_analyzer():
    registry = AnalyzerRegistry()

    registry.register(FakePythonAnalyzer())

    with pytest.raises(ValueError):
        registry.register(FakePythonAnalyzer())


def test_get_unsupported_analyzer():
    registry = AnalyzerRegistry()

    with pytest.raises(AnalyzerNotFoundError):
        registry.get("java")


def test_registry_analyze():
    registry = AnalyzerRegistry()
    registry.register(FakePythonAnalyzer())

    result = registry.analyze(
        language="python",
        code="print('Hello')",
        relative_path="main.py",
    )

    assert result.language == "python"
    assert result.status == "success"
    assert result.relative_path == "main.py"


def test_supported_languages():
    registry = AnalyzerRegistry()
    registry.register(FakePythonAnalyzer())

    assert registry.supported_languages == ["python"]
