
import pytest

from ai_engine.schemas.code_analysis import CodeLocation
from ai_engine.services.analysis.semantic.write_event import WriteEvent
from ai_engine.services.analysis.semantic.write_events.write_event_analyzer import (
    WriteEventAnalyzer,
)


@pytest.fixture
def analyzer():
    return WriteEventAnalyzer()


def make_event(name, event_type, line, scope_id="global", operator=None):
    return WriteEvent(
        name=name,
        event_type=event_type,
        operator=operator,
        scope_id=scope_id,
        location=CodeLocation(
            start_line=line,
            start_column=0,
            end_line=line,
            end_column=len(name),
        ),
    )


def test_python_first_assignment_becomes_declaration(analyzer):
    events = [
        make_event("price", "assignment", 1),
    ]

    result = analyzer.analyze(events, "python")

    assert result.events[0].event_type == "declaration"
    assert result.declaration_count == 1


def test_python_reassignment_remains_assignment(analyzer):
    events = [
        make_event("price", "assignment", 1),
        make_event("price", "assignment", 2),
    ]

    result = analyzer.analyze(events, "python")

    assert [event.event_type for event in result.events] == [
        "declaration",
        "assignment",
    ]


def test_explicit_declaration_is_preserved(analyzer):
    events = [
        make_event("price", "declaration", 1),
        make_event("price", "assignment", 2),
    ]

    result = analyzer.analyze(events, "javascript")

    assert [event.event_type for event in result.events] == [
        "declaration",
        "assignment",
    ]


def test_update_does_not_become_declaration(analyzer):
    events = [
        make_event("price", "update", 1, operator="++"),
    ]

    result = analyzer.analyze(events, "python")

    assert result.events[0].event_type == "update"


def test_different_scopes_are_independent(analyzer):
    events = [
        make_event("price", "assignment", 1, "function_a"),
        make_event("price", "assignment", 2, "function_b"),
    ]

    result = analyzer.analyze(events, "python")

    assert [event.event_type for event in result.events] == [
        "declaration",
        "declaration",
    ]


def test_non_python_assignment_is_not_reclassified(analyzer):
    events = [
        make_event("price", "assignment", 1),
    ]

    for language in ("java", "cpp", "javascript"):
        result = analyzer.analyze(events, language)

        assert result.events[0].event_type == "assignment"


def test_unsupported_language_raises_error(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze([], "ruby")


def test_empty_events(analyzer):
    result = analyzer.analyze([], "python")

    assert result.events == []
    assert result.event_count == 0
