from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from ai_engine.api.dependencies import get_generator, get_pipeline
from ai_engine.main import app
from ai_engine.schemas.analysis_request import ParsedError
from ai_engine.schemas.debug_case import CodeContext, DebugCase
from ai_engine.services.analysis.formatter import format_code_analysis
from ai_engine.services.analysis.python_analyzer import analyze_code
from ai_engine.services.llm.generator import GeneratedAnalysis
from ai_engine.services.llm.prompts import build_debug_messages

URL = "/internal/v1/ai/diagnose"

OFF_BY_ONE = (
    "def sum_elements(arr):\n"
    "    total = 0\n"
    "    for i in range(len(arr) + 1):\n"
    "        total += arr[i]\n"
    "    return total\n"
)


class RecordingGenerator:
    def __init__(self):
        self.debug_case = None

    async def generate(self, debug_case, retrieved_context=None):
        self.debug_case = debug_case
        return GeneratedAnalysis(answer="ok", confidence=0.5)


class EmptyPipeline:
    async def retrieve_context(self, session_id, query, top_k=4):
        return []


@pytest.fixture
def generator():
    recorder = RecordingGenerator()
    app.dependency_overrides[get_pipeline] = lambda: EmptyPipeline()
    app.dependency_overrides[get_generator] = lambda: recorder
    yield recorder
    app.dependency_overrides.clear()


def payload(code=OFF_BY_ONE, language="python", error_line=4, line_offset=20):
    return {
        "request_id": str(uuid4()),
        "session_id": str(uuid4()),
        "user_id": "anonymous-local-user",
        "use_user_docs": False,
        "message": "Why does this fail?",
        "code_snippet": code,
        "relative_path": "app.py",
        "line_offset": line_offset,
        "language": language,
        "hint_level": "Level 1",
        "parsed_error": {
            "error_category": "RUNTIME",
            "error_type": "IndexError",
            "error_message": "list index out of range",
            "error_line": error_line,
        },
    }


def test_formatter_marks_finding_on_reported_error_line():
    analysis = analyze_code("python", OFF_BY_ONE, "app.py", line_offset=20)

    text = format_code_analysis(analysis, error_line=23)

    assert "off-by-one-range at line 23" in text
    assert "MATCHES REPORTED ERROR LINE" in text
    assert "sum_elements(arr)" in text


def test_formatter_does_not_mark_other_lines():
    analysis = analyze_code("python", OFF_BY_ONE, "app.py", line_offset=20)

    assert "MATCHES REPORTED ERROR LINE" not in format_code_analysis(
        analysis, error_line=21
    )


def test_formatter_handles_missing_analysis():
    assert format_code_analysis(None) == "Not available."


def test_prompt_contains_static_analysis_section_and_rule():
    case = DebugCase(
        request_id=uuid4(), session_id=uuid4(), user_id="u",
        use_user_docs=False, hint_level="Level 2", language="python",
        user_message="help",
        code_context=CodeContext(
            content=OFF_BY_ONE, relative_path="app.py",
            start_line=20, end_line=24,
        ),
        parsed_error=ParsedError(error_type="IndexError", error_line=23),
        code_analysis=analyze_code("python", OFF_BY_ONE, "app.py", 20),
    )

    system_prompt, user_prompt = [m["content"] for m in build_debug_messages(case)]

    assert "Static Analysis:" in user_prompt
    assert "off-by-one-range" in user_prompt
    assert "tĩnh chỉ là nghi vấn" in system_prompt


def test_diagnose_passes_analysis_to_generator(generator):
    response = TestClient(app).post(URL, json=payload())

    assert response.status_code == 200
    analysis = generator.debug_case.code_analysis
    assert analysis.status == "success"
    assert [(d.code, d.location.start_line) for d in analysis.diagnostics] == [
        ("off-by-one-range", 23)
    ]


def test_diagnose_continues_on_syntax_error_and_reports_limitation(generator):
    body = payload(code="def f(:\n    pass\n", error_line=20)

    response = TestClient(app).post(URL, json=body)

    assert response.status_code == 200
    assert generator.debug_case.code_analysis.status == "partial"
    assert any(
        "Không dựng được AST" in item
        for item in response.json()["analysis_limitations"]
    )


def test_diagnose_reports_unsupported_ast_language(generator):
    response = TestClient(app).post(
        URL, json=payload(code="class A {}", language="java", line_offset=1)
    )

    assert response.status_code == 200
    assert any(
        "Chưa có bộ phân tích AST" in item
        for item in response.json()["analysis_limitations"]
    )


def test_diagnose_survives_analyzer_crash(generator, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("analyzer bug")

    monkeypatch.setattr("ai_engine.api.routes.analysis.analyze_code", boom)

    response = TestClient(app).post(URL, json=payload())

    assert response.status_code == 200
    assert generator.debug_case.code_analysis is None
    assert any(
        "Không thể phân tích tĩnh" in item
        for item in response.json()["analysis_limitations"]
    )
def test_diagnose_merges_editor_diagnostics_into_code_analysis(generator):
    body = payload()
    body["raw_diagnostics"] = [
        {"severity": "Error", "message": "Undefined name 'total'", "line": 23, "code": "E001"}
    ]

    response = TestClient(app).post(URL, json=body)

    assert response.status_code == 200
    diagnostics = generator.debug_case.code_analysis.diagnostics
    assert any(
        item.source == "editor"
        and item.code == "E001"
        and item.location.start_line == 23
        for item in diagnostics
    )


def test_successful_ast_analysis_reports_scope_limitations(generator):
    response = TestClient(app).post(URL, json=payload())

    assert response.status_code == 200
    limitations = response.json()["analysis_limitations"]
    assert any("Phân tích tĩnh trên vùng mã được gửi" in item for item in limitations)
    assert any("Execution Trace" in item for item in limitations)
