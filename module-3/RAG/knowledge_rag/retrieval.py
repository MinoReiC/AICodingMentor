import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .embedding import Embedder
from .store import GLOBAL_FILTER, ProjectScope

if TYPE_CHECKING:
    from chromadb.api.models.Collection import Collection

MAX_TOP_K = 5
DEFAULT_MIN_SIMILARITY = 0.70


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    content: str
    distance: float
    metadata: dict


def retrieve(
    collection: "Collection",
    embedder: Embedder,
    question: str,
    *,
    project: ProjectScope | None = None,
    code_context: str = "",
    top_k: int = MAX_TOP_K,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
) -> list[RetrievedChunk]:
    """Select up to top_k cosine-ranked chunks per authorized scope."""
    if not 1 <= top_k <= MAX_TOP_K:
        raise ValueError(f"top_k must be between 1 and {MAX_TOP_K}.")
    if not -1 <= min_similarity <= 1:
        raise ValueError("min_similarity must be between -1 and 1.")
    vector = embedder.query(question, code_context=code_context)
    scopes = [("global", GLOBAL_FILTER, GLOBAL_FILTER)]
    if project is not None:
        scopes.insert(0, ("project", project.where, project.metadata))

    candidates = []
    for scope, where, expected in scopes:
        result = collection.query(
            query_embeddings=vector, where=where, n_results=top_k * 4,
            include=["documents", "metadatas", "distances"],
        )
        for chunk_id, content, distance, metadata in zip(
            result["ids"][0], result["documents"][0],
            result["distances"][0], result["metadatas"][0], strict=True,
        ):
            if (not metadata or any(metadata.get(key) != value for key, value in expected.items())
                    or not content or distance is None or not math.isfinite(distance)):
                continue
            similarity = max(-1.0, min(1.0, 1.0 - distance))
            if similarity >= min_similarity:
                candidates.append((scope, RetrievedChunk(chunk_id, content, distance, metadata)))

    selected, seen = [], set()
    counts = dict.fromkeys((scope for scope, _, _ in scopes), 0)
    # Stable sort uses the project result first when the same text has the same distance.
    for scope, hit in sorted(candidates, key=lambda item: item[1].distance):
        content_key = hit.content.rstrip()
        if counts[scope] >= top_k or content_key in seen:
            continue
        selected.append(hit)
        seen.add(content_key)
        counts[scope] += 1
    return selected
