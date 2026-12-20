import pytest

from ai_engine.services.analysis.business import (
    BusinessAnalysisEngine,
    BusinessAnalysisResult,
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
def test_business_analysis_engine_supported_languages(language):
    engine = BusinessAnalysisEngine(language)

    result = engine.analyze(
        code="",
        relative_path="example",
        line_offset=1,
    )

    assert isinstance(result, BusinessAnalysisResult)
    assert result.language == language

    assert len(result.results) == 4

    assert result.entity_detection.language == language
    assert result.rule_detection.language == language
    assert result.workflow_analysis.language == language
    assert result.logic_issue_detection.language == language


def test_business_analysis_engine_empty_code():
    engine = BusinessAnalysisEngine("python")

    result = engine.analyze("")

    assert result.total_entities == 0
    assert result.total_rules == 0
    assert result.total_workflows == 0
    assert result.total_issues == 0
    assert result.total_findings == 0
    assert result.has_findings is False


def test_business_analysis_engine_python_findings():
    code = """
class User:
    def __init__(self, name):
        self.name = name

def create_user(name, age):
    if age < 18:
        raise ValueError("User is too young")

    user = User(name)
    save_user(user)
    return user
"""

    engine = BusinessAnalysisEngine("python")

    result = engine.analyze(
        code=code,
        relative_path="src/users.py",
        line_offset=1,
    )

    assert result.language == "python"
    assert result.total_entities > 0
    assert result.total_findings > 0
    assert result.has_findings is True


def test_business_analysis_engine_unsupported_language():
    with pytest.raises(ValueError):
        BusinessAnalysisEngine("ruby")


def test_business_analysis_engine_location_arguments():
    code = """
class User:
    def __init__(self, name):
        self.name = name
"""

    engine = BusinessAnalysisEngine("python")

    result = engine.analyze(
        code=code,
        relative_path="src/models.py",
        line_offset=10,
    )

    assert result.total_entities > 0

    entity = result.entity_detection.entities[0]

    assert entity.location.relative_path == "src/models.py"
    assert entity.location.start_line >= 10


def test_business_analysis_engine_combined_limitations():
    engine = BusinessAnalysisEngine("python")

    result = engine.analyze("")

    assert isinstance(result.analysis_limitations, list)
    assert len(result.analysis_limitations) == len(
        set(result.analysis_limitations)
    )