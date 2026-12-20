
import pytest

from ai_engine.services.analysis.semantic.write_events.python_write_event_extractor import (
    PythonWriteEventExtractor,
)


@pytest.fixture
def extractor():
    return PythonWriteEventExtractor()


def test_extract_simple_assignment(extractor):
    events = extractor.extract("price = 100")

    assert len(events) == 1
    assert events[0].name == "price"
    assert events[0].event_type == "assignment"
    assert events[0].operator == "="


def test_extract_augmented_assignment(extractor):
    events = extractor.extract("price += 50")

    assert len(events) == 1
    assert events[0].name == "price"
    assert events[0].event_type == "update"
    assert events[0].operator == "+="


def test_extract_multiple_assignments(extractor):
    source = """\
price = 100
quantity = 5
"""

    events = extractor.extract(source)

    assert [event.name for event in events] == [
        "price",
        "quantity",
    ]

    assert all(
        event.event_type == "assignment"
        for event in events
    )


def test_extract_tuple_assignment(extractor):
    source = "a, b = values"

    events = extractor.extract(source)

    assert {event.name for event in events} == {
        "a",
        "b",
    }


def test_extract_for_loop_target(extractor):
    source = """\
for item in items:
    print(item)
"""

    events = extractor.extract(source)

    assert any(
        event.name == "item"
        and event.operator == "for"
        for event in events
    )


def test_extract_walrus_assignment(extractor):
    source = "(value := 10)"

    events = extractor.extract(source)

    assert any(
        event.name == "value"
        and event.operator == ":="
        for event in events
    )


def test_extract_multiple_update_operators(extractor):
    source = """\
count += 1
count *= 2
count -= 3
"""

    events = extractor.extract(source)

    assert len(events) == 3
    assert all(
        event.event_type == "update"
        for event in events
    )

    assert [event.operator for event in events] == [
        "+=",
        "*=",
        "-=",
    ]


def test_assignment_location(extractor):
    events = extractor.extract(
        "price = 100",
        relative_path="main.py",
        line_offset=5,
    )

    assert events[0].location.relative_path == "main.py"
    assert events[0].location.start_line == 5


def test_attribute_assignment_does_not_create_variable_event(
    extractor,
):
    events = extractor.extract("self.price = 100")

    assert events == []


def test_subscript_assignment_does_not_create_variable_event(
    extractor,
):
    events = extractor.extract("items[index] = 100")

    assert events == []


def test_empty_source(extractor):
    assert extractor.extract("") == []
