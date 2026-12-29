import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from app.ai import (
    AIServiceError,
    DEFAULT_TIMEOUT_SECONDS,
    FixDraft,
    HintDraft,
    MAX_TIMEOUT_SECONDS,
    _is_loopback_url,
    check_llm_health,
    configured_timeout,
    request_guidance,
)


class FakeResponse:
    def __init__(self, content: str, *, status_code: int = 200, json_data: dict | None = None):
        self.content = content
        self.status_code = status_code
        self._json_data = json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            req = httpx.Request("POST", "https://example.invalid/mock")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError("mock error", request=req, response=resp)
        return None

    def json(self):
        if self._json_data is not None:
            return self._json_data
        return {"message": {"content": self.content}}


class RequestGuidanceTests(unittest.IsolatedAsyncioTestCase):
    def test_accepts_local_ollama_on_an_alternate_loopback_port(self):
        self.assertTrue(_is_loopback_url("http://127.0.0.1:11435"))
        self.assertFalse(_is_loopback_url("http://127.0.0.1"))

    def test_timeout_defaults_to_90s_and_accepts_higher_practical_budget(self):
        with patch.dict(os.environ, {"AI_TIMEOUT_SECONDS": ""}, clear=False):
            self.assertEqual(configured_timeout(), float(DEFAULT_TIMEOUT_SECONDS))
            self.assertGreaterEqual(DEFAULT_TIMEOUT_SECONDS, 90)
        with patch.dict(os.environ, {"AI_TIMEOUT_SECONDS": "120"}, clear=False):
            self.assertEqual(configured_timeout(), 120.0)
        with patch.dict(os.environ, {"AI_TIMEOUT_SECONDS": str(MAX_TIMEOUT_SECONDS + 1)}, clear=False):
            with self.assertRaises(AIServiceError) as ctx:
                configured_timeout()
            self.assertEqual(ctx.exception.error_code, "AI_CONFIGURATION_INVALID")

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
        retry_sys = client.post.await_args_list[1].kwargs["json"]["messages"][0]["content"]
        self.assertIn("YÊU CẦU SỬA CẤU TRÚC JSON", retry_sys)

    async def test_repeated_malformed_model_output_returns_ai_invalid_response_not_unavailable(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.return_value = FakeResponse('{"steps": ["incomplete"]}')

        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "http://127.0.0.1:11434", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            with self.assertRaises(AIServiceError) as ctx:
                await request_guidance(
                    '{"message":"test"}',
                    "instructions",
                    step_count=4,
                    allow_code=True,
                )

        self.assertEqual(ctx.exception.error_code, "AI_INVALID_RESPONSE")
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertEqual(client.post.await_count, 3)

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
        retry_messages = client.post.await_args_list[1].kwargs["json"]["messages"]
        retry_instructions = retry_messages[0]["content"]
        self.assertIn("chỉ giữ tối đa một biểu thức ngắn", retry_instructions)
        self.assertFalse(any(m.get("role") == "assistant" for m in retry_messages))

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

    async def test_sends_structured_request_to_openai_compatible_cloud_llm(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        fenced_json = "```json\n" + json.dumps({"steps": ["Kiểm tra biến chỉ số"], "reference_ids": []}) + "\n```"
        client.post.return_value = FakeResponse(
            "",
            json_data={"choices": [{"message": {"content": fenced_json}}]},
        )

        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "openai_compatible",
                "LLM_BASE_URL": "https://api.groq.com/openai/v1/",
                "LLM_MODEL": "qwen-2.5-coder-32b",
                "LLM_API_KEY": "secret-cloud-key",
                "AI_TIMEOUT_SECONDS": "22",
            },
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "Chỉ giải thích bằng lời thường.",
                step_count=1,
                allow_code=False,
                available_reference_ids=[],
            )

        self.assertIsInstance(result, HintDraft)
        self.assertEqual(result.steps, ["Kiểm tra biến chỉ số"])
        args, kwargs = client.post.await_args
        self.assertEqual(args[0], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-cloud-key")
        self.assertEqual(kwargs["json"]["model"], "qwen-2.5-coder-32b")
        self.assertEqual(kwargs["json"]["response_format"]["type"], "json_schema")

    async def test_openai_compatible_falls_back_to_json_object_when_json_schema_rejected(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.side_effect = [
            FakeResponse("", status_code=400, json_data={"error": "json_schema unsupported"}),
            FakeResponse(
                "",
                json_data={"choices": [{"message": {"content": json.dumps({"steps": ["Kiểm tra log"], "suggested_code": "x = 1"})}}]},
            ),
        ]

        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "openai_compatible",
                "LLM_BASE_URL": "https://gpu.example.com/v1",
                "LLM_MODEL": "qwen2.5-coder:7b",
                "AI_TIMEOUT_SECONDS": "22",
            },
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "Sửa tối thiểu.",
                step_count=1,
                allow_code=True,
            )

        self.assertIsInstance(result, FixDraft)
        self.assertEqual(result.suggested_code, "x = 1")
        self.assertEqual(client.post.await_args_list[1].kwargs["json"]["response_format"], {"type": "json_object"})

    async def test_remote_ollama_allowed_only_when_explicitly_enabled(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.return_value = FakeResponse(json.dumps({"steps": ["Kiểm tra giới hạn"]}))

        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "ollama",
                "OLLAMA_BASE_URL": "https://gpu-ollama.example.com:11434",
                "ALLOW_REMOTE_OLLAMA": "true",
                "LLM_API_KEY": "gpu-token",
                "AI_TIMEOUT_SECONDS": "22",
            },
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "instructions",
                step_count=1,
                allow_code=False,
            )

        self.assertEqual(result.steps, ["Kiểm tra giới hạn"])
        args, kwargs = client.post.await_args
        self.assertEqual(args[0], "https://gpu-ollama.example.com:11434/api/chat")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer gpu-token")

    async def test_openai_compatible_health_probe_checks_models_and_auth(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.get.side_effect = [
            FakeResponse("", json_data={"data": [{"id": "qwen-2.5-coder-32b"}]}),
            FakeResponse("", status_code=401, json_data={}),
        ]

        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "openai_compatible",
                "LLM_BASE_URL": "https://api.groq.com/openai/v1",
                "LLM_MODEL": "qwen-2.5-coder-32b",
                "LLM_API_KEY": "valid-key",
            },
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            provider, model, status_ok = await check_llm_health()
            _, _, status_auth = await check_llm_health()

        self.assertEqual((provider, model, status_ok), ("openai_compatible", "qwen-2.5-coder-32b", "up"))
        self.assertEqual(status_auth, "auth_error")


if __name__ == "__main__":
    unittest.main()
