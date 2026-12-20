from uuid import uuid4

from ai_engine.schemas.analysis_request import AnalysisRequest
from ai_engine.schemas.debug_case import DebugCase
from ai_engine.services.input_processor import InputProcessor


def create_request():
    return AnalysisRequest(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="client-1",
        hint_level="Level 1",
        language="python",
        message="Why does this code fail?",
        code_snippet="def hello():\n    print('Hello')\n",
        relative_path="src/main.py",
        line_offset=10,
        parsed_error={
            "error_type": "SyntaxError",
            "error_message": "Invalid syntax",
            "error_line": 11,
        },
    )


def test_process_returns_debug_case():
    result = InputProcessor.process(create_request())

    assert isinstance(result, DebugCase)


def test_process_preserves_request_data():
    request = create_request()

    result = InputProcessor.process(request)

    assert result.request_id == request.request_id
    assert result.session_id == request.session_id
    assert result.user_id == request.user_id
    assert result.language == request.language
    assert result.hint_level == request.hint_level
    assert result.user_message == request.message


def test_process_builds_code_context():
    request = create_request()

    context = InputProcessor.process(request).code_context

    assert context.content == request.code_snippet
    assert context.relative_path == "src/main.py"
    assert (context.start_line, context.end_line) == (10, 11)


def test_process_preserves_parsed_error():
    request = create_request()

    result = InputProcessor.process(request)

    assert result.parsed_error == request.parsed_error