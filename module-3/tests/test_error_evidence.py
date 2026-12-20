from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from ai_engine.api.dependencies import get_generator, get_pipeline
from ai_engine.main import app
from ai_engine.schemas.analysis_request import ParsedError
from ai_engine.schemas.analysis_response import ErrorLocation, Finding
from ai_engine.schemas.debug_case import CodeContext, DebugCase
from ai_engine.services.analysis.evidence import (
    build_error_evidence,
    calibrate_findings,
    format_error_evidence,
    parse_editor_diagnostics,
    parse_traceback,
)
from ai_engine.services.analysis.python_analyzer import analyze_code
from ai_engine.services.llm.generator import GeneratedAnalysis
from ai_engine.services.llm.prompts import build_debug_messages

URL = "/internal/v1/ai/diagnose"

CODE = (
    "def sum_elements(arr):\n"
    "    total = 0\n"
    "    for i in range(len(arr) + 1):\n"
    "        total += arr[i]\n"
    "    return total\n"
    "\n"
    "def other():\n"
    "    return 1\n"
)

LOG = (
    "Traceback (most recent call last):\n"
    '  File "main.py", line 30, in <module>\n'
    "    print(sum_elements([1]))\n"
    '  File "main.py", line 23, in sum_elements\n'
    "    total += arr[i]\n"
    "IndexError: list index out of range\n"
)


def make_case(error_line=23, terminal_log=LOG, raw_diagnostics=None, error=True):
    return DebugCase(
        request_id=uuid4(), session_id=uuid4(), user_id="u",
        use_user_docs=False, hint_level="Level 2", language="python",
        user_message="help",
        code_context=CodeContext(
            content=CODE, relative_path="src/main.py", start_line=20, end_line=27,
        ),
        parsed_error=(
            ParsedError(
                error_type="IndexError",
                error_message="list index out of range",
                error_line=error_line,
            ) if error else None
        ),
        terminal_log=terminal_log,
        raw_diagnostics=raw_diagnostics or [],
        code_analysis=analyze_code("python", CODE, "src/main.py", 20),
    )


def finding(status="CONFIRMED", line=22):
    return Finding(
        error_type="IndexError",
        error_location=ErrorLocation(relative_path="src/main.py", line=line)
        if line is not None else None,
        root_cause="range goes past the end",
        finding_status=status,
        confidence=0.9,
    )


# ---------- parse ----------

def test_traceback_uses_innermost_frame_of_this_file():
    line, exception = parse_traceback(LOG, "src/main.py")

    assert line == 23
    assert exception == "IndexError"


def test_traceback_ignores_library_frames_and_windows_paths():
    log = (
        "Traceback (most recent call last):\n"
        '  File "C:\\proj\\main.py", line 7, in run\n'
        '  File "C:\\Python\\Lib\\json\\__init__.py", line 346, in loads\n'
        "json.decoder.JSONDecodeError: Expecting value\n"
    )

    assert parse_traceback(log, "src/main.py") == (7, "json.decoder.JSONDecodeError")


def test_traceback_without_log_or_path():
    assert parse_traceback(None, "main.py") == (None, None)
    assert parse_traceback(LOG, None)[0] is None


def test_editor_diagnostics_tolerate_odd_shapes():
    parsed = parse_editor_diagnostics([
        {"severity": "Error", "message": "bad", "line": 5, "code": {"value": "E1"}},
        {"level": "Warning", "message": "meh", "startLine": "6"},
        {"severity": 0, "message": "int severity", "line": 7},
        {"message": "no line"},
        "garbage", 3, {}, {"line": "abc"}, {"line": None, "message": ""},
    ])

    assert [(d.severity, d.line) for d in parsed] == [
        ("error", 5), ("warning", 6), ("error", 7), ("info", None),
    ]
    assert parsed[0].code == "E1"


def test_message_key_from_contract_is_accepted():
    case = make_case()
    case.parsed_error = ParsedError.model_validate(
        {"error_type": "IndexError", "message": "list index out of range",
         "error_line": 23}
    )

    assert build_error_evidence(case).error_message == "list index out of range"


# ---------- tóm tắt cho prompt ----------

