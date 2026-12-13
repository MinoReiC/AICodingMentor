import hashlib
import json
import logging
from datetime import datetime, timezone
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, UUID, uuid5

from .chunk import split_text
from .embedding import DIMENSION, Embedder
from .extract import MAX_FILE_BYTES, SUPPORTED_SUFFIXES, Extracted, extract
from .store import GLOBAL_FILTER, GLOBAL_USER_ID, ProjectScope

if TYPE_CHECKING:
    from chromadb.api.models.Collection import Collection

LOG = logging.getLogger(__name__)
PIPELINE_VERSION = 1


def source_files(root: Path) -> list[Path]:
    if not root.is_dir():
        raise ValueError(f"Source directory does not exist: {root}")
    resolved_root = root.resolve()
    return sorted(
        path for path in root.rglob("*")
        if path.suffix.lower() in SUPPORTED_SUFFIXES and path.is_file()
        and path.resolve().is_relative_to(resolved_root)
        and not any(part.startswith((".", "~$")) for part in path.relative_to(root).parts)
    )


def seed_document(
    collection: "Collection",
    embedder: Embedder,
    path: Path,
    relative: Path,
    *,
    size: int,
    overlap: int,
    batch_size: int,
    write_limit: int,
    language: str,
    project: ProjectScope | None = None,
) -> tuple[int, bool]:
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("File exceeds 20 MiB.")
    return index_document(
        collection, embedder, data, relative, size=size, overlap=overlap,
        batch_size=batch_size, write_limit=write_limit, language=language, project=project,
    )


def index_document(
    collection: "Collection",
    embedder: Embedder,
    data: bytes,
    relative: Path,
    *,
    size: int,
    overlap: int,
    batch_size: int,
    write_limit: int,
    language: str,
    project: ProjectScope | None = None,
    document_id: UUID | None = None,
    extracted: Extracted | None = None,
) -> tuple[int, bool]:
    """Return the stored chunk count and whether this revision needed a write."""
    source = relative.as_posix()
    if project is None:
        owner = {**GLOBAL_FILTER, "user_id": GLOBAL_USER_ID}
        identity = f"global:{source}"
        filters = [GLOBAL_FILTER]
    else:
        owner = project.metadata
        identity = "project:" + json.dumps([project.user_id, project.project_id, source])
        filters = [{key: value} for key, value in owner.items()]
    if document_id is None:
        document_id = uuid5(NAMESPACE_URL, f"urn:aicodingmentor:knowledge:{identity}")
        chunk_namespace = document_id
    else:
        # Backend IDs can repeat in different projects. Chroma chunk IDs are collection-wide.
        chunk_namespace = uuid5(document_id, identity)
    where = {"$and": [*filters, {"document_id": str(document_id)}]}

    content_hash = hashlib.sha256(data).hexdigest()
    revision = f"{PIPELINE_VERSION}:{content_hash}:{size}:{overlap}:{language}"

    previous = collection.get(where=where, include=["metadatas"])
    old_ids = previous["ids"]
    if old_ids and all(
        metadata.get("revision") == revision and metadata.get("document_chunk_count") == len(old_ids)
        for metadata in previous["metadatas"]
    ):
        return len(old_ids), False

    document = extracted if extracted is not None else extract(relative, data)
    if document.empty_pages:
        LOG.warning("%s: no extractable text on PDF pages %s", source, document.empty_pages)

    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    category = relative.parts[0] if len(relative.parts) > 1 else "general"
    ids, documents, metadatas = [], [], []
    for section in document.sections:
        for text in split_text(section.text, embedder, size, overlap):
            index = len(documents)
            ids.append(str(uuid5(chunk_namespace, f"{revision}:{index}")))
            documents.append(text)
            metadata = {
                **owner,
                "document_id": str(document_id),
                "document_title": document.title,
                "chunk_index": index,
                "language": language,
                "tags": [language, category] if language != category else [language],
                "source": source,
                "format": relative.suffix.lower().lstrip("."),
                "created_at": created_at,
                "revision": revision,
            }
            if section.page is not None:
                metadata["page"] = section.page
            if section.heading:
                metadata["heading"] = section.heading
            if document.source_url:
                metadata["source_url"] = document.source_url
            metadatas.append(metadata)
    if not documents:
        raise ValueError("Document produced no tokenizable chunks.")

    # Finish extraction and inference before touching any indexed revision.
    vectors = embedder.passages(documents, batch_size=batch_size)
    if vectors.shape != (len(documents), DIMENSION):
        raise ValueError(f"Unexpected embedding shape: {vectors.shape}")
    for metadata in metadatas:
        metadata["document_chunk_count"] = len(documents)
    for start in range(0, len(ids), write_limit):
        batch = slice(start, start + write_limit)
        collection.upsert(
            ids=ids[batch], documents=documents[batch],
            metadatas=metadatas[batch], embeddings=vectors[batch],
        )

    current_ids = set(ids)
    for stale_ids in batched((old for old in old_ids if old not in current_ids), write_limit):
        collection.delete(ids=list(stale_ids))
    return len(documents), True
