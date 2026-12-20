from uuid import uuid4
import hashlib
import re
from pathlib import Path
from typing import Any
import asyncio
import weakref

from ai_engine.services.rag.chunker import DocumentChunk, DocumentChunker
from ai_engine.services.rag.document_loader import (
    DocumentLoader,
    DocumentLoaderError,
)
from ai_engine.services.rag.embedding import OllamaEmbedding
from ai_engine.services.rag.retriever import ChromaRetriever


class RAGPipelineError(Exception):
    """Raised when RAG pipeline processing fails."""


def _normalize_text(text: str) -> str:
    """Normalize whitespace for exact-content comparison."""
    return re.sub(r"\s+", " ", text).strip()


def _content_fingerprint(chunks: list[str]) -> str:
    """Create a SHA-256 fingerprint from ordered document chunks."""
    normalized = "\n".join(_normalize_text(chunk) for chunk in chunks)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

# Tài liệu cũ được coi là "bản cũ" của tài liệu mới khi ít nhất tỉ lệ này
# số chunk của nó xuất hiện lại (giống hệt) trong tài liệu mới.
MIN_OVERLAP_TO_REPLACE = 0.3


def _chunk_hash(text: str) -> str:
    """SHA-256 of one chunk, ignoring whitespace differences."""
    return hashlib.sha256(
        _normalize_text(text).encode("utf-8")
    ).hexdigest()


def _find_superseded_documents(
    existing_documents: dict[str, list[str]],
    new_contents: list[str],
    document_id: str,
) -> list[str]:
    """Return older documents whose chunks reappear in the new upload."""

    new_hashes = {_chunk_hash(content) for content in new_contents}
    superseded = []

    for existing_id, existing_chunks in existing_documents.items():
        # Cùng document_id đã được thay thế bằng cơ chế version.
        if existing_id == document_id:
            continue

        old_hashes = {_chunk_hash(content) for content in existing_chunks}

        if not old_hashes:
            continue

        shared = len(old_hashes & new_hashes)

        if shared and shared / len(old_hashes) >= MIN_OVERLAP_TO_REPLACE:
            superseded.append(existing_id)

    return superseded


