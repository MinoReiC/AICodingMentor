import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.config import settings
from app.database import db
from app.main import app
from app.schemas import DebugAnalyzeRequest, FileContext
from app.services.orchestrator import run_debug_orchestration


class MistakesAndExtensionsTests(unittest.TestCase):
    def setUp(self):
        self._orig_mock = settings.mock_ai_mode
        self._orig_storage = settings.enable_history_storage
        self._orig_token = settings.module3_internal_token
        settings.mock_ai_mode = True
        settings.enable_history_storage = False
        self.client_a = "550e8400-e29b-41d4-a716-446655440911"
        self.client_b = "550e8400-e29b-41d4-a716-446655440912"
        db.clear_user_mistakes(self.client_a)
        db.clear_user_mistakes(self.client_b)

    def tearDown(self):
        db.clear_user_mistakes(self.client_a)
        db.clear_user_mistakes(self.client_b)
        settings.mock_ai_mode = self._orig_mock
        settings.enable_history_storage = self._orig_storage
        settings.module3_internal_token = self._orig_token

    def test_profile_mistakes_records_and_isolates_clients(self):
        client = TestClient(app)

        res1 = client.post(
            "/api/v1/debug/analyze",
            headers={"X-Client-Id": self.client_a},
            json={
                "request_id": "550e8400-e29b-41d4-a716-446655440901",
                "message": "Kiểm tra vòng lặp này",
                "code": "for i in range(len(arr) + 1):\n    print(arr[i])",
                "language": "python",
                "selected_level": "DETAILED_EXPLANATION",
                "terminal_log": 'Traceback (most recent call last):\n  File "a.py", line 2\nIndexError: list index out of range',
                "user_hypothesis": "Mình đoán vòng lặp vượt quá độ dài danh sách",
                "debug_runtime_state": {
                    "line": 2,
                    "variables": {"i": "3", "api_key": "gsk_secret1234567890abcdef"},
                },
            },
        )
        self.assertEqual(res1.status_code, 200)
        body1 = res1.json()
        self.assertEqual(body1["error_category"], "RUNTIME")
        self.assertTrue(body1["hypothesis_feedback"])
        self.assertEqual(body1["agent_trace"]["analyzer_mode"], "mock")

        prof_a = client.get("/api/v1/profile/mistakes", headers={"X-Client-Id": self.client_a})
        self.assertEqual(prof_a.status_code, 200)
        data_a = prof_a.json()
        self.assertEqual(len(data_a["mistakes"]), 1)
        self.assertEqual(data_a["mistakes"][0]["error_category"], "RUNTIME")
        self.assertEqual(data_a["mistakes"][0]["count"], 1)

        prof_b = client.get("/api/v1/profile/mistakes", headers={"X-Client-Id": self.client_b})
        self.assertEqual(prof_b.status_code, 200)
        self.assertEqual(prof_b.json()["mistakes"], [])

    def test_orchestrator_sanitizes_secrets_and_forwards_recurring_mistakes_and_dap(self):
        settings.mock_ai_mode = False
        settings.module3_internal_token = "test-internal-token"
        db.record_user_mistake(
            client_id=self.client_a,
            language="python",
            error_category="LOGIC",
            error_type="LogicBug",
        )

        captured_payload = {}

        class FakeHttpResponse:
            status_code = 200

            def json(self):
                return {
                    "request_id": captured_payload["request_id"],
                    "session_id": captured_payload["session_id"],
                    "hint_level": "Level 2",
                    "status": "success",
                    "level": "Level 2",
                    "answer": "1. Dấu hiệu\nLỗi tại vòng lặp.\n\n2. Nguyên nhân\nXóa khi duyệt.\n\n3. Cách xác nhận\nThử hai số âm cạnh nhau.",
                    "suggested_code": None,
                    "references": [],
                    "confidence": {"level": "HIGH", "basis": ["DAP variables corroborated"]},
                    "validation": {"status": "passed", "checks": [], "warnings": []},
                    "error_category": "LOGIC",
                    "hypothesis_feedback": "Giả thuyết của bạn đúng trọng tâm vào chỉ số bị dịch.",
                    "agent_trace": {"analyzer_mode": "llm_analyzer", "nodes_executed": ["analyzer", "mentor", "validator"], "retry_count": 0},
                    "error": None,
                }

        async def fake_post(url, json=None, headers=None):
            captured_payload.update(json)
            return FakeHttpResponse()

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.side_effect = fake_post

        req = DebugAnalyzeRequest(
            request_id="550e8400-e29b-41d4-a716-446655440999",
            message="Kiểm tra lỗi logic này",
            code="def f(scores):\n    for s in scores:\n        if s < 0:\n            scores.remove(s)",
            language="python",
            selected_level="DETAILED_EXPLANATION",
            file_context=FileContext(relative_path="scores.py", scope_mode="SELECTION", start_line=1, end_line=4),
            debug_runtime_state={
                "line": 4,
                "variables": {"token": "Bearer secret_jwt_token_123456", "scores": "[10, -5, -8]"},
            },
            user_hypothesis="Xóa phần tử khi duyệt làm dịch chỉ số token=gsk_abc1234567890",
        )

        with patch("app.services.orchestrator.httpx.AsyncClient", return_value=mock_client):
            res = asyncio.run(
                run_debug_orchestration(
                    req,
                    request_id="550e8400-e29b-41d4-a716-446655440999",
                    user_id=self.client_a,
                    client_id=self.client_a,
                )
            )

        self.assertEqual(captured_payload["recurring_mistakes"], ["LOGIC (1 lần - python)"])
        self.assertEqual(captured_payload["debug_runtime_state"]["variables"]["token"], "Bearer [REDACTED]")
        self.assertIn("[REDACTED]", captured_payload["user_hypothesis"])
        self.assertNotIn("gsk_abc1234567890", captured_payload["user_hypothesis"])
        self.assertEqual(res.error_category, "LOGIC")
        self.assertIn("Giả thuyết của bạn", res.hypothesis_feedback)
        self.assertEqual(res.agent_trace["analyzer_mode"], "llm_analyzer")

    def test_oversized_debug_runtime_state_rejected(self):
        client = TestClient(app)
        big_vars = {f"var_{i}": "x" * 200 for i in range(60)}
        res = client.post(
            "/api/v1/debug/analyze",
            headers={"X-Client-Id": self.client_a},
            json={
                "request_id": "550e8400-e29b-41d4-a716-446655440902",
                "message": "Check",
                "code": "x = 1",
                "language": "python",
                "selected_level": "DETAILED_EXPLANATION",
                "debug_runtime_state": {"line": 1, "variables": big_vars},
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("8 KB", res.json()["error"]["message"])


if __name__ == "__main__":
    unittest.main()
