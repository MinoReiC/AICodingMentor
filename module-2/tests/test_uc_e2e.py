"""Automated UC-E2E-01..03 acceptance tests for Module 2 Backend Orchestrator."""

import io
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services import orchestrator

client = TestClient(app)
CLIENT_A = "11111111-1111-4111-8111-111111111111"
CLIENT_B = "22222222-2222-4222-8222-222222222222"


@pytest.fixture(autouse=True)
def default_test_settings(monkeypatch):
    monkeypatch.setattr(settings, "mock_ai_mode", True)
    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key")
    monkeypatch.setattr(settings, "module3_internal_token", "test-internal-token")


def _base_debug_payload(**overrides):
    payload = {
        "request_id": str(uuid4()),
        "session_id": None,
        "message": "Giải thích lỗi vòng lặp.",
        "code": (
            "def sum_elements(arr):\n"
            "    total = 0\n"
            "    for i in range(len(arr) + 1):\n"
            "        total += arr[i]\n"
            "    return total"
        ),
        "language": "python",
        "selected_level": "BASIC_HINT",
        "diagnostics": [
            {
                "message": "Variable index out of range",
                "severity": "Error",
                "file": "src/main.py",
                "start_line": 3,
                "source": "pylance",
            }
        ],
        "terminal_log": "IndexError: list index out of range",
        "file_context": {
            "relative_path": "src/main.py",
            "scope_mode": "SELECTION",
            "start_line": 1,
            "end_line": 5,
            "document_version": 7,
        },
        "use_user_docs": True,
    }
    payload.update(overrides)
    return payload


