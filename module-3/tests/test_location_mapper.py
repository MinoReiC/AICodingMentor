
from ai_engine.services.analysis.analyzers.location_mapper import (
    LocationMapper,
)


def test_ascii_column_mapping():
    mapper = LocationMapper(
        source=b"hello world",
    )

    position = mapper.to_source_position(
        row=0,
        byte_column=6,
    )

    assert position.row == 0
    assert position.column == 6


def test_unicode_column_mapping():
    # "xin chào" contains Vietnamese UTF-8 characters.
    source = "xin chào".encode("utf-8")

    mapper = LocationMapper(source=source)

    # UTF-8 byte position after "xin "
    byte_column = len("xin ".encode("utf-8"))

    position = mapper.to_source_position(
        row=0,
        byte_column=byte_column,
    )

    assert position.column == 4


def test_line_offset_mapping():
    mapper = LocationMapper(
        source=b"line one\nline two",
        line_offset=10,
    )

    position = mapper.to_source_position(
        row=1,
        byte_column=5,
    )

    assert position.row == 10
    assert position.column == 5


def test_byte_column_is_clamped_to_line_length():
    mapper = LocationMapper(
        source=b"hello",
    )

    position = mapper.to_source_position(
        row=0,
        byte_column=100,
    )

    assert position.column == 5


def test_invalid_line_offset():
    try:
        LocationMapper(
            source=b"hello",
            line_offset=0,
        )
        assert False, "Expected ValueError"
    except ValueError:
        pass