def test_summary_counts_independent_sources():
    text = format_error_evidence(build_error_evidence(make_case()))

    assert "Reported error: IndexError - list index out of range (line 23" in text
    assert "innermost frame in this file is line 23" in text
    assert "Static findings on line 23: off-by-one-range" in text
    assert "runtime/error report, static analysis (2 of 3" in text
    assert "Execution Trace: not provided" in text


def test_summary_flags_line_mismatch():
    text = format_error_evidence(build_error_evidence(make_case(error_line=30)))

    assert "NOTE: the Backend error line (30) differs" in text


def test_summary_without_any_error_information():
    case = make_case(error=False, terminal_log=None)

    text = format_error_evidence(build_error_evidence(case))

    assert "No error information was provided" in text


def test_prompt_contains_evidence_summary_and_rule():
    system_prompt, user_prompt = [
        m["content"] for m in build_debug_messages(make_case())
    ]

    assert "Evidence Summary:" in user_prompt
    assert "Sources agreeing on line 23" in user_prompt
    assert "CONFIRMED chỉ khi log runtime" in system_prompt


# ---------- trần trạng thái ----------

def test_confirmed_near_reported_error_is_kept():
    evidence = build_error_evidence(make_case())

    result, notes = calibrate_findings([finding(line=22)], evidence)

    assert result[0].finding_status == "CONFIRMED"
    assert notes == []


def test_confirmed_in_same_function_is_kept():
    code = "def big():\n" + "    x = 1\n" * 12 + "    return x\n"
    case = make_case()
    case.code_analysis = analyze_code("python", code, "src/main.py", 20)
    case.parsed_error = ParsedError(error_type="E", error_line=32)

    result, _ = calibrate_findings([finding(line=21)], build_error_evidence(case))

    assert result[0].finding_status == "CONFIRMED"


def test_confirmed_far_from_any_evidence_is_downgraded():
    evidence = build_error_evidence(make_case())

    result, notes = calibrate_findings([finding(line=26)], evidence)

    assert result[0].finding_status == "SUSPECTED"
    assert "dòng 26" in notes[0]


def test_confirmed_without_any_error_information_is_downgraded():
    evidence = build_error_evidence(make_case(error=False, terminal_log=None))

    result, notes = calibrate_findings([finding(line=None)], evidence)

    assert result[0].finding_status == "SUSPECTED"
    assert len(notes) == 1


def test_calibration_never_upgrades_and_skips_document_evidence():
    evidence = build_error_evidence(make_case())

    result, _ = calibrate_findings([finding("SUSPECTED", line=23)], evidence)
    assert result[0].finding_status == "SUSPECTED"

    result, notes = calibrate_findings(
        [finding(line=26)], evidence, has_document_evidence=True
    )
    assert result[0].finding_status == "CONFIRMED"
    assert notes == []


# ---------- qua API ----------

class FixedGenerator:
    def __init__(self, findings):
        self.findings = findings

    async def generate(self, debug_case, retrieved_context=None):
        return GeneratedAnalysis(answer="ok", findings=self.findings)


class EmptyPipeline:
    async def retrieve_context(self, session_id, query, top_k=4):
        return []


@pytest.fixture(autouse=True)
def clean_overrides():
    yield
    app.dependency_overrides.clear()


def call_api(findings):
    app.dependency_overrides[get_pipeline] = lambda: EmptyPipeline()
    app.dependency_overrides[get_generator] = lambda: FixedGenerator(findings)

    return TestClient(app).post(URL, json={
        "request_id": str(uuid4()), "session_id": str(uuid4()),
        "user_id": "u", "use_user_docs": False, "message": "help",
        "code_snippet": CODE, "relative_path": "src/main.py",
        "line_offset": 20, "language": "python", "hint_level": "Level 2",
        "parsed_error": {
            "error_type": "IndexError", "error_message": "list index out of range",
            "error_line": 23,
        },
        "terminal_log": LOG,
    })


def test_api_downgrades_unsupported_confirmed_finding():
    data = call_api([finding(line=26)]).json()

    assert data["findings"][0]["finding_status"] == "SUSPECTED"
    assert any("hạ từ CONFIRMED" in item for item in data["analysis_limitations"])


def test_api_keeps_supported_confirmed_finding():
    data = call_api([finding(line=22)]).json()

    assert data["findings"][0]["finding_status"] == "CONFIRMED"
    assert not any("hạ từ CONFIRMED" in item for item in data["analysis_limitations"])