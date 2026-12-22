
import pytest

from ai_engine.services.guardrails.output_validator import (
    OutputValidator,
)


ORIGINAL_CODE = """arr = [1]
print(arr[1])"""


def test_level_1_accepts_normal_explanation():
    result = OutputValidator.validate(
        answer=(
            "The problem is related to an invalid "
            "list index. Check the list length."
        ),
        hint_level="Level 1",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is True
    assert result.issues == ()


def test_level_1_debug_rejects_answer_without_guided_question():
    result = OutputValidator.validate(
        answer="Hãy kiểm tra giới hạn vòng lặp vì chỉ số có thể vượt danh sách.",
        hint_level="Level 1",
        original_code=ORIGINAL_CODE,
        requires_guided_question=True,
    )

    assert not result.is_valid
    assert result.issues[0].code == "MISSING_GUIDED_QUESTION"


def test_level_2_rejects_new_multiline_code():
    answer = """Try this approach:

```python
for i in range(len(arr)):
    print(arr[i])
```"""

    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 2",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is False
    assert any(
        issue.code == "NEW_CODE_BLOCK_DETECTED"
        for issue in result.issues
    )


def test_level_1_rejects_new_single_line_code():
    answer = """Use this:

```python
print(arr[0])
```"""

    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 1",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is False
    assert any(
        issue.code == "NEW_CODE_BLOCK_DETECTED"
        for issue in result.issues
    )


def test_level_1_accepts_original_code_block():
    answer = """The problematic code is:

```python
arr = [1]
print(arr[1])
```"""

    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 1",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is True


def test_level_1_rejects_code_block_over_5_lines():
    answer = """```python
def example():
    a = 1
    b = 2
    c = 3
    d = 4
    return a + b + c + d
```"""

    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 1",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is False
    assert any(
        issue.code == "CODE_BLOCK_TOO_LONG"
        for issue in result.issues
    )


def test_level_1_rejects_suggested_code():
    result = OutputValidator.validate(
        answer="The error is caused by an invalid index.",
        hint_level="Level 1",
        original_code=ORIGINAL_CODE,
        suggested_code="print(arr[0])",
    )

    assert result.is_valid is False
    assert any(
        issue.code == "SUGGESTED_CODE_NOT_ALLOWED"
        for issue in result.issues
    )


def test_level_2_rejects_suggested_code():
    result = OutputValidator.validate(
        answer="Check the loop boundary.",
        hint_level="Level 2",
        original_code=ORIGINAL_CODE,
        suggested_code="print(arr[0])",
    )

    assert result.is_valid is False
    assert any(
        issue.code == "SUGGESTED_CODE_NOT_ALLOWED"
        for issue in result.issues
    )


def test_level_3_allows_new_code():
    answer = """The corrected code:

```python
for i in range(len(arr)):
    print(arr[i])
```"""

    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 3",
        original_code=ORIGINAL_CODE,
        suggested_code="for i in range(len(arr)):",
    )

    assert result.is_valid is True


def test_level_3_debug_requires_all_solution_sections_in_order():
    result = OutputValidator.validate(
        answer="Lỗi do cách tính tổng chưa đúng.",
        hint_level="Level 3",
        original_code=ORIGINAL_CODE,
        requires_debug_sections=True,
    )

    assert not result.is_valid
    assert result.issues[0].code == "MISSING_REQUIRED_SECTIONS"


def test_level_3_debug_accepts_required_solution_sections():
    result = OutputValidator.validate(
        answer=(
            "### 1. Error Information\nLỗi logic.\n\n"
            "### 2. Root Cause\nMẫu số không cùng tập dữ liệu.\n\n"
            "### 3. Original Code\nĐoạn code gốc.\n\n"
            "### 4. Suggested Solution\nDùng cùng tập dữ liệu.\n\n"
            "### 5. Explanation\nTử số và mẫu số cùng tính số dương.\n\n"
            "### 6. Test Cases\nKiểm tra dữ liệu có số dương.\n\n"
            "### 7. Validation Status\nChưa chạy kiểm thử."
        ),
        hint_level="Level 3",
        original_code=ORIGINAL_CODE,
        requires_debug_sections=True,
    )

    assert result.is_valid


@pytest.mark.parametrize(
    ("hint_level", "sections", "requires_guided_question"),
    [
        (
            "Level 1",
            (
                "Vị trí cần chú ý",
                "Gợi ý từ AI",
                "Câu hỏi định hướng",
                "Việc bạn nên thử",
            ),
            True,
        ),
        (
            "Level 2",
            (
                "Nguyên nhân gốc rễ",
                "Phân tích cơ chế lỗi",
                "Kiến thức liên quan",
                "Hướng khắc phục",
                "Cách kiểm tra lại",
            ),
            False,
        ),
    ],
)
def test_debug_levels_accept_required_bold_sections(
    hint_level,
    sections,
    requires_guided_question,
):
    answer = "\n\n".join(
        f"**{index}. {section}**\nNội dung dựa trên code."
        for index, section in enumerate(sections, start=1)
    )
    if requires_guided_question:
        answer = answer.replace(
            "Nội dung dựa trên code.",
            "Bạn có thể kiểm tra giá trị này không?",
            1,
        )

    result = OutputValidator.validate(
        answer=answer,
        hint_level=hint_level,
        original_code=ORIGINAL_CODE,
        requires_guided_question=requires_guided_question,
        required_sections=sections,
    )

    assert result.is_valid


