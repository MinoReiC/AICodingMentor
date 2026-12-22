import pytest

from app.schemas import FileContext
from app.services.parser import extract_code_window


@pytest.mark.parametrize("error_line", [None, 241])
def test_single_file_within_300_lines_keeps_full_source(error_line: int | None):
    source = "\n".join(f"line-{line:03d}" for line in range(1, 251))
    file_context = FileContext(
        relative_path="main.py",
        scope_mode="ACTIVE_FILE",
        start_line=1,
        end_line=250,
    )

    extracted, line_offset = extract_code_window(
        source,
        file_context,
        error_line,
    )

    assert extracted == source
    assert line_offset == 1


def test_oversized_direct_request_keeps_error_window_and_absolute_line_offset():
    source = "\n".join(f"line-{line:03d}" for line in range(1, 331))

    extracted, line_offset = extract_code_window(
        source,
        file_context=None,
        error_line=320,
    )

    assert line_offset == 300
    assert extracted.splitlines()[0] == "line-300"
    assert extracted.splitlines()[-1] == "line-330"
