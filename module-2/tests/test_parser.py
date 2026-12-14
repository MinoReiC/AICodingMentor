from app.schemas import DiagnosticItem, FileContext
from app.services.parser import extract_code_window, parse_error_context


def test_extract_code_window_centers_on_absolute_error_line():
    code = "\n".join(f"line {number}" for number in range(1, 51))
    context = FileContext(relative_path="src/main.py", start_line=100, end_line=149)

    snippet, line_offset = extract_code_window(code, context, error_line=125)

    assert line_offset == 105
    assert snippet.splitlines()[0] == "line 6"
    assert snippet.splitlines()[-1] == "line 46"


def test_out_of_range_error_line_keeps_full_snippet():
    code = "first line\nsecond line"
    context = FileContext(relative_path="src/main.py", start_line=10, end_line=11)

    snippet, line_offset = extract_code_window(code, context, error_line=99)

    assert snippet == code
    assert line_offset == 10


def test_diagnostic_source_is_not_mistaken_for_the_error_type():
    parsed = parse_error_context(
        "python",
        [
            DiagnosticItem(
                message="Variable index out of range",
                severity="Error",
                file="src/main.py",
                start_line=3,
                source="pylance",
            )
        ],
        "Traceback (most recent call last):\n"
        '  File "src/main.py", line 23, in sum_elements\n'
        "IndexError: list index out of range",
    )

    assert parsed.error_type == "IndexError"
    assert parsed.error_line == 3
    assert parsed.error_category == "RUNTIME"
