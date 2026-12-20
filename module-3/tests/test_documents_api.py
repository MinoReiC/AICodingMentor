from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from ai_engine.api.dependencies import get_pipeline
from ai_engine.main import app
from ai_engine.services.rag.pipeline import RAGPipeline
from ai_engine.services.rag.retriever import ChromaRetriever

RAG = "/internal/v1/rag"
TEXT = "\n".join(
    f"Quy tắc {n}: đơn hàng loại {n} phải được quản lý kho duyệt trước."
    for n in range(1, 6)
)


class FakeEmbedding:
    async def embed_many(self, texts):
        return [[1.0, 0.0] for _ in texts]


@pytest.fixture
def client(tmp_path):
    pipeline = RAGPipeline(
        embedding=FakeEmbedding(),
        retriever=ChromaRetriever(tmp_path),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    yield TestClient(app)
    app.dependency_overrides.clear()


def upload(
    client,
    session_id,
    name="rules.md",
    text=TEXT,
    document_id=None,
):
    document_id = document_id or str(uuid4())

    return client.post(
        f"{RAG}/documents/ingest",
        data={
            "session_id": session_id,
            "document_id": document_id,
        },
        files={"file": (name, text.encode("utf-8"))},
    )


def test_upload_document(client):
    data = upload(client, str(uuid4())).json()

    assert data["status"] == "success"
    assert data["chunk_count"] == 1
    assert data["source_name"] == "rules.md"


def test_upload_new_version_replaces_old(client):
    session_id = str(uuid4())
    document_id = str(uuid4())

    first = upload(
        client,
        session_id,
        document_id=document_id,
    ).json()

    second = upload(
        client,
        session_id,
        text=TEXT + "\nBổ sung ngày 17/12.",
        document_id=document_id,
    ).json()

    assert first["status"] == "success"
    assert second["status"] == "success"
    assert second["document_id"] == document_id
    assert second["replaced_documents"] == [document_id]


def test_delete_document(client):
    document_id = upload(client, str(uuid4())).json()["document_id"]
    url = f"{RAG}/documents/{document_id}"

    assert client.delete(url).json()["deleted"] is True
    assert client.delete(url).json()["deleted"] is False


def test_delete_session(client):
    session_id = str(uuid4())
    upload(client, session_id)
    url = f"{RAG}/sessions/{session_id}"

    assert client.delete(url).json()["deleted_chunks"] == 1
    assert client.delete(url).json()["deleted_chunks"] == 0


def test_unsupported_file_type(client):
    data = upload(client, str(uuid4()), name="virus.exe").json()

    assert data["status"] == "failed"
    assert "Unsupported" in data["error"]


def test_upload_requires_session_id(client):
    response = client.post(
        f"{RAG}/documents/ingest",
        data={"document_id": str(uuid4())},
        files={"file": ("rules.md", b"abc")},
    )

    assert response.status_code == 422