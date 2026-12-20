import asyncio

import pytest

from ai_engine.services.rag.pipeline import RAGPipelineError
from ai_engine.services.rag.retriever import RetrieverError


def ingest_text(pipeline, tmp_path, session_id, text="IndexError rule"):
    file_path = tmp_path / "doc.md"
    file_path.write_text(text, encoding="utf-8")

    asyncio.run(
        pipeline.ingest_document(
            session_id=session_id,
            file_path=file_path,
            document_id="doc-1",
        )
    )


def retrieve(pipeline, session_id="s1", query="IndexError"):
    return asyncio.run(pipeline.retrieve_context(session_id, query))


def test_session_without_documents_returns_empty_without_embedding(pipeline):
    calls = {"count": 0}

    async def counting_embed(text):
        calls["count"] += 1
        return [1.0, 0.0]

    pipeline.embedding.embed = counting_embed

    assert retrieve(pipeline) == []
    assert calls["count"] == 0  # không tốn một lượt gọi Ollama


def test_chromadb_failure_while_counting_becomes_pipeline_error(
    pipeline, monkeypatch
):
    def chroma_down(session_id=None):
        raise RetrieverError("ChromaDB is down")

    monkeypatch.setattr(pipeline.retriever, "count", chroma_down)

    with pytest.raises(RAGPipelineError):
        retrieve(pipeline)


def test_chromadb_failure_while_searching_becomes_pipeline_error(
    pipeline, tmp_path, monkeypatch
):
    ingest_text(pipeline, tmp_path, "s1")

    def chroma_down(*args, **kwargs):
        raise RetrieverError("ChromaDB is down")

    monkeypatch.setattr(pipeline.retriever, "search", chroma_down)

    with pytest.raises(RAGPipelineError):
        retrieve(pipeline)


def test_embedding_failure_becomes_pipeline_error(
    pipeline, tmp_path, monkeypatch
):
    ingest_text(pipeline, tmp_path, "s1")

    async def ollama_down(text):
        raise RuntimeError("Ollama is down")

    monkeypatch.setattr(pipeline.embedding, "embed", ollama_down)

    with pytest.raises(RAGPipelineError):
        retrieve(pipeline)


def test_invalid_query_embedding_becomes_pipeline_error(
    pipeline, tmp_path, monkeypatch
):
    ingest_text(pipeline, tmp_path, "s1")

    async def empty_vector(text):
        return []

    monkeypatch.setattr(pipeline.embedding, "embed", empty_vector)

    with pytest.raises(RAGPipelineError):
        retrieve(pipeline)


def test_caller_mistakes_are_still_value_errors(pipeline):
    with pytest.raises(ValueError):
        retrieve(pipeline, session_id=" ")

    with pytest.raises(ValueError):
        retrieve(pipeline, query=" ")

    with pytest.raises(ValueError):
        asyncio.run(pipeline.retrieve_context("s1", "q", top_k=0))