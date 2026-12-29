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


def test_cspell_and_hint_diagnostics_do_not_hijack_parsed_error():
    parsed = parse_error_context(
        "python",
        [
            DiagnosticItem(
                message='"Kiểm": Unknown word.',
                severity="Hint",
                file="python/03_syntax_and_mutable_default.py",
                start_line=2,
                source="cSpell",
            )
        ],
        None,
    )

    assert parsed.error_type == "LOGIC_OR_MANUAL"
    assert parsed.error_line is None


def test_selection_scope_ignores_diagnostics_outside_selected_lines():
    parsed = parse_error_context(
        "python",
        [
            DiagnosticItem(
                message="SyntaxError: expected ':'",
                severity="Error",
                file="python/03_syntax_and_mutable_default.py",
                start_line=9,
                end_line=9,
                source="compile",
            )
        ],
        None,
        file_context=FileContext(
            relative_path="python/03_syntax_and_mutable_default.py",
            scope_mode="SELECTION",
            start_line=4,
            end_line=6,
            document_version=1,
        ),
    )

    assert parsed.error_type == "LOGIC_OR_MANUAL"
    assert parsed.error_line is None


def test_extract_code_window_preserves_full_active_file_up_to_300_lines():
    lines = [f"line_{idx} = {idx}" for idx in range(1, 61)]
    code = "\n".join(lines)
    file_context = FileContext(
        relative_path="python/03_syntax_and_mutable_default.py",
        scope_mode="ACTIVE_FILE",
        start_line=1,
        end_line=60,
        document_version=1,
    )

    window, offset = extract_code_window(code, error_line=5, file_context=file_context)

    assert offset == 1
    assert len(window.splitlines()) == 60
    assert window.splitlines()[0] == "line_1 = 1"
    assert window.splitlines()[-1] == "line_60 = 60"
