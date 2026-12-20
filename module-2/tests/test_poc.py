from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_full_poc_flow():
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    payload_l1 = {
        "request_id": "550e8400-e29b-41d4-a716-446655440000",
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
    r_l1 = client.post("/api/v1/debug/analyze", json=payload_l1, headers={"X-User-Id": "user-01"})
    assert r_l1.status_code == 200
    d1 = r_l1.json()
    assert d1["level"] == "BASIC_HINT"
    assert d1["suggested_code"] is None
    sess_id = d1["session_id"]

    payload_l3 = {
        **payload_l1,
        "request_id": "550e8400-e29b-41d4-a716-446655440001",
        "session_id": sess_id,
        "selected_level": "SOLUTION",
    }
    r_l3 = client.post("/api/v1/debug/analyze", json=payload_l3, headers={"X-User-Id": "user-01"})
    assert r_l3.status_code == 200
    assert "for i in range(len(arr)):" in r_l3.json()["suggested_code"]

    r_sess = client.get(f"/api/v1/sessions/{sess_id}")
    assert r_sess.status_code == 200
    assert len(r_sess.json()["messages"]) == 4

    r_doc = client.post(
        "/api/v1/documents",
        headers={"X-User-Id": "user-01"},
        files={"file": ("notes.pdf", b"%PDF-1.4 fake pdf content", "application/pdf")},
    )
    assert r_doc.status_code == 200
    doc_id = r_doc.json()["document_id"]

    r_forbid = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-User-Id": "user-02"})
    assert r_forbid.status_code == 403

    r_del_ok = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-User-Id": "user-01"})
    assert r_del_ok.status_code == 200

    r_admin = client.post(
        "/api/v1/admin/knowledge",
        headers={"X-Admin-Key": "admin-secret-key-2026"},
        files={"file": ("python_guide.docx", b"PK\x03\x04 fake docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert r_admin.status_code == 200

    r_sync = client.post("/api/v1/admin/knowledge/sync", headers={"X-Admin-Key": "admin-secret-key-2026"})
    assert r_sync.status_code == 200
    assert r_sync.json()["synced"] >= 1
