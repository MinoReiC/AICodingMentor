import pytest
from fastapi.testclient import TestClient

from code_analysis.analyzer import analyze
from code_analysis.models import AnalysisRequest
from knowledge_rag.api import create_app

ENDPOINT = "/internal/v1/analyze-code"
AUTH = {"Authorization": "Bearer test-token"}


def payload(content="    items = [10]\n    index = len(items)\n    note = None\n    value = items[index]\n    value"):
    return {
        "request_id": "request-one", "session_id": "session-one", "user_id": "user-one",
        "project_id": "project-one", "hint_level": "Level 3", "language": "python",
        "user_message": "Why does this raise IndexError?",
        "code_context": {"content": content, "relative_path": "src/main.py",
                         "start_line": 20, "end_line": 19 + len(content.splitlines())},
    }


def run(content):
    return analyze(AnalysisRequest.model_validate(payload(content)))


def test_api_links_ast_traceback_and_vscode_diagnostic(tmp_path):
    request = payload()
    request.update({
        "parsed_error": {"error_type": "IndexError", "message": "list index out of range", "error_line": 23},
        "terminal_log": ('Traceback (most recent call last):\n'
                         '  File "C:\\repo\\src\\main.py", line 23, in <module>\n'
                         '    value = items[index]\nIndexError: list index out of range'),
        "raw_diagnostics": [{
            "uri": "file:///C:/repo/src/main.py", "message": "Possible index out of bounds",
            "range": {"start": {"line": 22, "character": 12}},
        }],
        "execution_trace": None,
    })
    app = create_app(internal_token="test-token", upload_dir=tmp_path / "uploads", db_dir=tmp_path / "db")
    with TestClient(app) as client:
        assert client.post(ENDPOINT, json=request).status_code == 401
        response = client.post(ENDPOINT, json=request, headers=AUTH)
        assert response.status_code == 200, response.text
        result = response.json()
        finding = result["findings"][0]
        assert finding["rule"] == "INDEX_OUT_OF_BOUNDS"
        assert finding["line"] == 23 and finding["assessment"] == "corroborated"
        assert result["evidence"][0]["sources"] == ["terminal_log", "parsed_error"]
        assert finding["evidence_ids"] == ["e1", "e2"]
        assert next(row for row in result["data_flow"] if row["name"] == "index")["integer"] == 1
        request["code_context"]["start_line"] = 0
        assert client.post(ENDPOINT, json=request, headers=AUTH).status_code == 422
    assert not (tmp_path / "db").exists()


def test_final_traceback_frame_from_another_file_does_not_confirm_candidate():
    request = payload("items[len(items)]")
    request["parsed_error"] = {"error_type": "IndexError", "error_line": 20}
    request["terminal_log"] = (
        'Traceback (most recent call last):\n  File "/repo/src/main.py", line 20, in f\n'
        '  File "/repo/lib/main.py", line 20, in g\nIndexError: list index out of range'
    )
    result = analyze(AnalysisRequest.model_validate(request))
    assert result.findings[0].assessment == "possible"
    assert result.findings[0].evidence_ids == []
    assert "EVIDENCE_IN_ANOTHER_FILE" in result.analysis_limits
    assert "RUNTIME_CAUSE_UNRESOLVED" in result.analysis_limits


@pytest.mark.parametrize(("yes", "no", "out_of_bounds"), [(2, 2, True), (0, 2, False)])
def test_branch_join_keeps_only_facts_common_to_both_paths(yes, no, out_of_bounds):
    result = run(f"items = [1]\nif flag:\n    index = {yes}\nelse:\n    index = {no}\nitems[index]")
    assert any(finding.rule == "INDEX_OUT_OF_BOUNDS" for finding in result.findings) == out_of_bounds


@pytest.mark.parametrize("content", [
    "items = []\nalias = items\nalias[:] = [1]\nitems[0]",
    "items = []\nupdates(items)\nitems[0]",
    "items = []\nlen = custom_length\nitems[len(items)]",
    "values = (1,)\nvalues[8] = 2",
])
def test_invalidated_or_shadowed_facts_do_not_cause_false_findings(content):
    assert run(content).findings == []


def test_structured_trace_and_syntax_limits():
    request = payload("denominator = 0\n10 / denominator")
    request["execution_trace"] = {
        "error_type": "ZeroDivisionError", "message": "division by zero",
        "frames": [{"relative_path": "src/main.py", "line": 21}],
    }
    result = analyze(AnalysisRequest.model_validate(request))
    assert result.findings[0].assessment == "corroborated"
    assert result.evidence[0].sources == ["execution_trace"]
    result = run("    if flag:")
    assert result.status == "syntax_error"
    assert result.findings[0].line == 20
    assert "CODE_MAY_BE_INCOMPLETE" in result.analysis_limits


def test_line_outside_selection_cannot_corroborate():
    request = payload("items = [1]\nitems[2]")
    request["code_context"]["end_line"] = 20
    request["parsed_error"] = {"error_type": "IndexError", "error_line": 21}
    result = analyze(AnalysisRequest.model_validate(request))
    assert result.findings[0].assessment == "static"
    assert {"LINE_RANGE_MISMATCH", "EVIDENCE_OUTSIDE_EXCERPT"} <= set(result.analysis_limits)
