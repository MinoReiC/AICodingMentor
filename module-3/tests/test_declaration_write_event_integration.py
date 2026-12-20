
from ai_engine.schemas.code_analysis import CodeLocation
from ai_engine.services.analysis.semantic.write_event import WriteEvent
from ai_engine.services.analysis.semantic.declaration_analyzer import (
    DeclarationAnalyzer,
)


def make_event(name, event_type, line, operator=None):
    return WriteEvent(
        name=name,
        event_type=event_type,
        operator=operator,
        scope_id="global",
        location=CodeLocation(
            start_line=line,
            start_column=0,
            end_line=line,
            end_column=len(name),
        ),
    )


def test_declaration_analyzer_integrates_write_events():
    analyzer = DeclarationAnalyzer()

    events = [
        make_event("price", "assignment", 1),
        make_event("price", "assignment", 2),
        make_event("price", "update", 3, "+="),
    ]

    result = analyzer.analyze(
        symbols=[],
        write_events=events,
        language="python",
    )

    assert result.write_event_count == 3
    assert result.write_event_analysis is not None

    analyzed_events = result.write_event_analysis.events

    assert [event.event_type for event in analyzed_events] == [
        "declaration",
        "assignment",
        "update",
    ]

    assert result.assignment_count == 1
    assert result.update_count == 1


def test_declaration_analyzer_works_without_write_events():
    analyzer = DeclarationAnalyzer()

    result = analyzer.analyze(symbols=[])

    assert result.declarations == []
    assert result.write_event_analysis is None
    assert result.write_event_count == 0


def test_write_events_require_language():
    analyzer = DeclarationAnalyzer()

    events = [
        make_event("price", "assignment", 1),
    ]

    try:
        analyzer.analyze(
            symbols=[],
            write_events=events,
        )
        assert False, "Expected ValueError"
    except ValueError as error:
        assert "language is required" in str(error)
