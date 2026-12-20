
from types import SimpleNamespace

from ai_engine.services.analysis.analyzers.syntax_error_deduplicator import (
    SyntaxErrorDeduplicator,
)


def make_diagnostic(
    code="syntax-error",
    message="Invalid syntax",
    line=1,
    column=0,
    end_line=1,
    end_column=5,
    relative_path="main.py",
):
    location = SimpleNamespace(
        relative_path=relative_path,
        start_line=line,
        start_column=column,
        end_line=end_line,
        end_column=end_column,
    )

    return SimpleNamespace(
        code=code,
        message=message,
        location=location,
    )


def test_remove_exact_duplicate_diagnostics():
    first = make_diagnostic()
    second = make_diagnostic()

    result = SyntaxErrorDeduplicator().deduplicate(
        [first, second]
    )

    assert result.original_count == 2
    assert result.remaining_count == 1
    assert result.removed_count == 1


def test_preserve_diagnostics_at_different_lines():
    first = make_diagnostic(line=1)
    second = make_diagnostic(line=2)

    result = SyntaxErrorDeduplicator().deduplicate(
        [first, second]
    )

    assert result.remaining_count == 2
    assert result.removed_count == 0


def test_preserve_diagnostics_at_different_columns():
    first = make_diagnostic(column=1)
    second = make_diagnostic(column=2)

    result = SyntaxErrorDeduplicator().deduplicate(
        [first, second]
    )

    assert result.remaining_count == 2


def test_preserve_different_error_codes():
    first = make_diagnostic(code="syntax-error")
    second = make_diagnostic(code="syntax-missing-node")

    result = SyntaxErrorDeduplicator().deduplicate(
        [first, second]
    )

    assert result.remaining_count == 2


def test_preserve_different_messages():
    first = make_diagnostic(
        message="Invalid syntax near token A"
    )

    second = make_diagnostic(
        message="Invalid syntax near token B"
    )

    result = SyntaxErrorDeduplicator().deduplicate(
        [first, second]
    )

    assert result.remaining_count == 2


def test_normalize_whitespace_in_messages():
    first = make_diagnostic(
        message="Invalid   syntax   near token"
    )

    second = make_diagnostic(
        message="Invalid syntax near token"
    )

    result = SyntaxErrorDeduplicator().deduplicate(
        [first, second]
    )

    assert result.remaining_count == 1


def test_preserve_diagnostics_from_different_files():
    first = make_diagnostic(
        relative_path="main.py"
    )

    second = make_diagnostic(
        relative_path="utils.py"
    )

    result = SyntaxErrorDeduplicator().deduplicate(
        [first, second]
    )

    assert result.remaining_count == 2


def test_empty_diagnostics():
    result = SyntaxErrorDeduplicator().deduplicate([])

    assert result.original_count == 0
    assert result.remaining_count == 0
    assert result.removed_count == 0
    assert result.removal_ratio == 0.0


def test_removal_ratio():
    diagnostics = [
        make_diagnostic(),
        make_diagnostic(),
        make_diagnostic(line=2),
        make_diagnostic(line=2),
    ]

    result = SyntaxErrorDeduplicator().deduplicate(
        diagnostics
    )

    assert result.original_count == 4
    assert result.remaining_count == 2
    assert result.removed_count == 2
    assert result.removal_ratio == 0.5


def test_keep_original_diagnostic_object():
    diagnostic = make_diagnostic()

    result = SyntaxErrorDeduplicator().deduplicate(
        [diagnostic]
    )

    assert result.diagnostics[0] is diagnostic


def test_keep_more_informative_duplicate():
    short = make_diagnostic(
        message="Invalid syntax"
    )

    detailed = make_diagnostic(
        message="Invalid   syntax"
    )

    result = SyntaxErrorDeduplicator().deduplicate(
        [short, detailed]
    )

    assert result.remaining_count == 1
    assert result.removed_count == 1

    # Giữ lại diagnostic có message dài hơn
    assert result.diagnostics[0] is detailed
