
from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.write_event import WriteEvent
from ai_engine.services.analysis.semantic.write_events.write_event_analyzer import (
    WriteEventAnalyzer,
)


def make_location(start, end):
    return CodeLocation(
        relative_path="main.py",
        start_line=start,
        start_column=0,
        end_line=end,
        end_column=0,
    )


def make_event(name, event_type, line):
    return WriteEvent(
        name=name,
        event_type=event_type,
        location=make_location(line, line),
    )


def test_events_are_assigned_to_function_scope():
    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=make_location(1, 10),
        )
    ]

    events = [
        make_event("price", "assignment", 3),
        make_event("price", "assignment", 4),
    ]

    analyzer = WriteEventAnalyzer()

    result = analyzer.analyze(
        events=events,
        language="python",
        symbols=symbols,
    )

    assert all(
        event.scope_id == "calculate"
        for event in result.events
    )

    assert [
        event.event_type for event in result.events
    ] == ["declaration", "assignment"]


def test_different_functions_have_independent_variables():
    symbols = [
        CodeSymbol(
            name="first",
            kind="function",
            qualified_name="first",
            location=make_location(1, 5),
        ),
        CodeSymbol(
            name="second",
            kind="function",
            qualified_name="second",
            location=make_location(10, 15),
        ),
    ]

    events = [
        make_event("price", "assignment", 3),
        make_event("price", "assignment", 12),
    ]

    analyzer = WriteEventAnalyzer()

    result = analyzer.analyze(
        events=events,
        language="python",
        symbols=symbols,
    )

    assert [
        event.scope_id for event in result.events
    ] == ["first", "second"]

    assert [
        event.event_type for event in result.events
    ] == ["declaration", "declaration"]


def test_global_event_stays_in_global_scope():
    symbols = [
        CodeSymbol(
            name="calculate",
            kind="function",
            qualified_name="calculate",
            location=make_location(5, 10),
        )
    ]

    events = [
        make_event("price", "assignment", 2),
    ]

    analyzer = WriteEventAnalyzer()

    result = analyzer.analyze(
        events=events,
        language="python",
        symbols=symbols,
    )

    assert result.events[0].scope_id == "global"
