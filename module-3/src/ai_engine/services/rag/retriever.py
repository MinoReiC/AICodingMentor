
import math
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import chromadb


class RetrieverError(Exception):
    """Raised when vector storage or retrieval fails."""


class ChromaRetriever:
    """Store and retrieve versioned document chunks by chat session."""

    def __init__(
        self,
        persist_directory: str | Path | None = None,
        collection_name: str = "project_documents",
    ):
        if persist_directory is None:
            persist_directory = os.getenv(
                "RAG_CHROMA_PATH", "./data/chroma"
            )

        self.persist_directory = Path(persist_directory)
        self.persist_directory.mkdir(parents=True, exist_ok=True)

        self.registry_path = (
            self.persist_directory / "version_registry.sqlite3"
        )

        try:
            self.client = chromadb.PersistentClient(
                path=str(self.persist_directory)
            )

            self.collection = self.client.get_or_create_collection(
                name=collection_name,
                metadata={"hnsw:space": "cosine"},
            )

            self._initialize_registry()

        except Exception as exc:
            raise RetrieverError(
                "Cannot initialize ChromaDB or version registry."
            ) from exc

    # ---------------------------------------------------------
    # SQLite version registry
    # ---------------------------------------------------------

    @contextmanager
    def _connect_registry(self):
        """Open the registry, commit on success, always close."""

        connection = sqlite3.connect(
            str(self.registry_path),
            timeout=30,
        )

        try:
            connection.execute("PRAGMA busy_timeout = 30000")

            # "with connection" commits, or rolls back on error.
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize_registry(self) -> None:
        with self._connect_registry() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS active_versions (
                    session_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    version_id TEXT NOT NULL,
                    PRIMARY KEY (session_id, document_id)
                )
                """
            )

    def get_active_version(
        self,
        session_id: str,
        document_id: str,
    ) -> str | None:
        """Return the active version, including legacy documents."""

        self._require(
            session_id=session_id,
            document_id=document_id,
        )

        try:
            with self._connect_registry() as connection:
                row = connection.execute(
                    """
                    SELECT version_id
                    FROM active_versions
                    WHERE session_id = ? AND document_id = ?
                    """,
                    (session_id, document_id),
                ).fetchone()

            if row:
                return row[0]

            # Backward compatibility with documents stored
            # before versioning was introduced.
            found = self.collection.get(
                where={
                    "$and": [
                        {"session_id": session_id},
                        {"document_id": document_id},
                    ]
                },
                include=["metadatas"],
            )

            has_legacy = any(
                metadata.get("version_id", "legacy") == "legacy"
                for metadata in found["metadatas"]
            )

            return "legacy" if has_legacy else None

        except Exception as exc:
            raise RetrieverError(
                "Cannot read active document version."
            ) from exc

    def activate_version(
        self,
        session_id: str,
        document_id: str,
        version_id: str,
    ) -> None:
        """Atomically switch the active document version."""

        self._require(
            session_id=session_id,
            document_id=document_id,
            version_id=version_id,
        )

        try:
            found = self.collection.get(
                where={
                    "$and": [
                        {"session_id": session_id},
                        {"document_id": document_id},
                        {"version_id": version_id},
                    ]
                },
                include=[],
            )

            if not found["ids"]:
                raise ValueError(
                    f"Version '{version_id}' does not exist."
                )

            with self._connect_registry() as connection:
                connection.execute(
                    """
                    INSERT INTO active_versions (
                        session_id,
                        document_id,
                        version_id
                    )
                    VALUES (?, ?, ?)
                    ON CONFLICT(session_id, document_id)
                    DO UPDATE SET version_id = excluded.version_id
                    """,
                    (session_id, document_id, version_id),
                )

        except ValueError:
            raise
        except Exception as exc:
            raise RetrieverError(
                "Cannot activate document version."
            ) from exc

    # ---------------------------------------------------------
    # Validation
    # ---------------------------------------------------------

    @staticmethod
    def _require(**values: str) -> None:
        for name, value in values.items():
            if not value or not value.strip():
                raise ValueError(f"{name} cannot be empty.")

    @staticmethod
    def _validate_embedding(embedding: list[float]) -> None:
        if not embedding:
            raise ValueError("Embedding cannot be empty.")

        if not all(
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            for value in embedding
        ):
            raise ValueError("Embedding contains invalid values.")

    # ---------------------------------------------------------
    # Versioned storage
    # ---------------------------------------------------------

    def stage_chunks(
        self,
        session_id: str,
        document_id: str,
        version_id: str,
        source_name: str,
        chunks: list[Any],
        embeddings: list[list[float]],
    ) -> int:
        """Store a new version without changing the active version."""

        self._require(
            session_id=session_id,
            document_id=document_id,
            version_id=version_id,
            source_name=source_name,
        )

        if len(chunks) != len(embeddings):
            raise ValueError(
                "Chunks and embeddings must have the same length."
            )

        if not chunks:
            return 0

        for embedding in embeddings:
            self._validate_embedding(embedding)

        try:
            self.collection.upsert(
                ids=[
                    (
                        f"{session_id}:{document_id}:"
                        f"{version_id}:{chunk.chunk_index}"
                    )
                    for chunk in chunks
                ],
                documents=[
                    chunk.content for chunk in chunks
                ],
                embeddings=embeddings,
                metadatas=[
                    {
                        "session_id": session_id,
                        "document_id": document_id,
                        "version_id": version_id,
                        "source_name": source_name,
                        "chunk_index": chunk.chunk_index,
                    }
                    for chunk in chunks
                ],
            )

            return len(chunks)

        except Exception as exc:
            raise RetrieverError(
                "Cannot store staged document version."
            ) from exc

    def get_version_chunks(
        self,
        session_id: str,
        document_id: str,
        version_id: str,
    ) -> list[str]:
        """Read chunks belonging to one specific version."""

        self._require(
            session_id=session_id,
            document_id=document_id,
            version_id=version_id,
        )

        try:
            found = self.collection.get(
                where={
                    "$and": [
                        {"session_id": session_id},
                        {"document_id": document_id},
                        {"version_id": version_id},
                    ]
                },
                include=["documents", "metadatas"],
            )

            items = sorted(
                zip(found["documents"], found["metadatas"]),
                key=lambda item: item[1]["chunk_index"],
            )

            return [content for content, _ in items]

        except Exception as exc:
            raise RetrieverError(
                "Cannot read document version chunks."
            ) from exc

    def delete_version(
        self,
        session_id: str,
        document_id: str,
        version_id: str,
    ) -> int:
        """Delete one version and clear its active registry if needed."""

        self._require(
            session_id=session_id,
            document_id=document_id,
            version_id=version_id,
        )

        try:
            found = self.collection.get(
                where={
                    "$and": [
                        {"session_id": session_id},
                        {"document_id": document_id},
                    ]
                },
                include=["metadatas"],
            )

            ids_to_delete = [
                chunk_id
                for chunk_id, metadata in zip(
                    found["ids"],
                    found["metadatas"],
                )
                if metadata.get("version_id", "legacy") == version_id
            ]

            if ids_to_delete:
                self.collection.delete(ids=ids_to_delete)

            with self._connect_registry() as connection:
                connection.execute(
                    """
                    DELETE FROM active_versions
                    WHERE session_id = ?
                      AND document_id = ?
                      AND version_id = ?
                    """,
                    (session_id, document_id, version_id),
                )

            return len(ids_to_delete)

        except Exception as exc:
            raise RetrieverError(
                "Cannot delete document version."
            ) from exc

    # ---------------------------------------------------------
    # Backward-compatible storage API
    # ---------------------------------------------------------

    def add_chunks(
        self,
        session_id: str,
        document_id: str,
        source_name: str,
        chunks: list[Any],
        embeddings: list[list[float]],
    ) -> int:
        """Store and activate a legacy-compatible document version."""

        self.stage_chunks(
            session_id=session_id,
            document_id=document_id,
            version_id="legacy",
            source_name=source_name,
            chunks=chunks,
            embeddings=embeddings,
        )

        self.activate_version(
            session_id,
            document_id,
            "legacy",
        )

        return len(chunks)

    # ---------------------------------------------------------
    # Active-version filter
    # ---------------------------------------------------------

    def _active_pairs(self, session_id: str) -> list[tuple[str, str]]:
        """Return (document_id, version_id) of every active version."""

        with self._connect_registry() as connection:
            rows = connection.execute(
                """
                SELECT document_id, version_id
                FROM active_versions
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchall()

        return [(document_id, version_id) for document_id, version_id in rows]

    @staticmethod
    def _active_where(
        session_id: str,
        pairs: list[tuple[str, str]],
    ) -> dict[str, Any]:
        """Build a Chroma filter that matches active chunks only."""

        per_document = [
            {
                "$and": [
                    {"document_id": document_id},
                    {"version_id": version_id},
                ]
            }
            for document_id, version_id in pairs
        ]

        active = (
            per_document[0]
            if len(per_document) == 1
            else {"$or": per_document}
        )

        return {"$and": [{"session_id": session_id}, active]}

    # ---------------------------------------------------------
    # Active document retrieval
    # ---------------------------------------------------------

    def documents_in_session(
        self,
        session_id: str,
    ) -> dict[str, list[str]]:
        """Return only active document versions in one session."""

        self._require(session_id=session_id)

        try:
            pairs = self._active_pairs(session_id)

            if not pairs:
                return {}

            # Chroma returns active chunks only; no per-document queries.
            found = self.collection.get(
                where=self._active_where(session_id, pairs),
                include=["documents", "metadatas"],
            )

            chunks_by_document: dict[str, list[tuple[int, str]]] = {}

            for content, metadata in zip(
                found["documents"],
                found["metadatas"],
            ):
                chunks_by_document.setdefault(
                    metadata["document_id"], []
                ).append((metadata["chunk_index"], content))

            return {
                document_id: [content for _, content in sorted(items)]
                for document_id, items in chunks_by_document.items()
            }

        except Exception as exc:
            if isinstance(exc, RetrieverError):
                raise

            raise RetrieverError(
                "Cannot read session documents."
            ) from exc

    def search(
        self,
        session_id: str,
        query_embedding: list[float],
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Search only chunks belonging to active versions."""

        self._require(session_id=session_id)
        self._validate_embedding(query_embedding)

        if top_k <= 0:
            raise ValueError("top_k must be positive.")

        try:
            pairs = self._active_pairs(session_id)

            # Không có tài liệu active -> không có gì để tìm.
            if not pairs:
                return []

            # Lọc active NGAY TRONG Chroma: chunk staging/cũ không thể
            # chiếm chỗ trong top_k.
            results = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k,
                where=self._active_where(session_id, pairs),
                include=["documents", "metadatas", "distances"],
            )

            return [
                {
                    "content": content,
                    "document_id": metadata["document_id"],
                    "source_name": metadata["source_name"],
                    "chunk_index": metadata["chunk_index"],
                    "distance": distance,
                }
                for content, metadata, distance in zip(
                    results["documents"][0],
                    results["metadatas"][0],
                    results["distances"][0],
                )
            ]

        except Exception as exc:
            if isinstance(exc, (ValueError, RetrieverError)):
                raise

            raise RetrieverError(
                "Cannot retrieve document chunks."
            ) from exc

    # ---------------------------------------------------------
    # Deletion
    # ---------------------------------------------------------

    def _delete_where(self, where: dict[str, Any]) -> int:
        try:
            ids = self.collection.get(
                where=where,
                include=[],
            )["ids"]

            if ids:
                self.collection.delete(ids=ids)

            return len(ids)

        except Exception as exc:
            raise RetrieverError(
                "Cannot delete document chunks."
            ) from exc

    def delete_document(
        self,
        session_id: str,
        document_id: str,
    ) -> int:
        """Delete all versions of one document in one session."""

        self._require(
            session_id=session_id,
            document_id=document_id,
        )

        deleted = self._delete_where(
            {
                "$and": [
                    {"session_id": session_id},
                    {"document_id": document_id},
                ]
            }
        )

        try:
            with self._connect_registry() as connection:
                connection.execute(
                    """
                    DELETE FROM active_versions
                    WHERE session_id = ? AND document_id = ?
                    """,
                    (session_id, document_id),
                )
        except Exception as exc:
            raise RetrieverError(
                "Cannot remove document version registry."
            ) from exc

        return deleted

    def delete_document_by_id(
        self,
        document_id: str,
    ) -> int:
        """Delete one document (all versions) from every session."""

        self._require(document_id=document_id)

        deleted = self._delete_where(
            {"document_id": document_id}
        )

        try:
            with self._connect_registry() as connection:
                connection.execute(
                    """
                    DELETE FROM active_versions
                    WHERE document_id = ?
                    """,
                    (document_id,),
                )
        except Exception as exc:
            raise RetrieverError(
                "Cannot remove document version registry."
            ) from exc

        return deleted

    def delete_session(self, session_id: str) -> int:
        """Delete all document versions belonging to one session."""

        self._require(session_id=session_id)

        deleted = self._delete_where(
            {"session_id": session_id}
        )

        try:
            with self._connect_registry() as connection:
                connection.execute(
                    """
                    DELETE FROM active_versions
                    WHERE session_id = ?
                    """,
                    (session_id,),
                )
        except Exception as exc:
            raise RetrieverError(
                "Cannot remove session version registry."
            ) from exc

        return deleted

    # ---------------------------------------------------------
    # Counting
    # ---------------------------------------------------------

    def count(
        self,
        session_id: str | None = None,
    ) -> int:
        """Count active chunks in one session or all stored chunks."""

        try:
            if session_id is None:
                return self.collection.count()

            pairs = self._active_pairs(session_id)

            if not pairs:
                return 0

            found = self.collection.get(
                where=self._active_where(session_id, pairs),
                include=[],  # chỉ lấy id, không tải nội dung
            )

            return len(found["ids"])

        except Exception as exc:
            if isinstance(exc, RetrieverError):
                raise

            raise RetrieverError(
                "Cannot count stored chunks."
            ) from exc
