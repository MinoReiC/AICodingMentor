
from ai_engine.schemas.code_analysis import CodeLocation

from ai_engine.services.analysis.semantic.write_event import (
    WriteEvent,
    WriteEventAnalysisResult,
)


def make_location(line: int = 1) -> CodeLocation:
    return CodeLocation(
        start_line=line,
        start_column=0,
        end_line=line,
        end_column=5,
    )


def test_create_declaration_event():
    event = WriteEvent(
        name="price",
        event_type="declaration",
        location=make_location(),
    )

    assert event.name == "price"
    assert event.event_type == "declaration"


def test_create_assignment_event():
    event = WriteEvent(
        name="price",
        event_type="assignment",
        location=make_location(2),
        operator="=",
    )

    assert event.event_type == "assignment"
    assert event.operator == "="


def test_create_update_event():
    event = WriteEvent(
        name="count",
        event_type="update",
        location=make_location(),
        operator="+=",
    )

    assert event.event_type == "update"
    assert event.operator == "+="


def test_write_event_analysis_result_counts():
    events = [
        WriteEvent(
            name="price",
            event_type="declaration",
            location=make_location(1),
        ),
        WriteEvent(
            name="price",
            event_type="assignment",
            location=make_location(2),
            operator="=",
        ),
        WriteEvent(
            name="count",
            event_type="update",
            location=make_location(3),
            operator="++",
        ),
    ]

    result = WriteEventAnalysisResult(events=events)

    assert result.declaration_count == 1
    assert result.assignment_count == 1
    assert result.update_count == 1
    assert result.event_count == 3


def test_empty_write_event_result():
    result = WriteEventAnalysisResult(events=[])

    assert result.declaration_count == 0
    assert result.assignment_count == 0
    assert result.update_count == 0
    assert result.event_count == 0
