import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from code_analysis import ai_diagnosis
from code_analysis.guardrail import enforce_pedagogy
from code_analysis.ollama_runtime import InvalidModelOutput

from test_analyze_code import AUTH
from test_diagnosis_api import app_for, example_request, proposal

ENDPOINT = "/internal/v1/ai/diagnose"
SCHEMA = Path(__file__).resolve().parents[2] / "specs/001-ai-output-guardrails/contracts/ai-success-response.schema.json"


def answer(*, text="Check the last valid index before the list access.", code=None, finding=None):
    content = {"answer": text, "suggested_code": code, "findings": [finding or proposal()]}
    return httpx.Response(200, json={"message": {"content": json.dumps(content)}})


@pytest.mark.parametrize("level", ["Level 1", "Level 2"])
def test_retries_code_leak_in_answer_and_suggested_code(tmp_path, level):
    replies = iter([
        answer(text="Use this:\n\n```python\nindex = len(items) - 1\n```"),
        answer(code="index = len(items) - 1"),
        answer(),
    ])
    prompts = []

    def handler(request):
        body = json.loads(request.content)
        prompts.append(body["messages"][0]["content"])
        assert "answer" in body["format"]["properties"]
        return next(replies)

    request = example_request()
    request["hint_level"] = level
    with TestClient(app_for(tmp_path, handler)) as client:
        assert client.post(ENDPOINT, json=request).status_code == 401
        response = client.post(ENDPOINT, json=request, headers=AUTH)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["validation"] == {"status": "passed", "retries": 2}
    assert data["suggested_code"] is None
    assert "len(items) - 1" not in response.text
    assert "previous response" in prompts[-1]
    Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(data)


@pytest.mark.parametrize("text", [
    "Sửa thành index = 0",
    "Dùng items[-1] ngay tại vị trí đó.",
    "~~~python\nindex = 0\n~~~",
    "    index = 0",
    "&lt;pre&gt;index = 0&lt;/pre&gt;",
    "`index = 0`",
    "`index = len(items)` rồi `items[index]`",
])
def test_disallows_hidden_or_unmarked_solution_code(text):
    with pytest.raises(InvalidModelOutput):
        enforce_pedagogy("Level 2", "index = len(items)\nitems[index]", None, [text])


def test_prose_and_single_original_quote_are_allowed():
    enforce_pedagogy("Level 2", "items[index]", None, [
        "Một lệnh return có thể trả về danh sách (nếu hợp lệ). Hãy kiểm tra dòng `items[index]`.",
    ])


def test_level_3_matches_backend_contract_and_keeps_suspected_status(tmp_path):
    candidate = {**proposal(), "finding_status": "suspected"}
    fix = "items = [10]\nindex = len(items) - 1\nitems[index]"
    with TestClient(app_for(tmp_path, lambda _: answer(code=fix, finding=candidate))) as client:
        response = client.post(ENDPOINT, json=example_request(), headers=AUTH)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["suggested_code"] == fix
    assert result["target_range"] == {"relative_path": "src/main.py", "start_line": 20, "end_line": 22}
    assert result["findings"][0] == {
        "error_type": "RUNTIME_ERROR", "error_code": "IndexError",
        "error_location": {"relative_path": "src/main.py", "line": 22},
        "root_cause": candidate["root_cause"], "finding_status": "SUSPECTED",
        "confidence": 0.85, "evidence": ["AST [ast-1] (src/main.py:22)", "Runtime log [e1] (src/main.py:22)"],
    }
    assert result["references"] == [] and result["error"] is None
    Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(result)


def test_guardrail_violation_returns_no_candidate_after_two_retries(tmp_path):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        finding = {**proposal(), "root_cause": "Dùng items[-1] để sửa."}
        return answer(finding=finding)

    request = example_request()
    request["hint_level"] = "Level 1"
    with TestClient(app_for(tmp_path, handler)) as client:
        response = client.post(ENDPOINT, json=request, headers=AUTH)
    assert response.status_code == 502
    data = response.json()
    assert data["status"] == "error" and data["error"]["code"] == "GUARDRAIL_VIOLATION"
    assert data["validation"] == {"status": "failed", "retries": 2}
    assert data["answer"] is None and data["suggested_code"] is None and data["findings"] == []
    assert calls == 3


def test_retries_share_one_deadline(tmp_path, monkeypatch):
    assert ai_diagnosis.DEADLINE_SECONDS == 22 and ai_diagnosis.MAX_RETRIES == 2
    monkeypatch.setattr(ai_diagnosis, "DEADLINE_SECONDS", 0.3)
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return answer(code="index = 0")
        await asyncio.sleep(5)
        return answer()

    request = example_request()
    request["hint_level"] = "Level 1"
    with TestClient(app_for(tmp_path, handler)) as client:
        response = client.post(ENDPOINT, json=request, headers=AUTH)
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "LLM_TIMEOUT"
    assert response.json()["validation"]["retries"] == 1
    assert calls == 2
