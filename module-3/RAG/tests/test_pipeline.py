import re
from io import BytesIO
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from docx import Document

from knowledge_rag.chunk import split_text
from knowledge_rag.embedding import DIMENSION
from knowledge_rag.extract import extract
from knowledge_rag.seed import seed_document, source_files
from knowledge_rag.store import GLOBAL_FILTER, open_collection


class WordEmbedder:
    max_tokens = 512

    def __init__(self):
        self.calls = 0

    def tokenizer(self, text, **kwargs):
        return {"offset_mapping": [word.span() for word in re.finditer(r"\S+", text)]}

    def passage_length(self, text):
        return len(text.split()) + 3

    def passages(self, documents, batch_size):
        self.calls += 1
        embeddings = np.zeros((len(documents), DIMENSION), dtype=np.float32)
        embeddings[:, 0] = 1
        return embeddings


def test_pdf_keeps_page_numbers_and_reports_empty_pages():
    with pymupdf.open() as pdf:
        pdf.set_metadata({"title": "Python guide"})
        pdf.new_page().insert_text((72, 72), "Python lists and dictionaries")
        pdf.new_page()
        pdf.new_page().insert_text((72, 72), "Exception handling")
        result = extract(Path("guide.pdf"), pdf.tobytes())
    assert result.title == "Python guide"
    assert [section.page for section in result.sections] == [1, 3]
    assert result.empty_pages == (2,)


def test_pdf_without_text_requires_ocr():
    with pymupdf.open() as pdf:
        pdf.new_page()
        with pytest.raises(ValueError, match="OCR"):
            extract(Path("scan.pdf"), pdf.tobytes())


def test_docx_preserves_heading_table_and_code_order():
    document = Document()
    document.add_heading("Danh sách Python", level=1)
    document.add_paragraph("Trước bảng")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Kiểu"
    table.cell(0, 1).text = "list"
    document.add_paragraph("    print(items[0])")
    document.add_heading("Ngoại lệ", level=2)
    document.add_paragraph("IndexError")
    buffer = BytesIO()
    document.save(buffer)

    result = extract(Path("guide.docx"), buffer.getvalue())
    assert [section.heading for section in result.sections] == ["Danh sách Python", "Ngoại lệ"]
    assert "Trước bảng\n\nKiểu | list\n\n    print" in result.sections[0].text
    assert result.sections[1].page is None


def test_markdown_source_and_accents():
    result = extract(Path("guide.md"), (
        "\ufeff# Danh sa\u0301ch\r\n\r\n    print(items[0])\r\n"
        "[source]: https://docs.python.org/3/library/stdtypes.html"
    ).encode("utf-8"))
    assert result.title == "Danh sách"
    assert result.source_url.endswith("stdtypes.html")
    assert result.sections[0].text.endswith("    print(items[0])")


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [("bad.html", b"x", "Unsupported"), ("empty.txt", b"\n   ", "no extractable text")],
)
def test_rejects_invalid_inputs(name, data, message):
    with pytest.raises(ValueError, match=message):
        extract(Path(name), data)


def test_chunk_budget_overlap_and_indentation():
    embedder = WordEmbedder()
    text = "\n".join(f"    word{i} arg{i}" for i in range(10))
    chunks = list(split_text(text, embedder, size=11, overlap=2))
    assert len(chunks) > 1
    assert all(chunk.startswith("    ") for chunk in chunks)
    assert all(embedder.passage_length(chunk) <= 11 for chunk in chunks)
    assert all(a.split()[-2:] == b.split()[:2] for a, b in zip(chunks, chunks[1:]))
    assert {word for chunk in chunks for word in chunk.split()} == set(text.split())


def test_discovers_supported_sources(tmp_path):
    for name in ("guide.PDF", "notes.txt", "~$draft.docx", "ignore.csv", ".hidden.md"):
        (tmp_path / name).touch()
    assert [path.name for path in source_files(tmp_path)] == ["guide.PDF", "notes.txt"]


def test_seed_recovers_partial_write_and_skips_unchanged_document(tmp_path, monkeypatch):
    collection, _ = open_collection(tmp_path / "db", create=True)
    embedder = WordEmbedder()
    source = tmp_path / "guide.md"

    def run():
        return seed_document(
            collection, embedder, source, Path(source.name), size=12, overlap=2,
            batch_size=2, write_limit=1, language="python",
        )

    source.write_text("# Python\n\nOld version.", encoding="utf-8")
    assert run() == (1, True)
    original_ids = collection.get(include=[])["ids"]
    assert run() == (1, False)
    assert embedder.calls == 1

    source.write_text("# Python\n\n" + " ".join(f"word{i}" for i in range(20)), encoding="utf-8")
    original_upsert = type(collection).upsert
    calls = 0

    def fail_second_write(self, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("interrupted")
        return original_upsert(self, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(type(collection), "upsert", fail_second_write)
        with pytest.raises(RuntimeError, match="interrupted"):
            run()
    assert set(original_ids) <= set(collection.get(include=[])["ids"])
    count, updated = run()
    assert updated and count > 1
    result = collection.get(where=GLOBAL_FILTER, include=["metadatas"])
    assert len(result["ids"]) == count
    assert not set(original_ids) & set(result["ids"])
    assert {metadata["chunk_index"] for metadata in result["metadatas"]} == set(range(count))
    assert run() == (count, False)

    source.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        run()
    assert collection.count() == count
