from app.services.output_guard import find_pedagogy_violations


def test_lower_level_enforces_level_specific_inline_code_limits():
    source = "if index < len(items):\n    value = items[index]"

    assert find_pedagogy_violations(
        hint_level="Level 1",
        answer="Hãy xem điều kiện `index < len(items)`.",
        suggested_code=None,
        original_code=source,
    )
    assert find_pedagogy_violations(
        hint_level="Level 2",
        answer="Hãy xem điều kiện `index < len(items)`.",
        suggested_code=None,
        original_code=source,
    ) == []
    assert find_pedagogy_violations(
        hint_level="Level 2",
        answer="Hãy thử `index + 1`.",
        suggested_code=None,
        original_code=source,
    )
    assert find_pedagogy_violations(
        hint_level="Level 2",
        answer="Thử dùng `return items[index]`.",
        suggested_code=None,
        original_code=source,
    )


def test_lower_level_rejects_multiline_code_not_copied_from_source():
    violations = find_pedagogy_violations(
        hint_level="Level 1",
        answer="```python\nif index < len(items):\n    return items[index]\n```",
        suggested_code=None,
        original_code="if index < len(items):\n    value = items[index]",
    )

    assert violations
