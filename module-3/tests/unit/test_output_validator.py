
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
