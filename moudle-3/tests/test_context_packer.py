import unittest

from app.context_packer import (
    MAX_CONTEXT_LINES,
    MAX_OUTLINE_SYMBOLS,
    SMALL_FILE_LINE_LIMIT,
    build_context_pack,
)
from app.schemas import DiagnoseRequest, ParsedError
from app.static_analysis import analyze_source


def _make_request(code: str, **overrides) -> DiagnoseRequest:
    payload = {
        "request_id": "11111111-1111-4111-8111-111111111111",
        "session_id": "22222222-2222-4222-8222-222222222222",
        "hint_level": "Level 2",
        "message": "Giúp tôi tìm lỗi trong file",
        "code_snippet": code,
        "scope_mode": "ACTIVE_FILE",
        "line_offset": 1,
        "language": "python",
    }
    payload.update(overrides)
    return DiagnoseRequest(**payload)


def _long_python_source() -> str:
    lines = ["# module header", "import math", ""]
    for idx in range(60):
        lines += [
            f"def compute_{idx}(values):",
            "    total = 0",
            "    for value in values:",
            "        total += value",
            "    return total",
            "",
        ]
    lines += [
        "def target(items):",
        "    for item in items:",
        "        if item < 0:",
        "            items.remove(item)",
        "    return items",
        "",
    ]
    for idx in range(60, 120):
        lines += [
            f"def tail_{idx}(value):",
            "    return value * 2",
            "",
        ]
    return "\n".join(lines)


