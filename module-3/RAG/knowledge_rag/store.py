from pathlib import Path
from typing import TYPE_CHECKING

from .embedding import DIMENSION, MODEL_NAME, MODEL_REVISION

if TYPE_CHECKING:
    from chromadb.api.models.Collection import Collection

COLLECTION = "knowledge_chunks"
GLOBAL_FILTER = {"scope": "global"}
GLOBAL_USER_ID = "__global__"
COLLECTION_METADATA = {
    "schema_version": 1,
    "embedding_model": MODEL_NAME,
    "embedding_revision": MODEL_REVISION,
    "embedding_dimension": DIMENSION,
}


def open_collection(path: Path, *, create: bool = False) -> tuple["Collection", int]:
    import chromadb
    from chromadb.config import Settings

    client = chromadb.PersistentClient(
        path=str(path.resolve()), settings=Settings(anonymized_telemetry=False),
    )
    if create:
        collection = client.get_or_create_collection(
            COLLECTION, embedding_function=None, metadata=COLLECTION_METADATA,
            configuration={"hnsw": {"space": "cosine"}},
        )
    else:
        collection = client.get_collection(COLLECTION, embedding_function=None)

    metadata = collection.metadata or {}
    hnsw = collection.configuration.get("hnsw") or {}
    if (any(metadata.get(key) != value for key, value in COLLECTION_METADATA.items())
            or hnsw.get("space") != "cosine"):
        raise ValueError(f"Incompatible {COLLECTION} schema or embedding model. Use a new DB directory.")
    return collection, client.get_max_batch_size()
