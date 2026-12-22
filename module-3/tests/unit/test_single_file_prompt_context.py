from uuid import uuid4

import pytest

from ai_engine.schemas.analysis_request import HintLevel
from ai_engine.schemas.code_analysis import (
    CodeFileAnalysis,
    CodeLocation,
    CodeSymbol,
)
from ai_engine.schemas.debug_case import CodeContext, DebugCase
from ai_engine.services.llm.prompts import build_debug_messages


SOURCE = """def average_positive(numbers):
    positive_total = 0

    for number in numbers:
        if number > 0:
            positive_total += number

    return positive_total / len(numbers) if len(numbers) > 0 else 0


NUMBERS = [10, -5, 20]
print(average_positive(NUMBERS))
"""


def build_single_file_case(hint_level: HintLevel) -> DebugCase:
    return DebugCase(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        use_user_docs=False,
        hint_level=hint_level,
        language="python",
        user_message="Vì sao kết quả là 10.0 thay vì 15.0?",
        code_context=CodeContext(
            content=SOURCE,
            relative_path="main.py",
            start_line=1,
            end_line=len(SOURCE.splitlines()),
        ),
        context_mode="FILE",
    )


@pytest.mark.parametrize(
    "hint_level", ["Level 1", "Level 2", "Level 3"]
)
def test_single_file_debug_prompt_preserves_the_entire_source(
    hint_level: HintLevel,
):
    messages = build_debug_messages(build_single_file_case(hint_level))
    user_prompt = messages[1]["content"]

    assert SOURCE in user_prompt


def test_single_file_debug_prompt_does_not_request_unavailable_files():
    messages = build_debug_messages(build_single_file_case("Level 3"))
    user_prompt = messages[1]["content"]

    assert "No related project files selected." in user_prompt
    assert "No workspace map selected." in user_prompt
    assert "Không có đường dẫn file bổ sung nào khả dụng" in user_prompt
    assert "Không trả status need_more_context" in user_prompt


@pytest.mark.parametrize(
    "hint_level", ["Level 1", "Level 2", "Level 3"]
)
def test_single_file_prompt_uses_evidence_based_error_triage(
    hint_level: HintLevel,
):
    messages = build_debug_messages(build_single_file_case(hint_level))
    system_prompt = " ".join(messages[0]["content"].split())

    assert "Chỉ tính lại kết quả khi có đầu vào cụ thể" in system_prompt
    assert "không chứng minh chương trình đã biên dịch hay chạy thành công" in system_prompt
    assert "Không cần gán đủ mọi nhóm cho mỗi bài" in system_prompt
    assert "Compile được ánh xạ theo bằng chứng" in system_prompt
    assert "điều kiện biên và thuật toán là dạng LOGIC" in system_prompt


def test_single_file_prompt_preserves_evidence_from_distinct_analyzers():
    case = build_single_file_case("Level 3").model_copy(
        update={
            "analysis_context": [
                "Semantic analysis: 3 references, 1 unresolved.",
                "Semantic finding [warning] at line 4: unresolved name.",
                "Logic analysis: 2 conditions, 1 loop.",
                "Loop finding [WARNING] at line 5: possibly infinite loop.",
                "Business analysis: 1 rule, 1 potential issue.",
                "Business finding [warning] at line 8: rule mismatch.",
                "file I/O: operation=read, path=data.csv, line 10",
                "database: no patterns detected.",
            ]
        }
    )

    messages = build_debug_messages(case)
    user_prompt = messages[1]["content"]

    assert "Semantic finding [warning] at line 4" in user_prompt
    assert "Loop finding [WARNING] at line 5" in user_prompt
    assert "Business finding [warning] at line 8" in user_prompt
    assert "file I/O: operation=read" in user_prompt
    assert "database: no patterns detected" not in user_prompt


def test_single_file_debug_prompt_includes_ast_structure_index():
    case = build_single_file_case("Level 3").model_copy(
        update={
            "code_analysis": CodeFileAnalysis(
                language="python",
                relative_path="main.py",
                status="success",
                symbols=[
                    CodeSymbol(
                        name="average_positive",
                        kind="function",
                        qualified_name="average_positive",
                        location=CodeLocation(
                            relative_path="main.py",
                            start_line=1,
                            end_line=8,
                        ),
                    ),
                    CodeSymbol(
                        name="NUMBERS",
                        kind="variable",
                        qualified_name="NUMBERS",
                        location=CodeLocation(
                            relative_path="main.py",
                            start_line=11,
                            end_line=11,
                        ),
                    ),
                ],
            )
        }
    )

    messages = build_debug_messages(case)
    user_prompt = messages[1]["content"]

    assert "Source structure index" in user_prompt
    assert "- function average_positive (lines 1-8)" in user_prompt
    assert "- variable NUMBERS (lines 11-11)" in user_prompt
