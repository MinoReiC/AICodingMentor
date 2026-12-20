import pytest

from ai_engine.services.rag.chunker import DocumentChunk
from ai_engine.services.rag.retriever import ChromaRetriever
import sqlite3


def add(retriever, session_id, document_id, text):
    retriever.add_chunks(
        session_id=session_id,
        document_id=document_id,
        source_name=f"{document_id}.md",
        chunks=[DocumentChunk(content=text, chunk_index=0)],
        embeddings=[[1.0, 0.0]],  # vector giả, không cần Ollama
    )


@pytest.fixture
def retriever(tmp_path):
    result = ChromaRetriever(tmp_path)
    add(result, "session-A", "doc-1", "tài liệu của A")
    add(result, "session-B", "doc-2", "tài liệu của B")
    return result


def test_search_only_sees_its_own_session(retriever):
    found = retriever.search("session-A", [1.0, 0.0])

    assert [item["content"] for item in found] == ["tài liệu của A"]


def test_delete_session_keeps_other_sessions(retriever):
    assert retriever.delete_session("session-A") == 1
    assert retriever.search("session-A", [1.0, 0.0]) == []
    assert retriever.count("session-B") == 1


def test_delete_document_needs_matching_session(retriever):
    assert retriever.delete_document("session-B", "doc-1") == 0
    assert retriever.delete_document("session-A", "doc-1") == 1


def test_empty_session_id_is_rejected(retriever):
    with pytest.raises(ValueError):
        retriever.search("", [1.0, 0.0])

def test_staged_version_is_not_searchable_until_activated(retriever):
    retriever.stage_chunks(
        session_id="session-A",
        document_id="doc-1",
        version_id="v2",
        source_name="doc-1.md",
        chunks=[DocumentChunk(content="version 2", chunk_index=0)],
        embeddings=[[0.0, 1.0]],
    )

    # v1 vẫn là phiên bản active.
    found = retriever.search("session-A", [0.0, 1.0])

    assert [item["content"] for item in found] == [
        "tài liệu của A"
    ]

    retriever.activate_version("session-A", "doc-1", "v2")

    found = retriever.search("session-A", [0.0, 1.0])

    assert [item["content"] for item in found] == ["version 2"]


def test_activate_nonexistent_version_is_rejected(retriever):
    with pytest.raises(ValueError):
        retriever.activate_version(
            "session-A",
            "doc-1",
            "version-does-not-exist",
        )


def test_delete_active_version_does_not_activate_staged_version(retriever):
    retriever.stage_chunks(
        session_id="session-A",
        document_id="doc-1",
        version_id="v2",
        source_name="doc-1.md",
        chunks=[DocumentChunk(content="version 2", chunk_index=0)],
        embeddings=[[0.0, 1.0]],
    )

    assert retriever.delete_version(
        "session-A",
        "doc-1",
        "legacy",
    ) == 1

    assert retriever.get_active_version(
        "session-A",
        "doc-1",
    ) is None

    assert retriever.search("session-A", [1.0, 0.0]) == []

def test_staged_chunks_never_hide_active_chunks(tmp_path):
    retriever = ChromaRetriever(tmp_path)

    # Bản active: xa vector truy vấn.
    retriever.stage_chunks(
        session_id="s",
        document_id="doc",
        version_id="v1",
        source_name="doc.md",
        chunks=[DocumentChunk(content=f"active-{i}", chunk_index=i) for i in range(3)],
        embeddings=[[0.0, 1.0]] * 3,
    )
    retriever.activate_version("s", "doc", "v1")

    # Bản staging: 20 chunk sát vector truy vấn nhưng chưa activate.
    retriever.stage_chunks(
        session_id="s",
        document_id="doc",
        version_id="v2",
        source_name="doc.md",
        chunks=[DocumentChunk(content=f"staged-{i}", chunk_index=i) for i in range(20)],
        embeddings=[[1.0, 0.0]] * 20,
    )

    found = retriever.search("s", [1.0, 0.0], top_k=3)

    assert sorted(item["content"] for item in found) == [
        "active-0",
        "active-1",
        "active-2",
    ]


