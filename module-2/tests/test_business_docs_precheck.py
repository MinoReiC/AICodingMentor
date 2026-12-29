"""Tests for Backend pre-flight business document validation & intent routing (Module 2)."""

from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)
CLIENT_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CLIENT_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


@pytest.fixture(autouse=True)
def configure_test_settings(monkeypatch):
    monkeypatch.setattr(settings, "mock_ai_mode", False)
    monkeypatch.setattr(settings, "module3_internal_token", "test-internal-token")


def _analyze_payload(**overrides):
    payload = {
        "request_id": str(uuid4()),
        "session_id": None,
        "message": "Kiểm tra lỗi logic trong hàm tính tổng.",
        "code": "def calculate_order_total(subtotal):\n    return subtotal * 0.85",
        "language": "python",
        "selected_level": "BASIC_HINT",
        "diagnostics": [],
        "terminal_log": None,
        "file_context": {
            "relative_path": "orders.py",
            "scope_mode": "SELECTION",
            "start_line": 1,
            "end_line": 2,
            "document_version": 1,
        },
        "use_user_docs": True,
        "analysis_mode": "AUTO",
        "selected_document_ids": [],
    }
    payload.update(overrides)
    return payload


def test_precheck_blocks_business_docs_without_calling_ai_when_no_user_docs_exist():
    ai_calls = []

    class FailIfCalledClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, *args, **kwargs):
            ai_calls.append((args, kwargs))
            raise AssertionError("Module 3 AI Engine must NOT be called when precheck rejects!")

    with patch("app.services.orchestrator.httpx.AsyncClient", side_effect=FailIfCalledClient):
        resp_explicit = client.post(
            "/api/v1/debug/analyze",
            json=_analyze_payload(analysis_mode="BUSINESS_DOCS"),
            headers={"X-Client-Id": CLIENT_A},
        )
        assert resp_explicit.status_code == 400
        assert resp_explicit.json()["error"]["code"] == "USER_DOCS_REQUIRED"

        resp_auto_keyword = client.post(
            "/api/v1/debug/analyze",
            json=_analyze_payload(
                analysis_mode="AUTO",
                message="Kiểm tra hàm này theo tài liệu cá nhân và quy tắc nghiệp vụ giúp tôi.",
            ),
            headers={"X-Client-Id": CLIENT_A},
        )
        assert resp_auto_keyword.status_code == 400
        assert resp_auto_keyword.json()["error"]["code"] == "USER_DOCS_REQUIRED"

    assert len(ai_calls) == 0


