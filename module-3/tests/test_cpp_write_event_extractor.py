
import pytest

from ai_engine.services.analysis.semantic.write_events.cpp_write_event_extractor import (
    CppWriteEventExtractor,
)


@pytest.fixture
def extractor():
    return CppWriteEventExtractor()


def test_extract_variable_declaration(extractor):
    events = extractor.extract("int price = 100;")

    assert any(
        event.name == "price"
        and event.event_type == "declaration"
        for event in events
    )


def test_extract_assignment(extractor):
    events = extractor.extract("int price = 100; price = 200;")

    assert any(
        event.name == "price"
        and event.event_type == "assignment"
        for event in events
    )


def test_extract_augmented_assignment(extractor):
    events = extractor.extract("int price = 100; price += 50;")

    assert any(
        event.name == "price"
        and event.event_type == "update"
        and event.operator == "+="
        for event in events
    )


def test_extract_increment(extractor):
    events = extractor.extract("int count = 0; count++;")

    assert any(
        event.name == "count"
        and event.event_type == "update"
        for event in events
    )


def test_extract_parameter(extractor):
    events = extractor.extract(
        "void calculate(int quantity) {}"
    )

    assert any(
        event.name == "quantity"
        and event.event_type == "declaration"
        for event in events
    )


def test_extract_line_offset(extractor):
    events = extractor.extract(
        "int price = 100;",
        line_offset=5,
    )

    price = next(
        event for event in events
        if event.name == "price"
    )

    assert price.location.start_line == 5
