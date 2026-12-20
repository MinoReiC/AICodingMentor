import pytest
from uuid import uuid4
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)
CLIENT_A = "d2719b76-95d2-4e56-aeb9-ea5cf74b9d1c"
CLIENT_B = "4333d8aa-1d3b-4b6f-9f22-2e6d9d3e1a20"


@pytest.fixture(autouse=True)
def mock_ai_mode(monkeypatch):
    monkeypatch.setattr(settings, "mock_ai_mode", True)
    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key")


def test_full_poc_flow():
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] in {"healthy", "degraded"}

    payload_l1 = {
        "request_id": str(uuid4()),
        "session_id": None,
        "message": "Giải thích lỗi IndexError giúp tôi?",
        "code": "def sum_elements(arr):\n    total = 0\n    for i in range(len(arr) + 1):\n        total += arr[i]\n    return total",
        "language": "python",
        "selected_level": "BASIC_HINT",
        "diagnostics": [
            {
                "message": "Variable index out of range",
                "severity": "Error",
                "file": "src/main.py",
                "start_line": 3,
                "start_column": 18,
                "end_line": 3,
                "end_column": 24,
                "source": "pylance",
            }
        ],
        "terminal_log": "IndexError: list index out of range",
        "file_context": {
            "relative_path": "src/main.py",
            "scope_mode": "SELECTION",
            "start_line": 1,
            "end_line": 5,
        },
        "use_user_docs": True,
    }
    r_l1 = client.post("/api/v1/debug/analyze", json=payload_l1, headers={"X-Client-Id": CLIENT_A})
    assert r_l1.status_code == 200
    d1 = r_l1.json()
    assert d1["level"] == "BASIC_HINT"
    assert d1["suggested_code"] is None
    sess_id = d1["session_id"]

    payload_l3 = {
        **payload_l1,
        "request_id": str(uuid4()),
        "session_id": sess_id,
        "selected_level": "SOLUTION",
    }
    r_l3 = client.post("/api/v1/debug/analyze", json=payload_l3, headers={"X-Client-Id": CLIENT_A})
    assert r_l3.status_code == 200
    assert "for i in range(len(arr)):" in r_l3.json()["suggested_code"]

    r_sess = client.get(f"/api/v1/sessions/{sess_id}", headers={"X-Client-Id": CLIENT_A})
    assert r_sess.status_code == 200
    assert len(r_sess.json()["messages"]) == 4
    r_sess_other_client = client.get(f"/api/v1/sessions/{sess_id}", headers={"X-Client-Id": CLIENT_B})
    assert r_sess_other_client.status_code == 404
    r_delete_session = client.delete(f"/api/v1/sessions/{sess_id}", headers={"X-Client-Id": CLIENT_A})
    assert r_delete_session.status_code == 200

    r_doc = client.post(
        "/api/v1/documents",
        headers={"X-Client-Id": CLIENT_A},
        files={"file": ("notes.pdf", b"%PDF-1.4 fake pdf content", "application/pdf")},
    )
    assert r_doc.status_code == 200
    doc_id = r_doc.json()["document_id"]

    r_forbid = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-Client-Id": CLIENT_B})
    assert r_forbid.status_code == 403

    r_del_ok = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-Client-Id": CLIENT_A})
    assert r_del_ok.status_code == 200

    r_admin = client.post(
        "/api/v1/admin/knowledge",
        headers={"X-Admin-Key": "test-admin-key"},
        files={"file": ("python_guide.docx", b"PK\x03\x04 fake docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert r_admin.status_code == 200
    admin_doc_id = r_admin.json()["document_id"]

    try:
        r_sync = client.post("/api/v1/admin/knowledge/sync", headers={"X-Admin-Key": "test-admin-key"})
        assert r_sync.status_code == 200
        assert r_sync.json()["synced"] >= 1
    finally:
        r_admin_delete = client.delete(
            f"/api/v1/admin/knowledge/{admin_doc_id}",
            headers={"X-Admin-Key": "test-admin-key"},
        )
        assert r_admin_delete.status_code == 200


def test_missing_or_invalid_client_id_is_rejected():
    payload = {
        "request_id": "550e8400-e29b-41d4-a716-446655440002",
        "message": "Kiểm tra lỗi.",
        "selected_level": "BASIC_HINT",
    }

    missing = client.post("/api/v1/debug/analyze", json=payload)
    invalid = client.post(
        "/api/v1/debug/analyze",
        json=payload,
        headers={"X-Client-Id": "integration-user"},
    )

    assert missing.status_code == 400
    assert invalid.status_code == 400