def test_count_only_counts_active_chunks(tmp_path):
    retriever = ChromaRetriever(tmp_path)

    add(retriever, "s", "doc-1", "active")

    retriever.stage_chunks(
        session_id="s",
        document_id="doc-1",
        version_id="v2",
        source_name="doc-1.md",
        chunks=[DocumentChunk(content="staged", chunk_index=0)],
        embeddings=[[0.0, 1.0]],
    )

    assert retriever.count("s") == 1
    assert retriever.count("session-khong-ton-tai") == 0

def test_delete_document_by_id_clears_registry(retriever):
    assert retriever.get_active_version("session-A", "doc-1") == "legacy"

    assert retriever.delete_document_by_id("doc-1") == 1

    # Không còn dòng registry mồ côi trỏ tới tài liệu đã xóa.
    assert retriever.get_active_version("session-A", "doc-1") is None
    assert retriever._active_pairs("session-A") == []
    assert retriever.count("session-A") == 0

    # Tài liệu của session khác không bị ảnh hưởng.
    assert retriever.get_active_version("session-B", "doc-2") == "legacy"
    assert retriever.count("session-B") == 1


def test_delete_document_by_id_clears_registry_in_every_session(retriever):
    # Cùng document_id nhưng nằm ở 2 session khác nhau.
    add(retriever, "session-B", "doc-1", "bản của B")

    assert retriever.delete_document_by_id("doc-1") == 2

    assert retriever._active_pairs("session-A") == []
    assert retriever._active_pairs("session-B") == [("doc-2", "legacy")]

def test_registry_connection_is_closed_after_use(retriever):
    with retriever._connect_registry() as connection:
        connection.execute("SELECT 1")

    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_registry_rolls_back_when_an_error_happens(retriever):
    with pytest.raises(RuntimeError):
        with retriever._connect_registry() as connection:
            connection.execute(
                "INSERT INTO active_versions VALUES ('session-A', 'ghost', 'v9')"
            )
            raise RuntimeError("boom")

    assert ("ghost", "v9") not in retriever._active_pairs("session-A")


def test_documents_in_session_uses_one_registry_connection(
    tmp_path, monkeypatch
):
    retriever = ChromaRetriever(tmp_path)

    for number in range(5):
        for version, text in (("v1", "active"), ("v2", "staged")):
            retriever.stage_chunks(
                session_id="s",
                document_id=f"doc-{number}",
                version_id=version,
                source_name=f"doc-{number}.md",
                chunks=[
                    DocumentChunk(content=f"{text}-{number}-1", chunk_index=1),
                    DocumentChunk(content=f"{text}-{number}-0", chunk_index=0),
                ],
                embeddings=[[1.0, 0.0], [0.0, 1.0]],
            )

        retriever.activate_version("s", f"doc-{number}", "v1")

    opened = {"count": 0}
    original = retriever._connect_registry

    def counting_connect():
        opened["count"] += 1
        return original()

    monkeypatch.setattr(retriever, "_connect_registry", counting_connect)

    documents = retriever.documents_in_session("s")

    # 5 tài liệu nhưng chỉ mở registry đúng 1 lần.
    assert opened["count"] == 1

    # Chỉ có chunk active, đúng thứ tự chunk_index.
    assert documents == {
        f"doc-{number}": [f"active-{number}-0", f"active-{number}-1"]
        for number in range(5)
    }


def test_documents_in_session_is_empty_without_active_documents(tmp_path):
    retriever = ChromaRetriever(tmp_path)

    retriever.stage_chunks(
        session_id="s",
        document_id="doc",
        version_id="v1",
        source_name="doc.md",
        chunks=[DocumentChunk(content="chua activate", chunk_index=0)],
        embeddings=[[1.0, 0.0]],
    )

    assert retriever.documents_in_session("s") == {}