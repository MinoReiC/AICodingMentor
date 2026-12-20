import pytest

from ai_engine.services.rag.chunker import DocumentChunk
from ai_engine.services.rag.pipeline import RAGPipeline
from ai_engine.services.rag.retriever import ChromaRetriever


class FakeEmbedding:
    async def embed_many(self, texts):
        return [[1.0, 0.0] for _ in texts]

    async def embed(self, text):
        return [1.0, 0.0]


class FakeChunker:
    def split(self, text):
        return [
            DocumentChunk(content=line.strip(), chunk_index=index)
            for index, line in enumerate(text.splitlines())
            if line.strip()
        ]


@pytest.fixture
def pipeline(tmp_path):
    retriever = ChromaRetriever(tmp_path)

    return RAGPipeline(
        chunker=FakeChunker(),
        embedding=FakeEmbedding(),
        retriever=retriever,
    )