def test_level_2_debug_rejects_missing_required_section():
    result = OutputValidator.validate(
        answer=(
            "**1. Nguyên nhân gốc rễ**\nNguyên nhân.\n"
            "**2. Phân tích cơ chế lỗi**\nCơ chế.\n"
            "**3. Kiến thức liên quan**\nIndex."
        ),
        hint_level="Level 2",
        original_code=ORIGINAL_CODE,
        required_sections=OutputValidator.LEVEL_2_DEBUG_SECTIONS,
    )

    assert not result.is_valid
    assert result.issues[0].code == "MISSING_REQUIRED_SECTIONS"


def test_level_3_non_debug_answer_does_not_require_solution_sections():
    result = OutputValidator.validate(
        answer="Đây là câu trả lời thông thường.",
        hint_level="Level 3",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid


def test_normal_prose_with_keywords_is_allowed():
    answer = (
        "The return statement is executed after "
        "the loop finishes. Check the if condition."
    )

    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 2",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is True


def test_invalid_hint_level_is_rejected():
    result = OutputValidator.validate(
        answer="Some explanation.",
        hint_level="Level 4",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is False
    assert result.issues[0].code == "INVALID_HINT_LEVEL"


def test_empty_answer_is_rejected():
    result = OutputValidator.validate(
        answer="   ",
        hint_level="Level 1",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is False
    assert result.issues[0].code == "EMPTY_ANSWER"


def test_original_code_matches_after_whitespace_normalization():
    answer = """```python
arr   =   [1]
print(arr[1])
```"""

    result = OutputValidator.validate(
        answer=answer,
        hint_level="Level 2",
        original_code=ORIGINAL_CODE,
    )

    assert result.is_valid is True

def test_level_1_rejects_new_inline_code():
    result = OutputValidator.validate(
        answer="Bạn hãy dùng `print(arr[0])` để kiểm tra.",
        hint_level="Level 1",
        original_code="arr = [1]\nprint(arr[1])",
    )

    assert not result.is_valid
    assert any(
        issue.code == "NEW_INLINE_CODE_DETECTED"
        for issue in result.issues
    )


def test_level_1_accepts_inline_identifiers_without_allowing_new_code():
    result = OutputValidator.validate(
        answer="Kiểm tra `arr` khi gặp `IndexError`.",
        hint_level="Level 1",
        original_code="arr = [1]\nprint(arr[1])",
    )

    assert result.is_valid


def test_level_2_accepts_original_inline_code():
    result = OutputValidator.validate(
        answer="Lỗi xảy ra khi đọc `arr[1]`.",
        hint_level="Level 2",
        original_code="arr = [1]\nprint(arr[1])",
    )

    assert result.is_valid


def test_level_1_rejects_new_single_line_code_block():
    result = OutputValidator.validate(
        answer="```python\nprint(arr[0])\n```",
        hint_level="Level 1",
        original_code="arr = [1]\nprint(arr[1])",
    )

    assert not result.is_valid


def test_level_1_rejects_code_block_with_too_many_physical_lines():
    result = OutputValidator.validate(
        answer="```python\na = 1\n\n\n\nb = 2\nc = 3\n```",
        hint_level="Level 1",
        original_code="a = 1\nb = 2\nc = 3",
    )

    assert not result.is_valid
    assert any(
        issue.code == "CODE_BLOCK_TOO_LONG"
        for issue in result.issues
    )


def test_level_1_rejects_changed_string_literal_whitespace():
    result = OutputValidator.validate(
        answer='```python\nprint("hello world")\n```',
        hint_level="Level 1",
        original_code='print("hello  world")',
    )

    assert not result.is_valid


def test_level_1_rejects_unclosed_code_fence():
    result = OutputValidator.validate(
        answer="```python\nprint(arr[0])",
        hint_level="Level 1",
        original_code="arr = [1]\nprint(arr[1])",
    )

    assert not result.is_valid
    assert any(
        issue.code == "UNCLOSED_CODE_BLOCK"
        for issue in result.issues
    )


def test_level_1_accepts_longer_closing_fence():
    result = OutputValidator.validate(
        answer="````python\narr = [1]\n`````",
        hint_level="Level 1",
        original_code="arr = [1]",
    )

    assert result.is_valid


def test_invalid_original_code_returns_validation_error():
    result = OutputValidator.validate(
        answer="Some explanation.",
        hint_level="Level 1",
        original_code=None,
    )

    assert not result.is_valid
    assert result.issues[0].code == "INVALID_ORIGINAL_CODE"
