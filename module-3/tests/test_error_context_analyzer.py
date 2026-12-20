
from types import SimpleNamespace

import pytest

from ai_engine.services.analysis.analyzers.error_context_analyzer import (
    ErrorContextAnalyzer,
)


def make_diagnostic(
    line,
    column,
    relative_path="main.py",
):
    location = SimpleNamespace(
        start_line=line,
        start_column=column,
        relative_path=relative_path,
    )

    return SimpleNamespace(
        location=location,
    )


def test_extract_context_around_error():
    source = (
        "def calculate(a, b):\n"
        "    result = a +\n"
        "    return result\n"
    )

    diagnostic = make_diagnostic(
        line=2,
        column=16,
    )

    analyzer = ErrorContextAnalyzer()

    result = analyzer.analyze(
        source=source,
        diagnostic=diagnostic,
        context_lines=1,
    )

    assert len(result.lines) == 3
    assert result.error_line == 2
    assert result.error_column == 16
    assert result.error_content == "    result = a +"


def test_error_line_is_marked():
    source = (
        "line one\n"
        "line two\n"
        "line three\n"
    )

    diagnostic = make_diagnostic(
        line=2,
        column=3,
    )

    result = ErrorContextAnalyzer().analyze(
        source,
        diagnostic,
    )

    error_lines = [
        line for line in result.lines
        if line.is_error_line
    ]

    assert len(error_lines) == 1
    assert error_lines[0].line_number == 2
    assert error_lines[0].content == "line two"


def test_context_is_limited_at_start_of_file():
    source = (
        "line one\n"
        "line two\n"
        "line three\n"
    )

    diagnostic = make_diagnostic(
        line=1,
        column=0,
    )

    result = ErrorContextAnalyzer().analyze(
        source,
        diagnostic,
        context_lines=2,
    )

    assert len(result.lines) == 3
    assert result.before_lines == 0
    assert result.after_lines == 2


def test_context_is_limited_at_end_of_file():
    source = (
        "line one\n"
        "line two\n"
        "line three\n"
    )

    diagnostic = make_diagnostic(
        line=3,
        column=0,
    )

    result = ErrorContextAnalyzer().analyze(
        source,
        diagnostic,
        context_lines=2,
    )

    assert len(result.lines) == 3
    assert result.before_lines == 2
    assert result.after_lines == 0


def test_line_offset_is_supported():
    source = (
        "line one\n"
        "line two\n"
        "line three\n"
    )

    diagnostic = make_diagnostic(
        line=21,
        column=2,
    )

    result = ErrorContextAnalyzer().analyze(
        source,
        diagnostic,
        context_lines=1,
        line_offset=20,
    )

    assert result.error_line == 21
    assert result.lines[0].line_number == 20
    assert result.lines[1].line_number == 21


def test_context_can_be_disabled():
    source = (
        "line one\n"
        "line two\n"
        "line three\n"
    )

    diagnostic = make_diagnostic(
        line=2,
        column=0,
    )

    result = ErrorContextAnalyzer().analyze(
        source,
        diagnostic,
        context_lines=0,
    )

    assert len(result.lines) == 1
    assert result.lines[0].is_error_line


def test_formatted_context_contains_line_numbers():
    source = (
        "def hello():\n"
        "    print('hello')\n"
    )

    diagnostic = make_diagnostic(
        line=2,
        column=4,
    )

    result = ErrorContextAnalyzer().analyze(
        source,
        diagnostic,
    )

    assert "2" in result.formatted
    assert "print('hello')" in result.formatted
    assert "^" in result.formatted


def test_missing_location_raises_error():
    diagnostic = SimpleNamespace(location=None)

    with pytest.raises(ValueError):
        ErrorContextAnalyzer().analyze(
            source="print('hello')",
            diagnostic=diagnostic,
        )


def test_invalid_context_lines():
    diagnostic = make_diagnostic(
        line=1,
        column=0,
    )

    with pytest.raises(ValueError):
        ErrorContextAnalyzer().analyze(
            source="hello",
            diagnostic=diagnostic,
            context_lines=-1,
        )


def test_diagnostic_outside_source_raises_error():
    diagnostic = make_diagnostic(
        line=10,
        column=0,
    )

    with pytest.raises(ValueError):
        ErrorContextAnalyzer().analyze(
            source="hello",
            diagnostic=diagnostic,
        )