class ContextPackerTests(unittest.TestCase):
    def test_small_file_returns_none_so_full_snippet_is_used(self):
        code = "\n".join(f"x_{idx} = {idx}" for idx in range(SMALL_FILE_LINE_LIMIT))
        request = _make_request(code)
        static_analysis = analyze_source("python", code, line_offset=1)

        self.assertIsNone(build_context_pack(request, static_analysis))

    def test_long_file_returns_outline_and_budgeted_windows(self):
        code = _long_python_source()
        request = _make_request(code)
        static_analysis = analyze_source("python", code, line_offset=1)

        pack = build_context_pack(request, static_analysis)

        self.assertIsNotNone(pack)
        assert pack is not None
        self.assertTrue(pack["windowed"])
        self.assertTrue(pack["whole_file_omitted"])
        self.assertEqual(pack["total_lines"], len(code.splitlines()))
        self.assertLessEqual(pack["included_lines"], MAX_CONTEXT_LINES)
        self.assertTrue(pack["outline"])
        self.assertTrue(all(item["end_line"] >= item["start_line"] for item in pack["outline"]))
        self.assertIn("target", {item["name"] for item in pack["outline"]})
        # Only the header is sent when there is no evidence or anchor.
        self.assertEqual(pack["focus_windows"][0]["start_line"], 1)
        self.assertLess(pack["included_lines"], pack["total_lines"])

    def test_parsed_error_anchor_expands_enclosing_function_with_absolute_lines(self):
        base_source = _long_python_source()
        code = base_source
        line_offset = 101
        static_analysis = analyze_source("python", code, line_offset=line_offset)
        target_start = code.splitlines().index("def target(items):") + line_offset
        error_line = target_start + 2
        request = _make_request(
            code,
            line_offset=line_offset,
            parsed_error=ParsedError(
                error_category="RUNTIME",
                error_type="ValueError",
                error_message="list.remove(x): x not in list",
                error_line=error_line,
            ),
        )

        pack = build_context_pack(request, static_analysis)

        assert pack is not None
        self.assertIn(error_line, pack["anchor_lines"])
        anchor_windows = [
            window
            for window in pack["focus_windows"]
            if window["start_line"] <= error_line <= window["end_line"]
        ]
        self.assertTrue(anchor_windows)
        window = anchor_windows[0]
        # Enclosing function is short, so the window covers the whole function.
        self.assertLessEqual(window["start_line"], target_start)
        self.assertGreaterEqual(window["end_line"], target_start + 4)
        self.assertIn("def target(items):", window["code"])
        self.assertGreaterEqual(window["start_line"], line_offset)

    def test_cursor_and_mentioned_symbol_are_used_as_anchors(self):
        code = _long_python_source()
        lines = code.splitlines()
        tail_idx = next(idx for idx, line in enumerate(lines) if line.startswith("def tail_80"))
        cursor_line = tail_idx + 2
        request = _make_request(
            code,
            cursor_line=cursor_line,
            message="Hàm compute_30 có vấn đề gì không, và dòng tôi đang đứng thì sao?",
        )
        static_analysis = analyze_source("python", code, line_offset=1)

        pack = build_context_pack(request, static_analysis)

        assert pack is not None
        compute_start = lines.index("def compute_30(values):") + 1
        self.assertIn(cursor_line, pack["anchor_lines"])
        self.assertIn(compute_start, pack["anchor_lines"])
        self.assertTrue(any(w["start_line"] <= cursor_line <= w["end_line"] for w in pack["focus_windows"]))
        self.assertTrue(
            any(w["start_line"] <= compute_start <= w["end_line"] for w in pack["focus_windows"])
        )

    def test_truncated_outline_still_keeps_symbols_containing_anchors(self):
        lines = []
        for idx in range(150):
            lines += [f"def tiny_{idx}():", "    return 0", ""]
        code = "\n".join(lines)
        def_line = lines.index("def tiny_140():") + 1
        request = _make_request(code, cursor_line=def_line + 1)
        static_analysis = analyze_source("python", code, line_offset=1)

        pack = build_context_pack(request, static_analysis)

        assert pack is not None
        self.assertGreater(pack["outline_total_symbols"], MAX_OUTLINE_SYMBOLS)
        self.assertEqual(len(pack["outline"]), MAX_OUTLINE_SYMBOLS)
        self.assertIn("tiny_140", {item["name"] for item in pack["outline"]})

    def test_line_number_mentioned_in_message_becomes_anchor(self):
        code = _long_python_source()
        lines = code.splitlines()
        target_idx = next(idx for idx, line in enumerate(lines) if line.startswith("def tail_100"))
        mentioned_line = target_idx + 2
        request = _make_request(code, message="Kiểm tra giúp mình dòng 491 trong file này nhé.")
        static_analysis = analyze_source("python", code, line_offset=1)

        pack = build_context_pack(request, static_analysis)

        assert pack is not None
        self.assertIn(491, pack["anchor_lines"])
        self.assertTrue(any(w["start_line"] <= 491 <= w["end_line"] for w in pack["focus_windows"]))
        # The mentioned line must fall inside the tail_100 function.
        self.assertTrue(lines[target_idx + 1].strip().startswith("return value * 2"))
        self.assertEqual(mentioned_line, 491)

    def test_budget_is_respected_when_many_anchors_spread_across_file(self):
        # Functions longer than MAX_FUNCTION_SPAN force fixed-radius windows.
        blocks = []
        for idx in range(12):
            body = [f"    v_{step} = x + {step}" for step in range(100)]
            blocks.append("\n".join([f"def huge_{idx}(x):", *body, "    return x"]))
        code = "\n\n".join(blocks)
        stride = 103
        diagnostics = [
            {"message": f"diag {idx}", "severity": "Error", "start_line": idx * stride + 51}
            for idx in range(12)
        ]
        request = _make_request(code, raw_diagnostics=diagnostics)
        static_analysis = analyze_source("python", code, line_offset=1)

        pack = build_context_pack(request, static_analysis)

        assert pack is not None
        self.assertLessEqual(pack["included_lines"], MAX_CONTEXT_LINES)
        self.assertTrue(pack["truncated"])
        covered = sum(window["end_line"] - window["start_line"] + 1 for window in pack["focus_windows"])
        self.assertEqual(covered, pack["included_lines"])
        # Windows never overlap.
        starts_ends = [(w["start_line"], w["end_line"]) for w in pack["focus_windows"]]
        for (_, prev_end), (next_start, _) in zip(starts_ends, starts_ends[1:]):
            self.assertLess(prev_end, next_start)


if __name__ == "__main__":
    unittest.main()
