from uuid import uuid4

import pytest
from pydantic import ValidationError

from ai_engine.schemas.analysis_response import AnalysisResponse


def create_valid_response():
    return {
        "request_id": str(uuid4()),
        "hint_level": "Level 3",
        "status": "success",
        "answer": "Lỗi nằm ở điều kiện vòng lặp.",
        "confidence": 0.95,
        "suggested_code": "for i in range(len(arr)):",
        "findings": [
            {
                "error_type": "RUNTIME_ERROR",
                "error_code": "IndexError",
                "error_location": {"relative_path": "src/main.py", "line": 23},
                "root_cause": "Sai giới hạn vòng lặp.",
                "finding_status": "CONFIRMED",
                "confidence": 0.95,
                "evidence": ["IndexError trong terminal log"],
            }
        ],
        "target_range": {
            "relative_path": "src/main.py",
            "start_line": 20,
            "end_line": 24,
        },
        "references": [
            {
                "title": "Python Built-in Types",
                "source": "docs.python.org",
                "programming_language": "python",
            }
        ],
        "validation": {"status": "passed", "retries": 0},
    }


def test_analysis_response_valid():
    response = AnalysisResponse.model_validate(create_valid_response())

    assert response.status == "success"
    assert response.hint_level == "Level 3"
    assert response.findings[0].confidence == 0.95


def test_invalid_confidence():
    data = create_valid_response()
    data["findings"][0]["confidence"] = 1.5

    with pytest.raises(ValidationError):
        AnalysisResponse.model_validate(data)


def test_invalid_hint_level():
    data = create_valid_response()
    data["hint_level"] = "Level 4"

    with pytest.raises(ValidationError):
        AnalysisResponse.model_validate(data)


def test_invalid_finding_status():
    data = create_valid_response()
    data["findings"][0]["finding_status"] = "UNKNOWN"

    with pytest.raises(ValidationError):
        AnalysisResponse.model_validate(data)


def test_invalid_error_line():
    data = create_valid_response()
    data["findings"][0]["error_location"]["line"] = 0

    with pytest.raises(ValidationError):
        AnalysisResponse.model_validate(data)


def test_level_1_rejects_suggested_code():
    data = create_valid_response()
    data["hint_level"] = "Level 1"

    with pytest.raises(ValidationError):
        AnalysisResponse.model_validate(data)


def test_level_2_rejects_suggested_code():
    data = create_valid_response()
    data["hint_level"] = "Level 2"

    with pytest.raises(ValidationError):
        AnalysisResponse.model_validate(data)


def test_level_3_allows_suggested_code():
    data = create_valid_response()
    data["suggested_code"] = "print('Hello')"

    response = AnalysisResponse.model_validate(data)

    assert response.suggested_code == "print('Hello')"

def test_top_level_confidence_must_be_between_zero_and_one():
    data = create_valid_response()
    data["confidence"] = 1.2

    with pytest.raises(ValidationError):
        AnalysisResponse.model_validate(data)
