from app.schemas import DiagnosticItem, FileContext
from app.services.parser import extract_code_window, extract_smart_code_context, parse_error_context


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


def test_extract_smart_context_includes_enclosing_function_and_called_helper():
    filler = "\n".join(f"x_{i} = {i}" for i in range(1, 50))
    code = (
        "import math\n"
        "def calc_bonus(v):\n"
        "    return v * 2\n\n"
        f"{filler}\n\n"
        "def process_orders(items):\n"
        "    total = 0\n"
        "    for i in range(len(items) + 1):\n"
        "        total += calc_bonus(items[i])\n"
        "    return total\n"
    )
    context = FileContext(relative_path="orders.py", start_line=1, end_line=len(code.splitlines()))
    err_line = next(idx for idx, line in enumerate(code.splitlines(), 1) if "items[i]" in line)

    snippet, line_offset, meta = extract_smart_code_context(
        code,
        language="python",
        file_context=context,
        diagnostics=[DiagnosticItem(message="IndexError", severity="Error", file="orders.py", start_line=err_line)],
        error_line=err_line,
        max_lines=35,
    )

    assert meta["strategy"] == "ast_cluster_call_dynamic"
    assert meta["enclosing_symbol"] == "process_orders"
    assert "calc_bonus" in meta["called_helpers"]
    assert "def process_orders" in snippet
    assert "def calc_bonus" in snippet
    assert "import math" in snippet
    assert meta["total_lines"] <= 35
    assert line_offset >= 1


def test_extract_smart_context_respects_dynamic_window_cap_on_large_function():
    body = "\n".join(f"    acc += {i}" for i in range(1, 101))
    code = f"def giant_func():\n    acc = 0\n{body}\n    return acc\n"
    context = FileContext(relative_path="big.py", start_line=1, end_line=len(code.splitlines()))

    snippet, _offset, meta = extract_smart_code_context(
        code,
        language="python",
        file_context=context,
        error_line=60,
        max_lines=25,
    )

    assert meta["enclosing_symbol"] == "giant_func"
    assert meta["total_lines"] <= 25
    assert "def giant_func():" in snippet
    assert "acc += 58" in snippet
