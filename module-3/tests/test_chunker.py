import pytest

from ai_engine.services.rag.chunker import DocumentChunker


def test_preserves_python_indentation():
    text = (
        "def calculate():\n"
        "    if True:\n"
        "        print('Hello')\n"
    )

    chunker = DocumentChunker(
        chunk_size=1000,
        chunk_overlap=100,
    )

    chunks = chunker.split(text)

    assert len(chunks) == 1
    assert chunks[0].content == (
        "def calculate():\n"
        "    if True:\n"
        "        print('Hello')"
    )


def test_preserves_blank_lines():
    text = (
        "def first():\n"
        "    pass\n"
        "\n"
        "def second():\n"
        "    pass"
    )

    chunker = DocumentChunker()

    chunks = chunker.split(text)

    assert chunks[0].content == text


def test_splits_document_into_multiple_chunks():
    text = "\n".join(
        f"Line {i}" for i in range(20)
    )

    chunker = DocumentChunker(
        chunk_size=30,
        chunk_overlap=10,
    )

    chunks = chunker.split(text)

    assert len(chunks) > 1

    for index, chunk in enumerate(chunks):
        assert chunk.chunk_index == index
        assert chunk.content.strip()


def test_empty_document_returns_empty_list():
    chunker = DocumentChunker()

    assert chunker.split("") == []
    assert chunker.split("   \n  ") == []


@pytest.mark.parametrize(
    "chunk_size,chunk_overlap",
    [
        (0, 0),
        (-1, 0),
        (100, -1),
        (100, 100),
        (100, 101),
    ],
)
def test_invalid_chunker_configuration(
    chunk_size,
    chunk_overlap,
):
    with pytest.raises(ValueError):
        DocumentChunker(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )


def test_long_line_is_not_broken():
    text = "    print('" + ("A" * 100) + "')"

    chunker = DocumentChunker(
        chunk_size=20,
        chunk_overlap=5,
    )

    chunks = chunker.split(text)

    assert len(chunks) == 1
    assert chunks[0].content == text