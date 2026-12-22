import asyncio

import pytest
from pydantic import ValidationError

from app.exceptions import AppException
from app.schemas import (
    DebugAnalyzeRequest,
    DebugAnalyzeResponse,
    ProjectFileContext,
)
from app.services import orchestrator


def test_debug_request_accepts_bounded_project_files():
    request = DebugAnalyzeRequest(
        message="Why does the call fail?",
        code="run()",
        project_files=[
            {
                "relative_path": "src/helper.py",
                "content": "def run():\n    return helper()",
            }
        ],
    )

    assert request.project_files[0].relative_path == "src/helper.py"
    assert request.project_files[0].content.endswith("helper()")


def test_terminal_round_is_bounded_and_terminal_request_requires_safe_command():
    request = DebugAnalyzeRequest(
        message="Check failing test",
        code="run()",
        terminal_round=2,
    )
    assert request.terminal_round == 2

    with pytest.raises(ValidationError):
        DebugAnalyzeRequest(
            message="Check failing test",
            code="run()",
            terminal_round=3,
        )

    manual_context_response = DebugAnalyzeResponse(
        request_id="request",
        session_id="session",
        status="need_more_context",
        level="BASIC_HINT",
        answer="Please provide the referenced file.",
        required_context=[],
    )
    assert manual_context_response.required_context == []

    response = DebugAnalyzeResponse(
        request_id="request",
        session_id="session",
        status="need_terminal",
        level="BASIC_HINT",
        answer="Run the test to confirm the failure.",
        terminal_command="pytest -q",
    )
    assert response.terminal_command == "pytest -q"

    with pytest.raises(ValidationError):
        DebugAnalyzeResponse(
            request_id="request",
            session_id="session",
            status="need_terminal",
            level="BASIC_HINT",
            answer="Run the command.",
            terminal_command="pytest && whoami",
        )


@pytest.mark.parametrize(
    "relative_path",
    ["../secret.py", ".env", "C:\\project\\main.py", "node_modules/lib/index.js"],
)
def test_project_file_rejects_unsafe_paths(relative_path):
    with pytest.raises(ValidationError):
        ProjectFileContext(relative_path=relative_path, content="code")


def test_debug_request_rejects_project_context_over_aggregate_limit():
    files = [
        {
            "relative_path": f"src/file_{index}.py",
            "content": "x" * 8192,
        }
        for index in range(4)
    ]

    with pytest.raises(ValidationError, match="Total project context"):
        DebugAnalyzeRequest(message="Explain", code="run()", project_files=files)


def test_debug_request_accepts_bounded_project_map_only_in_project_mode():
    request = DebugAnalyzeRequest(
        message="How is this project organized?",
        code="",
        context_mode="PROJECT",
        workspace_files=["src/main.py", "src/helpers/math.py"],
    )

    assert request.context_mode == "PROJECT"
    assert len(request.workspace_files) == 2

    with pytest.raises(ValidationError, match="requires context_mode"):
        DebugAnalyzeRequest(
            message="Explain",
            code="",
            context_mode="FILE",
            workspace_files=["src/main.py"],
        )

def test_debug_request_rejects_combined_primary_and_project_context_over_12_kb():
    with pytest.raises(ValidationError, match="Combined code context"):
        DebugAnalyzeRequest(
            message="Explain this",
            code="x" * (8 * 1024),
            project_files=[
                {
                    "relative_path": "src/helper.py",
                    "content": "y" * (8 * 1024),
                }
            ],
        )


def test_cancel_debug_orchestration_cancels_the_active_task(monkeypatch):
    async def verify_cancellation():
        request_id = "11111111-1111-4111-8111-111111111111"
        task = asyncio.create_task(asyncio.Event().wait())
        orchestrator._active_orchestrations[request_id] = task

        cancelled = await orchestrator.cancel_debug_orchestration(request_id)

        assert cancelled is True
        with pytest.raises(asyncio.CancelledError):
            await task
        orchestrator._active_orchestrations.pop(request_id, None)

    monkeypatch.setattr(orchestrator.settings, "mock_ai_mode", True)
    asyncio.run(verify_cancellation())


