import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from app.ai import AIServiceError, FixDraft, HintDraft, _is_loopback_url, request_guidance


class FakeResponse:
    def __init__(self, content: str):
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"message": {"content": self.content}}


class RequestGuidanceTests(unittest.IsolatedAsyncioTestCase):
    def test_accepts_local_ollama_on_an_alternate_loopback_port(self):
        self.assertTrue(_is_loopback_url("http://127.0.0.1:11435"))
        self.assertFalse(_is_loopback_url("http://127.0.0.1"))

    async def test_sends_schema_constrained_request_to_local_ollama(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.return_value = FakeResponse(json.dumps({"steps": ["Kiểm tra đầu vào"]}))

        with patch.dict(
            os.environ,
            {
                "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
                "OLLAMA_MODEL": "qwen2.5-coder:3b",
                "AI_TIMEOUT_SECONDS": "22",
            },
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "Hướng dẫn kiểm tra",
                step_count=1,
                allow_code=False,
            )

        self.assertIsInstance(result, HintDraft)
        client.post.assert_awaited_once()
        args, kwargs = client.post.await_args
        self.assertEqual(args[0], "http://127.0.0.1:11434/api/chat")
        self.assertEqual(kwargs["json"]["model"], "qwen2.5-coder:3b")
        self.assertFalse(kwargs["json"]["stream"])
        self.assertEqual(kwargs["json"]["format"]["properties"]["steps"]["minItems"], 1)

    async def test_accepts_fix_schema_only_when_code_is_allowed(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.return_value = FakeResponse(
            json.dumps({"steps": ["Sửa điều kiện"], "suggested_code": "if valid:"})
        )

        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "http://localhost:11434", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "Cho phép bản sửa tối thiểu",
                step_count=1,
                allow_code=True,
            )

        self.assertIsInstance(result, FixDraft)
        self.assertEqual(result.suggested_code, "if valid:")

    async def test_rejects_non_local_ollama_url_before_sending_source(self):
        client = AsyncMock()
        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "https://example.com:11434", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            with self.assertRaises(AIServiceError):
                await request_guidance(
                    '{"private_code":"do not send"}',
                    "instructions",
                    step_count=1,
                    allow_code=False,
                )

        client.post.assert_not_awaited()

    async def test_retries_malformed_model_output_once_and_accepts_valid_retry(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.side_effect = [
            FakeResponse('{"steps": []}'),
            FakeResponse(json.dumps({"steps": ["Kiểm tra"]})),
        ]

        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "http://127.0.0.1:11434", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "instructions",
                step_count=1,
                allow_code=False,
            )

        self.assertEqual(result.steps, ["Kiểm tra"])
        self.assertEqual(client.post.await_count, 2)

    async def test_retry_for_lower_level_guardrail_includes_level_specific_guidance(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.side_effect = [
            FakeResponse(json.dumps({"steps": ["Kiểm tra `index + 1`"]})),
            FakeResponse(json.dumps({"steps": ["Hãy đối chiếu giới hạn vòng lặp."]})),
        ]

        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "http://127.0.0.1:11434", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "Chỉ trả lời bằng lời thường.",
                step_count=1,
                allow_code=False,
                output_validator=lambda draft: (
                    ["Level 1–2 không được chứa inline code."]
                    if "`" in draft.steps[0]
                    else []
                ),
            )

        self.assertEqual(result.steps, ["Hãy đối chiếu giới hạn vòng lặp."])
        retry_instructions = client.post.await_args_list[1].kwargs["json"]["messages"][0]["content"]
        self.assertIn("chỉ giữ tối đa một biểu thức ngắn", retry_instructions)

    async def test_repeated_guardrail_violation_returns_guardrail_violation_error_code(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.return_value = FakeResponse(json.dumps({"steps": ["Kiểm tra `index + 1`"]}))

        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "http://host.docker.internal:11435", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            with self.assertRaises(AIServiceError) as ctx:
                await request_guidance(
                    '{"message":"test"}',
                    "Chỉ trả lời bằng lời thường.",
                    step_count=1,
                    allow_code=False,
                    output_validator=lambda _draft: ["Level 1 không được tiết lộ biểu thức."],
                )

        self.assertEqual(ctx.exception.error_code, "GUARDRAIL_VIOLATION")
        self.assertEqual(client.post.await_count, 3)


if __name__ == "__main__":
    unittest.main()
