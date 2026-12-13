from bisect import bisect_left
from collections.abc import Iterator

from .embedding import Embedder

# Chroma documents support up to 16 KiB. Keep a margin for its backend.
MAX_CHUNK_BYTES = 15 * 1024


def split_text(text: str, embedder: Embedder, size: int, overlap: int) -> Iterator[str]:
    """Keep original text and prefer paragraph or line boundaries near the token limit."""
    if not 8 <= size <= embedder.max_tokens or not 0 <= overlap < size // 2:
        raise ValueError("Chunk size must be 8 to the model limit and overlap below half the size.")

    offsets = embedder.tokenizer(
        text, add_special_tokens=False, truncation=False, return_offsets_mapping=True,
    )["offset_mapping"]
    starts = [start for start, _ in offsets]
    total = len(starts)
    prefix_tokens = embedder.passage_length("")
    start = 0
    while start < total:
        left = starts[start] if start else 0
        line_start = text.rfind("\n", 0, left) + 1
        if not text[line_start:left].strip():
            left = line_start  # Retain indentation when starting on a new code line.

        end = min(total, start + size - prefix_tokens)
        if end < total:
            earliest = min(end, start + max(overlap + 1, (end - start) * 2 // 3))
            for separator in ("\n\n", "\n"):
                boundary = text.rfind(separator, starts[earliest], starts[end])
                if boundary >= 0:
                    end = bisect_left(starts, boundary + len(separator), earliest, end + 1)
                    break

        while end > start:
            right = len(text) if end == total else starts[end]
            chunk = text[left:right].lstrip("\n").rstrip()
            if (chunk.strip() and len(chunk.encode("utf-8")) <= MAX_CHUNK_BYTES
                    and embedder.passage_length(chunk) <= size):
                break
            end -= 1
        else:
            raise ValueError("Unable to fit text within the chunk budget.")

        yield chunk
        if end == total:
            return
        start = max(start + 1, end - overlap)