def test_orchestrator_preserves_ai_engine_error_details(monkeypatch):
    class FakeResponse:
        status_code = 502

        @staticmethod
        def json():
            return {
                "detail": {
                    "code": "LLM_OUTPUT_REJECTED",
                    "message": "Generated answer failed output validation.",
                }
            }

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json):
            return FakeResponse()

    monkeypatch.setattr(orchestrator.settings, "mock_ai_mode", False)
    monkeypatch.setattr(orchestrator.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(orchestrator.db, "get_recent_messages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(orchestrator.db, "log_audit", lambda *_args, **_kwargs: None)

    with pytest.raises(AppException, match="LLM_OUTPUT_REJECTED"):
        asyncio.run(
            orchestrator.run_debug_orchestration(
                DebugAnalyzeRequest(
                    message="Explain this error",
                    code="print(1)",
                ),
                request_id="request-ai-engine-error",
                user_id="student-1",
            )
        )


def test_orchestrator_forwards_selected_project_files(monkeypatch):
    sent_payload = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {
                "answer": "The helper returns the unexpected value.",
                "suggested_code": "def helper():\n    return 17",
                "target_range": {
                    "relative_path": "src/helper.py",
                    "start_line": 1,
                    "end_line": 2,
                },
                "confidence": 0.83,
                "analysis_limitations": [
                    "Chưa chạy chương trình với các dữ liệu kiểm thử."
                ],
                "validation": {"status": "passed", "retries": 1},
                "findings": [
                    {
                        "category": "RUNTIME",
                        "error_type": "IndexError",
                        "error_location": {
                            "relative_path": "src/main.py",
                            "line": 4,
                        },
                        "root_cause": "Traceback confirms an out-of-range access.",
                        "finding_status": "CONFIRMED",
                        "confidence": 0.96,
                        "evidence": ["IndexError: list index out of range"],
                        "sources": ["terminal_traceback"],
                    }
                ],
            }

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json):
            sent_payload.update(json)
            return FakeResponse()

    monkeypatch.setattr(orchestrator.settings, "mock_ai_mode", False)
    monkeypatch.setattr(orchestrator.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(orchestrator.db, "get_recent_messages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(orchestrator.db, "save_debug_turn", lambda **_kwargs: None)
    monkeypatch.setattr(orchestrator.db, "log_audit", lambda *_args, **_kwargs: None)

    request = DebugAnalyzeRequest(
        message="Why is this result wrong?",
        code="print(helper())",
        selected_level="SOLUTION",
        project_files=[
            {
                "relative_path": "src/helper.py",
                "content": "def helper():\n    return 42",
            }
        ],
        context_mode="PROJECT",
        workspace_files=["src/main.py", "src/helper.py"],
    )

    result = asyncio.run(
        orchestrator.run_debug_orchestration(
            request,
            request_id="request-1",
            user_id="student-1",
        )
    )

    assert sent_payload["project_files"][0]["relative_path"] == "src/helper.py"
    assert "return 42" in sent_payload["project_files"][0]["content"]
    assert sent_payload["context_mode"] == "PROJECT"
    assert sent_payload["workspace_files"] == ["src/main.py", "src/helper.py"]
    assert result.findings[0].category == "RUNTIME"
    assert result.findings[0].error_location.line == 4
    assert result.target_range.relative_path == "src/helper.py"
    assert result.target_range.start_line == 1
    assert result.target_range.end_line == 2
    assert result.confidence == 0.83
    assert result.analysis_limitations == [
        "Chưa chạy chương trình với các dữ liệu kiểm thử."
    ]
    assert result.validation.status == "passed"
    assert result.validation.retries == 1


def test_orchestrator_rejects_invalid_target_and_suppresses_missing_target(
    monkeypatch,
):
    response_payload = {
        "answer": "Sửa hàm trong file khác.",
        "suggested_code": "print('fixed')",
        "target_range": {
            "relative_path": "src/not-in-context.py",
            "start_line": 1,
            "end_line": 1,
        },
    }

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return response_payload

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json):
            return FakeResponse()

    monkeypatch.setattr(orchestrator.settings, "mock_ai_mode", False)
    monkeypatch.setattr(orchestrator.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(orchestrator.db, "get_recent_messages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(orchestrator.db, "log_audit", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(orchestrator.db, "save_debug_turn", lambda **_kwargs: None)

    with pytest.raises(AppException, match="file hoặc dòng đích"):
        asyncio.run(
            orchestrator.run_debug_orchestration(
                DebugAnalyzeRequest(
                    message="Sửa lỗi",
                    code="print(1)",
                    selected_level="SOLUTION",
                    file_context={
                        "relative_path": "src/main.py",
                        "scope_mode": "ACTIVE_FILE",
                        "start_line": 1,
                        "end_line": 1,
                    },
                    project_files=[
                        {
                            "relative_path": "src/helper.py",
                            "content": "def helper():\n    return 1",
                        }
                    ],
                    workspace_files=["src/main.py", "src/not-in-context.py"],
                    context_mode="PROJECT",
                ),
                request_id="request-invalid-target",
                user_id="student-1",
            )
        )

    response_payload.pop("target_range")
    result = asyncio.run(
        orchestrator.run_debug_orchestration(
            DebugAnalyzeRequest(
                message="Sửa lỗi",
                code="print(1)",
                selected_level="SOLUTION",
                file_context={
                    "relative_path": "src/main.py",
                    "scope_mode": "ACTIVE_FILE",
                    "start_line": 1,
                    "end_line": 1,
                },
                project_files=[
                    {
                        "relative_path": "src/helper.py",
                        "content": "def helper():\n    return 1",
                    }
                ],
                workspace_files=["src/main.py", "src/helper.py"],
                context_mode="PROJECT",
            ),
            request_id="request-missing-target",
            user_id="student-1",
        )
    )
    assert result.status == "success"
    assert result.suggested_code is None
    assert result.target_range is None
    assert "không thể hiển thị code preview an toàn" in result.answer.casefold()


def test_orchestrator_returns_context_request_only_for_paths_in_workspace_map(
    monkeypatch,
):
    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {
                "status": "need_more_context",
                "answer": "Cần xem cách helper được gọi.",
                "required_context": ["src/helper.py"],
                "suggested_code": "print('not-ready')",
            }

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json):
            return FakeResponse()

    saved_turns = []
    monkeypatch.setattr(orchestrator.settings, "mock_ai_mode", False)
    monkeypatch.setattr(orchestrator.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(orchestrator.db, "get_recent_messages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        orchestrator.db,
        "save_debug_turn",
        lambda **kwargs: saved_turns.append(kwargs),
    )
    monkeypatch.setattr(orchestrator.db, "log_audit", lambda *_args, **_kwargs: None)

    result = asyncio.run(
        orchestrator.run_debug_orchestration(
            DebugAnalyzeRequest(
                message="Why is this result wrong?",
                code="print(helper())",
                selected_level="SOLUTION",
                project_files=[
                    {
                        "relative_path": "src/main.py",
                        "content": "print(helper())",
                    }
                ],
                context_mode="PROJECT",
                workspace_files=["src/main.py", "src/helper.py"],
            ),
            request_id="request-context",
            user_id="student-1",
        )
    )

    assert result.status == "need_more_context"
    assert result.required_context == ["src/helper.py"]
    assert result.suggested_code is None
    assert saved_turns == []


def test_orchestrator_rejects_context_request_outside_workspace_map(
    monkeypatch,
):
    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {
                "status": "need_more_context",
                "answer": "Need another file.",
                "required_context": ["../../outside.py"],
            }

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json):
            return FakeResponse()

    monkeypatch.setattr(orchestrator.settings, "mock_ai_mode", False)
    monkeypatch.setattr(orchestrator.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(orchestrator.db, "get_recent_messages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(orchestrator.db, "log_audit", lambda *_args, **_kwargs: None)

    with pytest.raises(AppException, match="đã yêu cầu file không có"):
        asyncio.run(
            orchestrator.run_debug_orchestration(
                DebugAnalyzeRequest(
                    message="Why is this result wrong?",
                    code="print(helper())",
                    context_mode="PROJECT",
                    workspace_files=["src/main.py"],
                ),
                request_id="request-invalid-context",
                user_id="student-1",
            )
        )
