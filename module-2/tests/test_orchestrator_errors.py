import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.exceptions import AppException
from app.schemas import DebugAnalyzeRequest
from app.services import orchestrator


class FakeResponse:
    def __init__(self, status_code: int, body: dict):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class FakeAsyncClient:
    def __init__(self, response: FakeResponse, **_kwargs):
        self.response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def post(self, *_args, **_kwargs):
        return self.response


def _request() -> DebugAnalyzeRequest:
    return DebugAnalyzeRequest(
        request_id=uuid4(),
        message="Giải thích lỗi.",
        code="print('test')",
        language="python",
        selected_level="BASIC_HINT",
    )


def _run_with_module3_error(status_code: int, body: dict) -> AppException:
    fake_client = lambda **kwargs: FakeAsyncClient(FakeResponse(status_code, body), **kwargs)
    with (
        patch.object(orchestrator.settings, "mock_ai_mode", False),
        patch.object(orchestrator.settings, "module3_internal_token", "test-token"),
        patch.object(orchestrator.db, "session_owner", return_value=None),
        patch.object(orchestrator.db, "get_recent_messages", return_value=[]),
        patch.object(orchestrator.db, "log_audit"),
        patch("app.services.orchestrator.httpx.AsyncClient", side_effect=fake_client),
    ):
        with pytest.raises(AppException) as exc_info:
            asyncio.run(
                orchestrator.run_debug_orchestration(
                    _request(),
                    request_id=str(uuid4()),
                    user_id=str(uuid4()),
                    client_id=str(uuid4()),
                )
            )
    return exc_info.value


def test_module3_provider_failure_maps_to_service_unavailable():
    error = _run_with_module3_error(
        502,
        {"error": {"code": "AI_ENGINE_UNAVAILABLE"}},
    )

    assert error.status_code == 503
    assert error.code == "AI_SERVICE_UNAVAILABLE"


def test_module3_invalid_output_maps_to_bad_gateway():
    error = _run_with_module3_error(
        502,
        {"error": {"code": "AI_INVALID_RESPONSE"}},
    )

    assert error.status_code == 502
    assert error.code == "AI_INVALID_RESPONSE"


def test_module3_timeout_maps_to_gateway_timeout():
    error = _run_with_module3_error(
        504,
        {"error": {"code": "LLM_TIMEOUT"}},
    )

    assert error.status_code == 504
    assert error.code == "AI_ENGINE_TIMEOUT"


def test_module3_unsupported_language_maps_to_bad_request():
    error = _run_with_module3_error(
        422,
        {"error": {"code": "UNSUPPORTED_LANGUAGE", "message": "Ngôn ngữ chưa hỗ trợ."}},
    )

    assert error.status_code == 400
    assert error.code == "UNSUPPORTED_LANGUAGE"


def test_module3_guardrail_violation_preserves_srs_code():
    error = _run_with_module3_error(
        502,
        {"error": {"code": "GUARDRAIL_VIOLATION", "message": "Vi phạm guardrail."}},
    )

    assert error.status_code == 502
    assert error.code == "GUARDRAIL_VIOLATION"


def test_config_rejects_live_mode_without_internal_token():
    from pydantic import ValidationError
    from app.config import Settings

    with pytest.raises(ValidationError):
        Settings(_env_file=None, mock_ai_mode=False, module3_internal_token="")


def test_file_context_accepts_document_version_and_rejects_invalid_values():
    from pydantic import ValidationError
    from app.schemas import FileContext

    ctx_int = FileContext(relative_path="src/main.py", document_version=3)
    ctx_str = FileContext(relative_path="src/main.py", document_version="v12")
    assert ctx_int.document_version == 3
    assert ctx_str.document_version == "v12"

    with pytest.raises(ValidationError):
        FileContext(relative_path="src/main.py", document_version=-1)
    with pytest.raises(ValidationError):
        FileContext(relative_path="src/main.py", document_version="   ")
