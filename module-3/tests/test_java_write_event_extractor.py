
import pytest

from ai_engine.services.analysis.semantic.write_events.java_write_event_extractor import (
    JavaWriteEventExtractor,
)


@pytest.fixture
def extractor():
    return JavaWriteEventExtractor()


def test_extract_variable_declaration(extractor):
    events = extractor.extract("class Main { void run() { int price = 100; } }")

    assert any(
        event.name == "price"
        and event.event_type == "declaration"
        for event in events
    )


def test_extract_assignment(extractor):
    source = "class Main { void run() { int price = 100; price = 200; } }"

    events = extractor.extract(source)

    assert any(
        event.name == "price"
        and event.event_type == "assignment"
        and event.operator == "="
        for event in events
    )


def test_extract_augmented_assignment(extractor):
    source = "class Main { void run() { int price = 100; price += 50; } }"

    events = extractor.extract(source)

    assert any(
        event.name == "price"
        and event.event_type == "update"
        and event.operator == "+="
        for event in events
    )


def test_extract_increment(extractor):
    source = "class Main { void run() { int count = 0; count++; } }"

    events = extractor.extract(source)

    assert any(
        event.name == "count"
        and event.event_type == "update"
        for event in events
    )


def test_extract_decrement(extractor):
    source = "class Main { void run() { int count = 10; count--; } }"

    events = extractor.extract(source)

    assert any(
        event.name == "count"
        and event.event_type == "update"
        for event in events
    )


def test_extract_for_loop_variable(extractor):
    source = """
    class Main {
        void run() {
            for (int i = 0; i < 10; i++) {
                System.out.println(i);
            }
        }
    }
    """

    events = extractor.extract(source)

    assert any(
        event.name == "i"
        and event.event_type == "declaration"
        for event in events
    )

    assert any(
        event.name == "i"
        and event.event_type == "update"
        for event in events
    )


def test_extract_parameter(extractor):
    source = "class Main { void run(int quantity) {} }"

    events = extractor.extract(source)

    assert any(
        event.name == "quantity"
        and event.event_type == "declaration"
        for event in events
    )


def test_extract_line_offset(extractor):
    source = "class Main { void run() { int price = 100; } }"

    events = extractor.extract(source, line_offset=5)

    price_event = next(
        event for event in events
        if event.name == "price"
    )

    assert price_event.location.start_line == 5
