from uuid import uuid4

from ai_engine.schemas.debug_case import CodeContext, DebugCase
from ai_engine.services.guardrails.output_validator import OutputValidator
from ai_engine.services.llm.generator import LLMGenerator


def test_level_3_formatter_output_passes_its_guardrail():
    code = "total = 0\nprint(total)"
    debug_case = DebugCase(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        use_user_docs=False,
        hint_level="Level 3",
        language="python",
        user_message="Sửa lỗi logic trong file.",
        code_context=CodeContext(
            content=code,
            relative_path="main.py",
            start_line=1,
            end_line=2,
        ),
    )
    answer_sections = {
        "nguyen_nhan": "Giá trị tổng chưa được cập nhật theo yêu cầu.",
        "cach_sua": "Cập nhật giá trị tổng tại bước xử lý phù hợp.",
        "vi_sao_hieu_qua": "Phép tính sẽ phản ánh các giá trị đã xử lý.",
        "test_cases": "Kiểm tra trường hợp rỗng và có nhiều phần tử.",
        "luu_y": None,
    }

    answer = LLMGenerator._format_level_3_solution(
        answer_sections,
        suggested_code=None,
        target_range=None,
        debug_case=debug_case,
    )
    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 3",
        original_code=code,
        requires_debug_sections=True,
    )

    assert result.is_valid, result.issues
    assert "### 1. Error Information" in answer
    assert "### 7. Validation Status" in answer