class RAGPipeline:
    """Coordinate document ingestion and retrieval inside a chat session."""

    def __init__(
        self,
        chunker: DocumentChunker | None = None,
        embedding: OllamaEmbedding | None = None,
        retriever: ChromaRetriever | None = None,
    ):
        self.loader = DocumentLoader()
        self.chunker = chunker or DocumentChunker()
        self.embedding = embedding or OllamaEmbedding()
        self.retriever = retriever or ChromaRetriever()
        # Mỗi session có một khóa riêng; khóa tự biến mất khi không ai dùng.
        self._session_locks: weakref.WeakValueDictionary[
            str, asyncio.Lock
        ] = weakref.WeakValueDictionary()

    def _lock_for(self, session_id: str) -> asyncio.Lock:
        lock = self._session_locks.get(session_id)

        if lock is None:
            lock = asyncio.Lock()
            self._session_locks[session_id] = lock

        return lock

    async def ingest_document(
        self,
        session_id: str,
        file_path: str | Path,
        document_id: str,
        source_name: str | None = None,
    ) -> dict[str, Any]:
        """Ingest a document using staged version replacement."""

        if not session_id or not session_id.strip():
            raise ValueError("session_id cannot be empty.")

        async with self._lock_for(session_id):
            return await self._ingest_locked(
                session_id,
                file_path,
                document_id,
                source_name,
            )

    async def delete_session(self, session_id: str) -> int:
        """Delete a session after any upload running in it has finished."""

        if not session_id or not session_id.strip():
            raise ValueError("session_id cannot be empty.")

        async with self._lock_for(session_id):
            return self.retriever.delete_session(session_id)

    async def _ingest_locked(
        self,
        session_id: str,
        file_path: str | Path,
        document_id: str,
        source_name: str | None = None,
    ) -> dict[str, Any]:

        if not document_id or not document_id.strip():
            raise ValueError("document_id cannot be empty.")

        path = Path(file_path)
        source_name = source_name or path.name

        version_id = None
        activated = False

        try:
            # 1. Load and split document.
            loaded_text = self.loader.load(path)
            chunks = self.chunker.split(loaded_text)

            if not chunks:
                raise RAGPipelineError(
                    "Document does not contain valid chunks."
                )

            new_contents = [chunk.content for chunk in chunks]
            new_fingerprint = _content_fingerprint(new_contents)

            # 2. Check existing active documents.
            existing_documents = self.retriever.documents_in_session(
                session_id
            )

            

            old_contents = existing_documents.get(document_id)

            # 3. Same content: no update needed.
            if old_contents is not None:
                if _content_fingerprint(old_contents) == new_fingerprint:
                    return {
                        "document_id": document_id,
                        "source_name": source_name,
                        "status": "duplicate",
                        "chunk_count": len(chunks),
                        "duplicate_of": document_id,
                        "replaced_documents": [],
                    }
            # 3b. Find older documents that this upload supersedes.
            superseded_ids = _find_superseded_documents(
                existing_documents,
                new_contents,
                document_id,
            )

            # 4. Generate embeddings before modifying stored data.
            embeddings = await self.embedding.embed_many(new_contents)

            if len(embeddings) != len(chunks):
                raise RAGPipelineError(
                    "Embedding count does not match chunk count."
                )

            # 5. Get current active version.
            old_version_id = self.retriever.get_active_version(
                session_id,
                document_id,
            )

            # 6. Create a unique staging version.
            version_id = uuid4().hex

            stored = self.retriever.stage_chunks(
                session_id=session_id,
                document_id=document_id,
                version_id=version_id,
                source_name=source_name,
                chunks=chunks,
                embeddings=embeddings,
            )

            if stored != len(chunks):
                raise RAGPipelineError(
                    "Stored chunk count does not match expected count."
                )

            # 7. Verify staged content before activation.
            staged_contents = self.retriever.get_version_chunks(
                session_id,
                document_id,
                version_id,
            )

            if staged_contents != new_contents:
                raise RAGPipelineError(
                    "Staged document verification failed."
                )

            # 8. Atomically switch active version in SQLite.
            self.retriever.activate_version(
                session_id,
                document_id,
                version_id,
            )

            activated = True

            # 9. Remove old version only after activation.
            cleanup_pending = False

            if old_version_id is not None and old_version_id != version_id:
                try:
                    self.retriever.delete_version(
                        session_id,
                        document_id,
                        old_version_id,
                    )
                except Exception:
                    # New version is already active and valid.
                    # Old data can be cleaned up later.
                    cleanup_pending = True
            
            # 10. Remove older documents superseded by this upload.
            replaced_documents = (
                [document_id] if old_contents is not None else []
            )

            for old_document_id in superseded_ids:
                try:
                    self.retriever.delete_document(
                        session_id,
                        old_document_id,
                    )
                    replaced_documents.append(old_document_id)
                except Exception:
                    cleanup_pending = True

            return {
                "document_id": document_id,
                "source_name": source_name,
                "status": "success",
                "chunk_count": stored,
                "duplicate_of": None,
                "replaced_documents": replaced_documents,
                "version_id": version_id,
                "cleanup_pending": cleanup_pending,
            }
        

        except (ValueError, RAGPipelineError, DocumentLoaderError):
            if version_id is not None and not activated:
                try:
                    self.retriever.delete_version(
                        session_id,
                        document_id,
                        version_id,
                    )
                except Exception:
                    pass

            raise

        except Exception as exc:
            if version_id is not None and not activated:
                try:
                    self.retriever.delete_version(
                        session_id,
                        document_id,
                        version_id,
                    )
                except Exception:
                    pass

            raise RAGPipelineError(
                f"Document ingestion failed: {source_name}"
            ) from exc

    async def retrieve_context(
        self,
        session_id: str,
        query: str,
        top_k: int = 4,
    ) -> list[dict[str, Any]]:
        """Retrieve relevant chunks from the documents of one session."""

        if not session_id or not session_id.strip():
            raise ValueError("session_id cannot be empty.")

        if not query or not query.strip():
            raise ValueError("Query cannot be empty.")

        if top_k <= 0:
            raise ValueError("top_k must be positive.")

        # Mọi lỗi hạ tầng (ChromaDB, Ollama, vector sai) đều thành
        # RAGPipelineError để /diagnose chạy tiếp mà không có RAG.
        try:
            if self.retriever.count(session_id) == 0:
                return []

            query_embedding = await self.embedding.embed(query.strip())

            return self.retriever.search(
                session_id=session_id,
                query_embedding=query_embedding,
                top_k=top_k,
            )
        except Exception as exc:
            raise RAGPipelineError("Context retrieval failed.") from exc