def test_standard_mode_skips_user_docs_and_business_docs_forwards_selected_doc(monkeypatch):
    monkeypatch.setattr(settings, "mock_ai_mode", True)
    upload = client.post(
        "/api/v1/documents",
        headers={"X-Client-Id": CLIENT_A},
        files={
            "file": (
                "order_business_rules.md",
                b"# Rules\nVIP discount under 1,000,000 is 10%, cancelled orders return 0.",
                "text/markdown",
            )
        },
    )
    assert upload.status_code == 200
    doc_body = upload.json()
    assert doc_body["file_type"] == "md"
    assert doc_body["status"] == "SUCCESS"
    doc_id = doc_body["document_id"]

    monkeypatch.setattr(settings, "mock_ai_mode", False)
    captured_requests = []

    class CapturingAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json, **_kwargs):
            captured_requests.append(json)

            class _Resp:
                status_code = 200

                def json(self):
                    return {
                        "request_id": json["request_id"],
                        "session_id": json["session_id"],
                        "hint_level": "Level 1",
                        "status": "success",
                        "level": "Level 1",
                        "answer": "Hãy đối chiếu mức giảm giá với quy tắc trong tài liệu.",
                        "suggested_code": None,
                        "references": [
                            {
                                "title": "order_business_rules.md",
                                "source": "order_business_rules.md#page=1",
                                "programming_language": "plaintext",
                                "snippet": "VIP discount under 1,000,000 is 10%",
                                "document_id": doc_id,
                                "page": 1,
                                "relevance": 0.9,
                            }
                        ],
                        "confidence": {"level": "HIGH", "basis": ["Đối chiếu tài liệu cá nhân."]},
                        "validation": {"status": "passed", "checks": [], "warnings": []},
                        "error": None,
                    }

            return _Resp()

    with patch("app.services.orchestrator.httpx.AsyncClient", side_effect=CapturingAsyncClient):
        # 1. Cross-client access to CLIENT_A's doc is blocked before AI
        r_cross = client.post(
            "/api/v1/debug/analyze",
            json=_analyze_payload(selected_document_ids=[doc_id]),
            headers={"X-Client-Id": CLIENT_B},
        )
        assert r_cross.status_code == 400
        assert r_cross.json()["error"]["code"] == "USER_DOC_INVALID"
        assert len(captured_requests) == 0

        # 2. Standard debug ignores business docs even when user has docs uploaded
        r_std = client.post(
            "/api/v1/debug/analyze",
            json=_analyze_payload(analysis_mode="AUTO", message="Tại sao đoạn code này bị lỗi?"),
            headers={"X-Client-Id": CLIENT_A},
        )
        assert r_std.status_code == 200
        assert r_std.json()["analysis_mode"] == "STANDARD"
        assert r_std.json()["used_user_docs"] == []
        assert captured_requests[-1]["analysis_mode"] == "STANDARD"
        assert captured_requests[-1]["use_user_docs"] is False

        # 3. Selecting a business doc resolves BUSINESS_DOCS + forwards metadata to Module 3
        r_biz = client.post(
            "/api/v1/debug/analyze",
            json=_analyze_payload(
                analysis_mode="AUTO",
                selected_document_ids=[doc_id],
                message="Kiểm tra giúp tôi hàm tính đơn hàng này.",
            ),
            headers={"X-Client-Id": CLIENT_A},
        )
        assert r_biz.status_code == 200
        biz_json = r_biz.json()
        assert biz_json["analysis_mode"] == "BUSINESS_DOCS"
        assert biz_json["used_user_docs"] == ["order_business_rules.md"]
        assert captured_requests[-1]["analysis_mode"] == "BUSINESS_DOCS"
        assert captured_requests[-1]["use_user_docs"] is True
        assert captured_requests[-1]["selected_document_ids"] == [doc_id]
        assert captured_requests[-1]["user_doc_names"] == ["order_business_rules.md"]

    # Cleanup
    monkeypatch.setattr(settings, "mock_ai_mode", True)
    del_resp = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-Client-Id": CLIENT_A})
    assert del_resp.status_code == 200


def test_reuploading_same_filename_dedupes_identical_and_updates_modified_content(monkeypatch):
    monkeypatch.setattr(settings, "mock_ai_mode", True)
    content_v1 = b"# Rules v1\nVIP discount under 1,000,000 is 10%.\n"
    content_v2 = b"# Rules v2\nVIP discount under 1,000,000 is 15% and max total discount is 35%.\n"

    upload_1 = client.post(
        "/api/v1/documents",
        headers={"X-Client-Id": CLIENT_A},
        files={"file": ("srs_rules.md", content_v1, "text/markdown")},
    )
    assert upload_1.status_code == 200
    doc_v1 = upload_1.json()
    doc_id = doc_v1["document_id"]

    # Re-uploading identical bytes keeps the exact same document_id without duplicating entries
    upload_same = client.post(
        "/api/v1/documents",
        headers={"X-Client-Id": CLIENT_A},
        files={"file": ("srs_rules.md", content_v1, "text/markdown")},
    )
    assert upload_same.status_code == 200
    assert upload_same.json()["document_id"] == doc_id

    # Re-uploading modified bytes with the same filename updates in place on the same document_id
    upload_v2 = client.post(
        "/api/v1/documents",
        headers={"X-Client-Id": CLIENT_A},
        files={"file": ("srs_rules.md", content_v2, "text/markdown")},
    )
    assert upload_v2.status_code == 200
    doc_v2 = upload_v2.json()
    assert doc_v2["document_id"] == doc_id
    assert doc_v2["file_size_bytes"] == len(content_v2)

    listed = client.get("/api/v1/documents", headers={"X-Client-Id": CLIENT_A})
    assert listed.status_code == 200
    matching = [d for d in listed.json()["documents"] if d["file_name"] == "srs_rules.md"]
    assert len(matching) == 1
    assert matching[0]["document_id"] == doc_id
    assert matching[0]["file_size_bytes"] == len(content_v2)

    del_resp = client.delete(f"/api/v1/documents/{doc_id}", headers={"X-Client-Id": CLIENT_A})
    assert del_resp.status_code == 200
