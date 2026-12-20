import asyncio

import pytest

from ai_engine.services.rag.pipeline import RAGPipelineError


def make_text(prefix, count):
    return "\n".join(f"{prefix} dong {n}" for n in range(1, count + 1))


def ingest(pipeline, tmp_path, session_id, document_id, content):
    file_path = tmp_path / f"{document_id}.md"
    file_path.write_text(content, encoding="utf-8")

    return asyncio.run(
        pipeline.ingest_document(
            session_id=session_id,
            file_path=file_path,
            document_id=document_id,
        )
    )


def test_overlapping_upload_replaces_older_document(pipeline, tmp_path):
    old_text = make_text("A", 10)
    # Giữ nguyên 8/10 dòng đầu, đổi 2 dòng cuối, thêm dòng mới.
    new_text = make_text("A", 8) + "\nA dong sua 9\nA dong sua 10\nA dong them"

    ingest(pipeline, tmp_path, "s1", "old", old_text)
    result = ingest(pipeline, tmp_path, "s1", "new", new_text)
    print(result, list(pipeline.retriever.documents_in_session("s1")))

    assert result["status"] == "success"
    assert result["replaced_documents"] == ["old"]

    documents = pipeline.retriever.documents_in_session("s1")

    assert list(documents) == ["new"]
    assert pipeline.retriever.get_active_version("s1", "old") is None


def test_small_overlap_keeps_both_documents(pipeline, tmp_path):
    old_text = make_text("A", 10)
    # Chỉ trùng 1/10 chunk của tài liệu cũ -> chưa đủ để coi là bản mới.
    new_text = "A dong 1\n" + make_text("B", 9)

    ingest(pipeline, tmp_path, "s1", "old", old_text)
    result = ingest(pipeline, tmp_path, "s1", "new", new_text)

    assert result["replaced_documents"] == []
    assert set(pipeline.retriever.documents_in_session("s1")) == {"old", "new"}


def test_no_overlap_keeps_both_documents(pipeline, tmp_path):
    ingest(pipeline, tmp_path, "s1", "old", make_text("A", 5))
    result = ingest(pipeline, tmp_path, "s1", "new", make_text("B", 5))

    assert result["replaced_documents"] == []
    assert set(pipeline.retriever.documents_in_session("s1")) == {"old", "new"}


def test_overlap_in_another_session_is_ignored(pipeline, tmp_path):
    ingest(pipeline, tmp_path, "s1", "old", make_text("A", 10))
    result = ingest(pipeline, tmp_path, "s2", "new", make_text("A", 8))

    assert result["replaced_documents"] == []
    assert list(pipeline.retriever.documents_in_session("s1")) == ["old"]


def test_failed_ingest_does_not_delete_older_document(
    pipeline, tmp_path, monkeypatch
):
    ingest(pipeline, tmp_path, "s1", "old", make_text("A", 10))

    async def failing_embed_many(texts):
        raise RuntimeError("Simulated embedding failure")

    monkeypatch.setattr(pipeline.embedding, "embed_many", failing_embed_many)

    with pytest.raises(RAGPipelineError):
        ingest(pipeline, tmp_path, "s1", "new", make_text("A", 8) + "\nmoi")

    assert list(pipeline.retriever.documents_in_session("s1")) == ["old"]

def test_identical_content_under_new_id_keeps_new_document_id(
    pipeline, tmp_path
):
    text = make_text("A", 6)

    ingest(pipeline, tmp_path, "s1", "old", text)
    result = ingest(pipeline, tmp_path, "s1", "new", text)

    # Không được làm mất document_id mà Module 2 vừa gửi lên.
    assert result["document_id"] == "new"
    assert result["status"] == "success"
    assert result["replaced_documents"] == ["old"]
    assert list(pipeline.retriever.documents_in_session("s1")) == ["new"]


def test_new_id_after_identical_upload_can_be_deleted(pipeline, tmp_path):
    text = make_text("A", 6)

    ingest(pipeline, tmp_path, "s1", "old", text)
    ingest(pipeline, tmp_path, "s1", "new", text)

    assert pipeline.retriever.delete_document("s1", "new") == 6
    assert pipeline.retriever.count("s1") == 0


def test_same_id_same_content_is_reported_as_duplicate(pipeline, tmp_path):
    text = make_text("A", 6)

    ingest(pipeline, tmp_path, "s1", "doc", text)
    result = ingest(pipeline, tmp_path, "s1", "doc", text)

    assert result["status"] == "duplicate"
    assert result["document_id"] == "doc"
    assert list(pipeline.retriever.documents_in_session("s1")) == ["doc"]


def test_identical_content_in_another_session_is_independent(
    pipeline, tmp_path
):
    text = make_text("A", 6)

    ingest(pipeline, tmp_path, "s1", "old", text)
    result = ingest(pipeline, tmp_path, "s2", "new", text)

    assert result["document_id"] == "new"
    assert result["replaced_documents"] == []
    assert list(pipeline.retriever.documents_in_session("s1")) == ["old"]
    assert list(pipeline.retriever.documents_in_session("s2")) == ["new"]