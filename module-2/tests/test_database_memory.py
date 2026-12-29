from app import database
from app.database import DatabaseManager, MEMORY_SESSION_TTL_SECONDS


def _save_turn(manager: DatabaseManager, session_id: str, request_id: str) -> None:
    manager.save_debug_turn(
        session_id=session_id,
        client_id="client-a",
        title="Test session",
        language="python",
        request_id=request_id,
        user_message=f"Question {request_id}",
        code_snippet="print('test')",
        selected_level="BASIC_HINT",
        diagnostics=[],
        terminal_log=None,
        response_id=f"response-{request_id}",
        answer=f"Answer {request_id}",
        suggested_code=None,
        references=[],
        latency_ms=1,
        user_msg_id=f"user-{request_id}",
        assistant_msg_id=f"assistant-{request_id}",
        hint_level="Level 1",
    )


def test_memory_history_is_scoped_and_limited_to_five_turns(monkeypatch):
    monkeypatch.setattr(database.settings, "enable_history_storage", False)
    manager = DatabaseManager.__new__(DatabaseManager)
    manager._memory_lock = database.RLock()
    manager._memory_sessions = {}

    for index in range(6):
        _save_turn(manager, "session-a", str(index))

    messages = manager.get_recent_messages("session-a", client_id="client-a", limit=5)

    assert len(messages) == 10
    assert messages[0]["content"] == "Question 1"
    assert messages[-1]["content"] == "Answer 5"
    assert manager.get_recent_messages("session-a", client_id="client-b") == []


def test_memory_history_expires_after_inactivity(monkeypatch):
    monkeypatch.setattr(database.settings, "enable_history_storage", False)
    clock = [100.0]
    monkeypatch.setattr(database, "monotonic", lambda: clock[0])
    manager = DatabaseManager.__new__(DatabaseManager)
    manager._memory_lock = database.RLock()
    manager._memory_sessions = {}
    _save_turn(manager, "session-a", "one")

    clock[0] += MEMORY_SESSION_TTL_SECONDS + 1

    assert manager.session_owner("session-a") is None
    assert manager.get_recent_messages("session-a", client_id="client-a") == []


def test_memory_last_request_snippet_is_scoped_by_client_and_ttl(monkeypatch):
    monkeypatch.setattr(database.settings, "enable_history_storage", False)
    clock = [200.0]
    monkeypatch.setattr(database, "monotonic", lambda: clock[0])
    manager = DatabaseManager.__new__(DatabaseManager)
    manager._memory_lock = database.RLock()
    manager._memory_sessions = {}
    _save_turn(manager, "session-a", "one")
    manager._memory_sessions[("client-a", "session-a")]["last_snippet"] = "def append_item(item, bucket=[]):\n    return bucket"

    assert manager.get_last_request_snippet("session-a", client_id="client-a") == "def append_item(item, bucket=[]):\n    return bucket"
    assert manager.get_last_request_snippet("session-a", client_id="client-b") is None

    clock[0] += MEMORY_SESSION_TTL_SECONDS + 1
    assert manager.get_last_request_snippet("session-a", client_id="client-a") is None
