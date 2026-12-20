import pytest

from tree_sitter import Node

from ai_engine.services.analysis.semantic.write_event import (
    WriteEvent,
)
from ai_engine.services.analysis.semantic.write_events.base_write_event_extractor import (
    BaseWriteEventExtractor,
)


class FakeWriteEventExtractor(BaseWriteEventExtractor):

    def __init__(self):
        super().__init__("python")

    def _extract_node_events(
        self,
        node: Node,
        source: str,
        relative_path: str | None,
        line_offset: int,
    ) -> list[WriteEvent]:
        if node.type != "identifier":
            return []

        name = self._node_text(node, source)

        if name != "price":
            return []

        return [
            self._create_event(
                name_node=node,
                source=source,
                event_type="declaration",
                relative_path=relative_path,
                line_offset=line_offset,
            )
        ]


@pytest.fixture
def extractor():
    return FakeWriteEventExtractor()


def test_extract_write_event(extractor):
    events = extractor.extract("price = 100")

    assert len(events) == 1
    assert events[0].name == "price"
    assert events[0].event_type == "declaration"


def test_extract_with_relative_path(extractor):
    events = extractor.extract(
        "price = 100",
        relative_path="main.py",
    )

    assert events[0].location.relative_path == "main.py"


def test_extract_with_line_offset(extractor):
    events = extractor.extract(
        "price = 100",
        line_offset=10,
    )

    assert events[0].location.start_line == 10


def test_invalid_line_offset(extractor):
    with pytest.raises(ValueError):
        extractor.extract(
            "price = 100",
            line_offset=0,
        )


def test_empty_source(extractor):
    events = extractor.extract("")

    assert events == []


def test_deduplicate_events(extractor):
    extractor_events = [
        WriteEvent(
            name="price",
            event_type="declaration",
            location=extractor._location(
                extractor.parser.parse(
                    b"price = 100"
                ).root_node.children[0].child_by_field_name(
                    "left"
                ),
                None,
                1,
            ),
        )
    ]

    result = extractor._deduplicate(
        extractor_events + extractor_events
    )

    assert len(result) == 1
