
import pytest

from ai_engine.services.analysis.external import (
    ExternalEnvironmentAnalysisResult,
    ExternalEnvironmentAnalyzer,
)


@pytest.mark.parametrize(
    "language",
    [
        "python",
        "java",
        "cpp",
        "javascript",
    ],
)
def test_external_environment_analyzer_supported_languages(language):
    analyzer = ExternalEnvironmentAnalyzer(language)

    result = analyzer.analyze(
        code="",
        relative_path="example",
        line_offset=1,
    )

    assert isinstance(
        result,
        ExternalEnvironmentAnalysisResult,
    )

    assert result.language == language

    assert len(result.results) == 5

    assert result.external_api_library.language == language
    assert result.file_io.language == language
    assert result.network_io.language == language
    assert result.database.language == language
    assert result.environment_config.language == language


def test_external_environment_analyzer_python_findings():
    code = """
import os
import requests
import sqlite3

value = os.getenv("API_KEY")

with open("data.txt", "r") as file:
    content = file.read()

response = requests.get("https://example.com")

connection = sqlite3.connect("database.db")
"""

    analyzer = ExternalEnvironmentAnalyzer("python")

    result = analyzer.analyze(
        code=code,
        relative_path="src/example.py",
        line_offset=1,
    )

    assert result.language == "python"
    assert result.total_findings > 0
    assert result.has_findings is True


def test_external_environment_analyzer_empty_code():
    analyzer = ExternalEnvironmentAnalyzer("python")

    result = analyzer.analyze("")

    assert result.total_findings == 0
    assert result.has_findings is False


def test_external_environment_analyzer_unsupported_language():
    with pytest.raises(ValueError):
        ExternalEnvironmentAnalyzer("ruby")


def test_external_environment_analyzer_location_arguments():
    analyzer = ExternalEnvironmentAnalyzer("python")

    result = analyzer.analyze(
        code='value = os.getenv("API_KEY")',
        relative_path="src/config.py",
        line_offset=10,
    )

    references = result.environment_config.references

    assert len(references) > 0
    assert references[0].location.relative_path == "src/config.py"
    assert references[0].location.start_line == 10
