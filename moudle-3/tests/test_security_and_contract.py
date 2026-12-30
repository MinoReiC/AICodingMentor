import unittest
import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import app
from app.guardrails import validate_guidance
from app.schemas import DiagnoseResponse, ValidationReport
from app.security import is_valid_internal_token


class SecurityAndContractTests(unittest.TestCase):
    def test_internal_calls_require_a_configured_matching_bearer_token(self):
        self.assertFalse(is_valid_internal_token(None, "configured-secret"))
        self.assertFalse(is_valid_internal_token("wrong", "configured-secret"))
        self.assertFalse(is_valid_internal_token("configured-secret", ""))
        self.assertTrue(is_valid_internal_token("configured-secret", "configured-secret"))

    def test_backward_compatible_response_keeps_old_fields_and_adds_srs_metadata(self):
        response = DiagnoseResponse(
            request_id="550e8400-e29b-41d4-a716-446655440000",
            session_id="550e8400-e29b-41d4-a716-446655440001",
            hint_level="Level 2",
            level="Level 2",
            answer="Kiểm tra điều kiện dừng.",
            suggested_code=None,
            references=[],
            confidence={"level": "MEDIUM", "basis": ["Có snippet và diagnostic."]},
            validation=ValidationReport(
                status="partial",
                checks=[],
                warnings=["Chưa thực thi chương trình."],
            ),
        )

        data = response.model_dump()
        self.assertEqual(data["answer"], "Kiểm tra điều kiện dừng.")
        self.assertEqual(data["hint_level"], "Level 2")
        self.assertEqual(data["confidence"]["level"], "MEDIUM")
        self.assertEqual(data["validation"]["status"], "partial")

    def test_lower_levels_reject_suggested_code(self):
        with self.assertRaises(ValueError):
            DiagnoseResponse(
                request_id="550e8400-e29b-41d4-a716-446655440000",
                session_id="550e8400-e29b-41d4-a716-446655440001",
                hint_level="Level 1",
                level="Level 1",
                answer="Hãy tự kiểm tra.",
                suggested_code="unsafe()",
                references=[],
            )

    def test_level_three_requires_a_solution_when_evidence_is_sufficient(self):
        violations = validate_guidance(
            level="Level 3",
            answer="Đã xác định lỗi.",
            suggested_code=None,
            source_code="value = values[index]",
            require_solution=True,
        )

        self.assertTrue(violations)

    def test_lower_level_guardrails_keep_level_specific_source_excerpt_limits(self):
        source = "if index < len(items):\n    value = items[index]"
        prose = validate_guidance(
            level="Level 2",
            answer="Hãy tự đối chiếu điều kiện dừng với số phần tử.",
            suggested_code=None,
            source_code=source,
        )
        valid_level2_excerpt = validate_guidance(
            level="Level 2",
            answer="Kiểm tra điều kiện `index < len(items)`.",
            suggested_code=None,
            source_code=source,
        )
        new_level2_expression = validate_guidance(
            level="Level 2",
            answer="Kiểm tra biểu thức `index + 1`.",
            suggested_code=None,
            source_code=source,
        )
        level1_expression = validate_guidance(
            level="Level 1",
            answer="Hãy kiểm tra `index < len(items)`.",
            suggested_code=None,
            source_code=source,
        )
        code_block = validate_guidance(
            level="Level 1",
            answer="```python\nreturn items[index]\n```",
            suggested_code=None,
            source_code=source,
        )

        self.assertEqual(prose, [])
        self.assertEqual(valid_level2_excerpt, [])
        self.assertTrue(new_level2_expression)
        self.assertTrue(level1_expression)
        self.assertTrue(code_block)

    def test_internal_diagnosis_rejects_missing_bearer_token(self):
        request = {
            "request_id": "550e8400-e29b-41d4-a716-446655440000",
            "session_id": "550e8400-e29b-41d4-a716-446655440001",
            "hint_level": "Level 1",
            "message": "Kiểm tra lỗi.",
            "language": "python",
        }
        client = TestClient(app)

        with patch.dict(os.environ, {"MODULE3_INTERNAL_TOKEN": "test-internal-token"}):
            response = client.post("/internal/v1/ai/diagnose", json=request)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "INTERNAL_AUTH_REQUIRED")


if __name__ == "__main__":
    unittest.main()
