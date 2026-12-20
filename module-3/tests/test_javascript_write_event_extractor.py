
import pytest

from ai_engine.services.analysis.semantic.write_events.javascript_write_event_extractor import (
    JavaScriptWriteEventExtractor,
)


@pytest.fixture
def extractor():
    return JavaScriptWriteEventExtractor()


def test_extract_let_declaration(extractor):
    events = extractor.extract("let price = 100;")

    assert any(
        event.name == "price"
        and event.event_type == "declaration"
        for event in events
    )


def test_extract_const_declaration(extractor):
    events = extractor.extract("const price = 100;")

    assert any(
        event.name == "price"
        and event.event_type == "declaration"
        for event in events
    )


def test_extract_assignment(extractor):
    events = extractor.extract(
        "let price = 100; price = 200;"
    )

    assert any(
        event.name == "price"
        and event.event_type == "assignment"
        for event in events
    )


def test_extract_augmented_assignment(extractor):
    events = extractor.extract(
        "let price = 100; price += 50;"
    )

    assert any(
        event.name == "price"
        and event.event_type == "update"
        for event in events
    )


def test_extract_increment(extractor):
    events = extractor.extract(
        "let count = 0; count++;"
    )

    assert any(
        event.name == "count"
        and event.event_type == "update"
        for event in events
    )


def test_extract_decrement(extractor):
    events = extractor.extract(
        "let count = 10; count--;"
    )

    assert any(
        event.name == "count"
        and event.event_type == "update"
        for event in events
    )


def test_extract_for_of_target(extractor):
    events = extractor.extract(
        "for (const item of items) { console.log(item); }"
    )

    assert any(
        event.name == "item"
        and event.event_type == "declaration"
        for event in events
    )


def test_extract_line_offset(extractor):
    events = extractor.extract(
        "let price = 100;",
        line_offset=5,
    )

    price = next(
        event for event in events
        if event.name == "price"
    )

    assert price.location.start_line == 5
