
import pytest
from pydantic import ValidationError

from ai_engine.schemas.code_analysis import (
    CodeFileAnalysis,
    CodeLocation,
    CodeSymbol,
    ImportReference,
)


def test_create_code_file_analysis():
    result = CodeFileAnalysis(
        language="python",
        relative_path="services/student.py",
        status="success",
        symbols=[
            CodeSymbol(
                name="StudentService",
                kind="class",
                location=CodeLocation(
                    relative_path="services/student.py",
                    start_line=1,
                    end_line=10,
                ),
            ),
            CodeSymbol(
                name="register",
                kind="method",
                parent_symbol="StudentService",
                location=CodeLocation(
                    relative_path="services/student.py",
                    start_line=3,
                    end_line=8,
                ),
            ),
        ],
        imports=[
            ImportReference(
                module="repositories.student_repository",
                imported_names=["StudentRepository"],
                location=CodeLocation(
                    relative_path="services/student.py",
                    start_line=1,
                    end_line=1,
                ),
            )
        ],
    )

    assert result.language == "python"
    assert len(result.symbols) == 2
    assert result.symbols[0].name == "StudentService"
    assert result.imports[0].module == (
        "repositories.student_repository"
    )


def test_reject_invalid_line_range():
    with pytest.raises(ValidationError):
        CodeLocation(
            start_line=10,
            end_line=5,
        )


def test_reject_unsupported_language():
    with pytest.raises(ValidationError):
        CodeFileAnalysis(
            language="ruby",
            status="success",
        )


def test_default_lists_are_independent():
    first = CodeFileAnalysis(
        language="python",
        status="success",
    )

    second = CodeFileAnalysis(
        language="python",
        status="success",
    )

    first.analysis_limitations.append("Test limitation")

    assert second.analysis_limitations == []
