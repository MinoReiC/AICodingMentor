import asyncio
import itertools

import pytest

_counter = itertools.count()


class SlowEmbedding:
    """Giả lập Ollama chậm để các request chồng lên nhau."""

    def __init__(self):
        self.running = 0
        self.max_running = 0

    async def embed_many(self, texts):
        self.running += 1
        self.max_running = max(self.max_running, self.running)

        await asyncio.sleep(0.05)

        self.running -= 1
        return [[1.0, 0.0] for _ in texts]

    async def embed(self, text):
        return [1.0, 0.0]


@pytest.fixture
def slow_pipeline(pipeline):
    pipeline.embedding = SlowEmbedding()
    return pipeline


def make_text(prefix, count):
    return "\n".join(f"{prefix} dong {n}" for n in range(1, count + 1))


async def ingest(pipeline, tmp_path, session_id, document_id, content):
    file_path = tmp_path / f"upload-{next(_counter)}.md"
    file_path.write_text(content, encoding="utf-8")

    return await pipeline.ingest_document(
        session_id=session_id,
        file_path=file_path,
        document_id=document_id,
    )


def stored_chunks(pipeline, session_id):
    """Mọi chunk của session, kể cả bản cũ/staging chưa được dọn."""
    found = pipeline.retriever.collection.get(
        where={"session_id": session_id},
        include=[],
    )
    return len(found["ids"])


def test_concurrent_updates_of_same_document_leave_no_orphans(
    slow_pipeline, tmp_path
):
    async def scenario():
        await ingest(slow_pipeline, tmp_path, "s1", "doc", make_text("V0", 4))

        await asyncio.gather(
            ingest(slow_pipeline, tmp_path, "s1", "doc", make_text("V1", 5)),
            ingest(slow_pipeline, tmp_path, "s1", "doc", make_text("V2", 6)),
        )

    asyncio.run(scenario())

    active = slow_pipeline.retriever.documents_in_session("s1")["doc"]

    # Chỉ còn đúng một phiên bản, không có chunk mồ côi của bản thua.
    assert len(active) in (5, 6)
    assert stored_chunks(slow_pipeline, "s1") == len(active)


def test_concurrent_overlapping_uploads_keep_only_one_document(
    slow_pipeline, tmp_path
):
    async def scenario():
        await asyncio.gather(
            ingest(slow_pipeline, tmp_path, "s1", "a", make_text("A", 10)),
            ingest(slow_pipeline, tmp_path, "s1", "b", make_text("A", 9) + "\nmoi"),
        )

    asyncio.run(scenario())

    # Hai tài liệu trùng nhiều chunk -> chỉ giữ tài liệu đến sau.
    assert len(slow_pipeline.retriever.documents_in_session("s1")) == 1


def test_delete_session_during_upload_leaves_nothing_behind(
    slow_pipeline, tmp_path
):
    async def scenario():
        upload = asyncio.create_task(
            ingest(slow_pipeline, tmp_path, "s1", "doc", make_text("A", 5))
        )
        await asyncio.sleep(0.01)  # để upload chạy tới bước embed

        await slow_pipeline.delete_session("s1")
        await upload

    asyncio.run(scenario())

    assert stored_chunks(slow_pipeline, "s1") == 0
    assert slow_pipeline.retriever.count("s1") == 0


def test_different_sessions_still_run_in_parallel(slow_pipeline, tmp_path):
    async def scenario():
        await asyncio.gather(
            ingest(slow_pipeline, tmp_path, "s1", "a", make_text("A", 3)),
            ingest(slow_pipeline, tmp_path, "s2", "b", make_text("B", 3)),
            ingest(slow_pipeline, tmp_path, "s3", "c", make_text("C", 3)),
        )

    asyncio.run(scenario())

    # Cả 3 session cùng lúc nằm trong bước embed.
    assert slow_pipeline.embedding.max_running == 3


def test_same_session_runs_one_at_a_time(slow_pipeline, tmp_path):
    async def scenario():
        await asyncio.gather(
            ingest(slow_pipeline, tmp_path, "s1", "a", make_text("A", 3)),
            ingest(slow_pipeline, tmp_path, "s1", "b", make_text("B", 3)),
            ingest(slow_pipeline, tmp_path, "s1", "c", make_text("C", 3)),
        )

    asyncio.run(scenario())

    # Cùng session thì xếp hàng: không bao giờ có 2 lượt embed chồng nhau.
    assert slow_pipeline.embedding.max_running == 1