def test_uc_e2e_01_three_levels_session_and_document_version():
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["components"]["backend"] == "up"

    r1 = client.post(
        "/api/v1/debug/analyze",
        json=_base_debug_payload(selected_level="BASIC_HINT"),
        headers={"X-Client-Id": CLIENT_A},
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["level"] == "BASIC_HINT"
    assert b1["suggested_code"] is None
    sess_id = b1["session_id"]

    r2 = client.post(
        "/api/v1/debug/analyze",
        json=_base_debug_payload(session_id=sess_id, selected_level="DETAILED_EXPLANATION"),
        headers={"X-Client-Id": CLIENT_A},
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["level"] == "DETAILED_EXPLANATION"
    assert b2["suggested_code"] is None

    r3 = client.post(
        "/api/v1/debug/analyze",
        json=_base_debug_payload(session_id=sess_id, selected_level="SOLUTION"),
        headers={"X-Client-Id": CLIENT_A},
    )
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["level"] == "SOLUTION"
    assert b3["suggested_code"] is not None

    sessions = client.get("/api/v1/sessions", headers={"X-Client-Id": CLIENT_A})
    assert sessions.status_code == 200
    assert any(s["session_id"] == sess_id for s in sessions.json()["sessions"])

    detail = client.get(f"/api/v1/sessions/{sess_id}", headers={"X-Client-Id": CLIENT_A})
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) == 6

    deleted = client.delete(f"/api/v1/sessions/{sess_id}", headers={"X-Client-Id": CLIENT_A})
    assert deleted.status_code == 200


def test_uc_e2e_02_user_and_global_document_lifecycle():
    upload = client.post(
        "/api/v1/documents",
        headers={"X-Client-Id": CLIENT_A},
        files={"file": ("notes.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF", "application/pdf")},
    )
    assert upload.status_code == 200
    doc_id = upload.json()["document_id"]

    listed = client.get("/api/v1/documents", headers={"X-Client-Id": CLIENT_A})
    assert listed.status_code == 200
    assert any(d["document_id"] == doc_id for d in listed.json()["documents"])

    forbidden = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-Client-Id": CLIENT_B})
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"

    deleted = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-Client-Id": CLIENT_A})
    assert deleted.status_code == 200

    unauth_admin = client.get("/api/v1/admin/knowledge")
    assert unauth_admin.status_code in (401, 403)


def test_uc_e2e_03_error_cases_400_404_413_502_503_504(monkeypatch):
    # 400 INVALID_PAYLOAD (missing X-Client-Id & empty request)
    bad_client = client.post("/api/v1/debug/analyze", json=_base_debug_payload())
    assert bad_client.status_code == 400
    assert bad_client.json()["error"]["code"] == "INVALID_PAYLOAD"

    empty_req = client.post(
        "/api/v1/debug/analyze",
        json={"request_id": str(uuid4()), "message": "", "code": "", "selected_level": "BASIC_HINT"},
        headers={"X-Client-Id": CLIENT_A},
    )
    assert empty_req.status_code == 400
    assert empty_req.json()["error"]["code"] == "INVALID_PAYLOAD"

    # 404 SESSION_NOT_FOUND (missing session or cross-client session)
    r_sess = client.post(
        "/api/v1/debug/analyze",
        json=_base_debug_payload(),
        headers={"X-Client-Id": CLIENT_A},
    )
    sess_id = r_sess.json()["session_id"]
    r_other = client.post(
        "/api/v1/debug/analyze",
        json=_base_debug_payload(session_id=sess_id),
        headers={"X-Client-Id": CLIENT_B},
    )
    assert r_other.status_code == 404
    assert r_other.json()["error"]["code"] == "SESSION_NOT_FOUND"
    client.delete(f"/api/v1/sessions/{sess_id}", headers={"X-Client-Id": CLIENT_A})

    r_missing_sess = client.get(f"/api/v1/sessions/{uuid4()}", headers={"X-Client-Id": CLIENT_A})
    assert r_missing_sess.status_code == 404

    # 413 PAYLOAD_TOO_LARGE (> 512 KB)
    oversized = _base_debug_payload(code="x = 1\n" * 100000)
    r_413 = client.post("/api/v1/debug/analyze", json=oversized, headers={"X-Client-Id": CLIENT_A})
    assert r_413.status_code == 413
    assert r_413.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

    # Live-mode HTTP error propagation: 400 UNSUPPORTED_LANGUAGE, 502 GUARDRAIL_VIOLATION, 503, 504
    monkeypatch.setattr(settings, "mock_ai_mode", False)

    class FakeResp:
        def __init__(self, status_code, body):
            self.status_code = status_code
            self._body = body

        def json(self):
            return self._body

    def make_client(exc=None, resp=None):
        class _Client:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def post(self, *_args, **_kwargs):
                if exc:
                    raise exc
                return resp

        return lambda **kwargs: _Client(**kwargs)

    # 400 UNSUPPORTED_LANGUAGE from Module 3 422
    with patch("app.services.orchestrator.httpx.AsyncClient", side_effect=make_client(resp=FakeResp(422, {"error": {"code": "UNSUPPORTED_LANGUAGE", "message": "Unsupported"}}))):
        r_400_lang = client.post("/api/v1/debug/analyze", json=_base_debug_payload(language="ruby"), headers={"X-Client-Id": CLIENT_A})
        assert r_400_lang.status_code == 400
        assert r_400_lang.json()["error"]["code"] == "UNSUPPORTED_LANGUAGE"

    # 502 GUARDRAIL_VIOLATION
    with patch("app.services.orchestrator.httpx.AsyncClient", side_effect=make_client(resp=FakeResp(502, {"error": {"code": "GUARDRAIL_VIOLATION", "message": "Vi phạm"}}))):
        r_502 = client.post("/api/v1/debug/analyze", json=_base_debug_payload(), headers={"X-Client-Id": CLIENT_A})
        assert r_502.status_code == 502
        assert r_502.json()["error"]["code"] == "GUARDRAIL_VIOLATION"

    # 503 AI_SERVICE_UNAVAILABLE (connection error)
    with patch("app.services.orchestrator.httpx.AsyncClient", side_effect=make_client(exc=httpx.ConnectError("down"))):
        r_503 = client.post("/api/v1/debug/analyze", json=_base_debug_payload(), headers={"X-Client-Id": CLIENT_A})
        assert r_503.status_code == 503
        assert r_503.json()["error"]["code"] == "AI_SERVICE_UNAVAILABLE"

    # 504 AI_ENGINE_TIMEOUT
    with patch("app.services.orchestrator.httpx.AsyncClient", side_effect=make_client(exc=httpx.ReadTimeout("timeout"))):
        r_504 = client.post("/api/v1/debug/analyze", json=_base_debug_payload(), headers={"X-Client-Id": CLIENT_A})
        assert r_504.status_code == 504
        assert r_504.json()["error"]["code"] == "AI_ENGINE_TIMEOUT"
