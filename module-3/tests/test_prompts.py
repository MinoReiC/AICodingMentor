
from uuid import uuid4

import pytest

from ai_engine.schemas.debug_case import DebugCase, CodeContext
from ai_engine.schemas.analysis_request import (
    ConversationMessage,
    ParsedError,
)
from ai_engine.services.llm.prompts import build_debug_messages


@pytest.fixture
def debug_case():
    return DebugCase(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        use_user_docs=False,
        hint_level="Level 1",
        language="python",
        user_message="Explain this error.",
        code_context=CodeContext(
            content="arr = [1]\nprint(arr[1])",
            relative_path="main.py",
            start_line=1,
            end_line=2,
        ),
        parsed_error=ParsedError(
            error_category="RUNTIME",
            error_type="IndexError",
            error_message="list index out of range",
            error_line=2,
        ),
        conversation_history=[
            ConversationMessage(
                role="user",
                content="Why does this happen?",
                hint_level="Level 1",
            )
        ],
    )


def test_build_debug_messages_structure(debug_case):
    messages = build_debug_messages(debug_case)

    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"

    assert messages[0]["content"]
    assert messages[1]["content"]


@pytest.mark.parametrize(
    "hint_level",
    ["Level 1", "Level 2", "Level 3"],
)
def test_prompt_contains_requested_hint_level(
    debug_case,
    hint_level,
):
    debug_case.hint_level = hint_level

    messages = build_debug_messages(debug_case)

    user_prompt = messages[1]["content"]

    assert f"Hint Level:\n{hint_level}" in user_prompt


def test_prompt_contains_all_hint_level_rules(debug_case):
    messages = build_debug_messages(debug_case)

    system_prompt = messages[0]["content"]

    assert "LEVEL 1" in system_prompt
    assert "LEVEL 2" in system_prompt
    assert "LEVEL 3" in system_prompt


def test_prompt_requests_detailed_explanation_and_solution(debug_case):
    debug_case.hint_level = "Level 3"
    system_prompt, _ = [
        message["content"] for message in build_debug_messages(debug_case)
    ]

    assert "Luôn trả lời hoàn toàn bằng" in system_prompt
    assert "giải thích rõ nguyên nhân gốc" in system_prompt
    assert "Vì sao hiệu quả" in system_prompt


def test_explanation_level_requests_traceable_detailed_steps(debug_case):
    debug_case.hint_level = "Level 2"
    system_prompt, user_prompt = [
        message["content"] for message in build_debug_messages(debug_case)
    ]

    assert "lần theo giá trị thực tế qua từng bước" in system_prompt
    assert "Cách tự kiểm tra" in user_prompt
    assert "Level 2" in user_prompt


def test_prompt_contains_source_code(debug_case):
    messages = build_debug_messages(debug_case)

    user_prompt = messages[1]["content"]

    assert "arr = [1]" in user_prompt
    assert "print(arr[1])" in user_prompt


def test_prompt_contains_parsed_error(debug_case):
    messages = build_debug_messages(debug_case)

    user_prompt = messages[1]["content"]

    assert "IndexError" in user_prompt
    assert "list index out of range" in user_prompt
    assert "RUNTIME" in user_prompt


def test_prompt_contains_retrieved_context(debug_case):
    retrieved_context = (
        "Python lists use zero-based indexing."
    )

    messages = build_debug_messages(
        debug_case=debug_case,
        retrieved_context=retrieved_context,
    )

    assert retrieved_context in messages[1]["content"]
    assert "<untrusted_reference_data>" in messages[1]["content"]
    assert "</untrusted_reference_data>" in messages[1]["content"]


def test_prompt_includes_static_pipeline_evidence(debug_case):
    debug_case.analysis_context = [
        "Logic analysis: 2 condition(s), 1 loop(s)."
    ]

    messages = build_debug_messages(debug_case)

    assert "Additional Analyzer Evidence:" in messages[1]["content"]
    assert "Logic analysis: 2 condition(s), 1 loop(s)." in messages[1]["content"]


def test_prompt_without_retrieved_context(debug_case):
    messages = build_debug_messages(
        debug_case=debug_case,
        retrieved_context=None,
    )

    assert (
        "No relevant project documents found."
        in messages[1]["content"]
    )


def test_prompt_contains_conversation_history(debug_case):
    messages = build_debug_messages(debug_case)

    user_prompt = messages[1]["content"]

    assert "Why does this happen?" in user_prompt


def test_prompt_without_parsed_error(debug_case):
    debug_case.parsed_error = None

    messages = build_debug_messages(debug_case)

    assert len(messages) == 2
    assert "Parsed Error:" in messages[1]["content"]
    assert "None" in messages[1]["content"]
