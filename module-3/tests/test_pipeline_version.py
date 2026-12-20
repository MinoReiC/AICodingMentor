import asyncio

import pytest

from ai_engine.services.rag.pipeline import RAGPipelineError


RULES = """Quy tac 1: Kiem tra du lieu dau vao.
Quy tac 2: Xac nhan quyen truy cap.
Quy tac 3: Luu lich su xu ly."""

OTHER = """Quy tac moi 1: Kiem tra du lieu.
Quy tac moi 2: Xac nhan quyen truy cap.
Quy tac moi 3: Cap nhat lich su.
Quy tac moi 4: Bao ve du lieu."""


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


def test_failed_chroma_write_keeps_old_version(
    pipeline, tmp_path, monkeypatch
):
    ingest(pipeline, tmp_path, "s1", "doc1", RULES)

    old_chunks = pipeline.retriever.documents_in_session(
        "s1"
    )["doc1"]

    def failing_upsert(**kwargs):
        raise RuntimeError("Simulated ChromaDB failure")

    monkeypatch.setattr(
        pipeline.retriever.collection,
        "upsert",
        failing_upsert,
    )

    with pytest.raises(RAGPipelineError):
        ingest(pipeline, tmp_path, "s1", "doc1", OTHER)

    current_chunks = pipeline.retriever.documents_in_session(
        "s1"
    )["doc1"]

    assert current_chunks == old_chunks


def test_partial_chroma_write_keeps_old_version(
    pipeline, tmp_path, monkeypatch
):
    ingest(pipeline, tmp_path, "s1", "doc1", RULES)

    old_chunks = pipeline.retriever.documents_in_session(
        "s1"
    )["doc1"]

    original_upsert = pipeline.retriever.collection.upsert

    def partial_failure(**kwargs):
        original_upsert(
            ids=kwargs["ids"][:1],
            documents=kwargs["documents"][:1],
            embeddings=kwargs["embeddings"][:1],
            metadatas=kwargs["metadatas"][:1],
        )

        raise RuntimeError("Simulated partial write failure")

    monkeypatch.setattr(
        pipeline.retriever.collection,
        "upsert",
        partial_failure,
    )

    with pytest.raises(RAGPipelineError):
        ingest(pipeline, tmp_path, "s1", "doc1", OTHER)

    current_chunks = pipeline.retriever.documents_in_session(
        "s1"
    )["doc1"]

    assert current_chunks == old_chunks
