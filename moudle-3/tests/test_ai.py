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
    configured_llm,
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
        self.assertEqual(kwargs["json"]["options"]["num_ctx"], 8192)

    def test_num_ctx_defaults_to_8192_and_validates_override(self):
        with patch.dict(os.environ, {"OLLAMA_NUM_CTX": ""}, clear=False):
            self.assertEqual(configured_llm().num_ctx, 8192)
        with patch.dict(os.environ, {"OLLAMA_NUM_CTX": "16384"}, clear=False):
            self.assertEqual(configured_llm().num_ctx, 16384)
        with patch.dict(os.environ, {"OLLAMA_NUM_CTX": "512"}, clear=False):
            with self.assertRaises(AIServiceError) as ctx:
                configured_llm()
            self.assertEqual(ctx.exception.error_code, "AI_CONFIGURATION_INVALID")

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
        retry_messages = client.post.await_args_list[1].kwargs["json"]["messages"]
        self.assertEqual(retry_messages[0]["content"], "instructions")
        self.assertIn("YÊU CẦU SỬA CẤU TRÚC JSON", retry_messages[-1]["content"])

    async def test_ollama_truncated_output_with_done_reason_length_is_retried(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.side_effect = [
            FakeResponse(
                "",
                json_data={
                    "message": {"content": json.dumps({"steps": ["Kiểm tra"]})},
                    "done_reason": "length",
                },
            ),
            FakeResponse(json.dumps({"steps": ["Kiểm tra lại điều kiện dừng."]})),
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

        self.assertEqual(result.steps, ["Kiểm tra lại điều kiện dừng."])
        self.assertEqual(client.post.await_count, 2)
        retry_messages = client.post.await_args_list[1].kwargs["json"]["messages"]
        self.assertEqual(retry_messages[0]["content"], "instructions")
        self.assertIn("YÊU CẦU SỬA CẤU TRÚC JSON", retry_messages[-1]["content"])

    async def test_deferred_mode_still_retries_truncated_json(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.side_effect = [
            FakeResponse(
                "",
                json_data={
                    "message": {"content": json.dumps({"steps": ["Kiểm tra"]})},
                    "done_reason": "length",
                },
            ),
            FakeResponse(json.dumps({"steps": ["Kiểm tra lại điều kiện dừng."]})),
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
                max_attempts=1,
                defer_validation_retry=True,
            )

        self.assertEqual(result.steps, ["Kiểm tra lại điều kiện dừng."])
        self.assertEqual(client.post.await_count, 2)
        retry_messages = client.post.await_args_list[1].kwargs["json"]["messages"]
        self.assertEqual(retry_messages[0]["content"], "instructions")
        self.assertIn("YÊU CẦU SỬA CẤU TRÚC JSON", retry_messages[-1]["content"])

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

    async def test_deferred_language_only_violation_is_repaired_with_a_small_rewrite_call(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.side_effect = [
            FakeResponse(json.dumps({"steps": ["Rerun the code snippet to ensure the errors are resolved."]})),
            FakeResponse(json.dumps({"step": "Chạy lại đoạn mã để kiểm tra lỗi đã được khắc phục chưa."})),
        ]
        violation = "Bước 1 không phải tiếng Việt có dấu; toàn bộ steps phải viết bằng tiếng Việt."

        def validator(draft):
            return [violation] if "Rerun" in draft.steps[0] else []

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
                output_validator=validator,
                max_attempts=1,
                defer_validation_retry=True,
            )

        self.assertEqual(result.steps, ["Chạy lại đoạn mã để kiểm tra lỗi đã được khắc phục chưa."])
        self.assertEqual(client.post.await_count, 2)
        repair_payload = client.post.await_args_list[1].kwargs["json"]
        self.assertEqual(repair_payload["format"]["properties"]["step"]["type"], "string")
        self.assertIn("tiếng Việt", repair_payload["messages"][0]["content"])
        self.assertIn("tiếng Việt", repair_payload["messages"][1]["content"])

    async def test_deferred_meta_leak_in_step_is_repaired_without_full_retry(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.post.side_effect = [
            FakeResponse(
                json.dumps(
                    {
                        "steps": ["Kiểm tra chỉ số vượt mảng.", "suggested_code"],
                        "suggested_code": "def sum_pairs(arr):\n    return sum(arr)\n",
                    }
                )
            ),
            FakeResponse(json.dumps({"step": "Đối chiếu cận trên vòng lặp với phần tử cuối của mảng."})),
        ]
        short_violation = (
            "Bước 2 trong steps quá ngắn hoặc rỗng (tối thiểu 20 ký tự); "
            "mỗi bước phải chứa 1–2 câu trả lời đầy đủ."
        )
        meta_violation = (
            "Bước 2 chứa tên khóa/thành phần nội bộ của hệ thống; "
            "không được nhắc tới suggested_code, reference_ids, static_analysis, JSON hay tên khóa nội bộ trong steps."
        )

        def validator(draft):
            return [short_violation, meta_violation] if "suggested_code" in draft.steps[1] else []

        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "http://127.0.0.1:11434", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                '{"message":"test"}',
                "instructions",
                step_count=2,
                allow_code=True,
                output_validator=validator,
                max_attempts=1,
                defer_validation_retry=True,
            )

        self.assertEqual(result.steps[1], "Đối chiếu cận trên vòng lặp với phần tử cuối của mảng.")
        self.assertEqual(result.steps[0], "Kiểm tra chỉ số vượt mảng.")
        self.assertEqual(result.suggested_code, "def sum_pairs(arr):\n    return sum(arr)\n")
        self.assertEqual(client.post.await_count, 2)
        repair_user = client.post.await_args_list[1].kwargs["json"]["messages"][1]["content"]
        self.assertIn("quá ngắn", repair_user)
        self.assertNotIn("suggested_code", repair_user)

    async def test_deferred_heading_fix_step_is_rebuilt_deterministically_from_code_diff(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        source = "def sum_pairs(arr):\n    total = 0\n    for i in range(len(arr)):\n        total += arr[i + 1]\n    return total\n"
        fixed = "def sum_pairs(arr):\n    total = 0\n    for i in range(len(arr)):\n        total += arr[i]\n    return total\n"
        client.post.return_value = FakeResponse(
            json.dumps(
                {
                    "steps": [
                        "Hàm sum_pairs tại dòng 4 truy cập phần tử kế tiếp gây lỗi chỉ số.",
                        "Vòng lặp chạy tới phần tử cuối nhưng cộng thêm một vào chỉ số truy cập.",
                        "Hướng sửa",
                        "Chạy lại thử với danh sách rỗng để kiểm tra kết quả.",
                    ],
                    "suggested_code": fixed,
                }
            )
        )
        short_violation = "Bước 3 trong steps quá ngắn hoặc rỗng (tối thiểu 20 ký tự); mỗi bước phải chứa 1–2 câu trả lời đầy đủ."

        def validator(draft):
            return [short_violation] if draft.steps[2] == "Hướng sửa" else []

        input_data = json.dumps(
            {
                "request_context_untrusted": {
                    "code_snippet": source,
                    "line_offset": 1,
                }
            },
            ensure_ascii=False,
        )
        with patch.dict(
            os.environ,
            {"OLLAMA_BASE_URL": "http://127.0.0.1:11434", "AI_TIMEOUT_SECONDS": "22"},
            clear=False,
        ), patch("app.ai.httpx.AsyncClient", return_value=client):
            result = await request_guidance(
                input_data,
                "instructions",
                step_count=4,
                allow_code=True,
                output_validator=validator,
                max_attempts=1,
                defer_validation_retry=True,
            )

        client.post.assert_awaited_once()
        self.assertEqual(
            result.steps[2],
            "Thay đổi dòng 4 từ total += arr[i + 1] thành total += arr[i] để khắc phục lỗi đã nêu.",
        )
        self.assertEqual(result.steps[0], "Hàm sum_pairs tại dòng 4 truy cập phần tử kế tiếp gây lỗi chỉ số.")
        self.assertEqual(result.suggested_code, fixed)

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
