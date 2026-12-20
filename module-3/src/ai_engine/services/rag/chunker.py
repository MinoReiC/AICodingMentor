from dataclasses import dataclass


@dataclass
class DocumentChunk:
    content: str
    chunk_index: int


class DocumentChunker:
    """Split document text into overlapping chunks while preserving lines."""

    def __init__(
        self,
        chunk_size: int = 1000,
        chunk_overlap: int = 150,
    ):
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")

        if chunk_overlap < 0:
            raise ValueError("chunk_overlap cannot be negative")

        if chunk_overlap >= chunk_size:
            raise ValueError(
                "chunk_overlap must be smaller than chunk_size"
            )

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def _overlap_lines(self, lines: list[str]) -> list[str]:
        tail = []

        for line in reversed(lines):
            candidate = [line, *tail]

            if len("\n".join(candidate)) > self.chunk_overlap:
                break

            tail.insert(0, line)

        return tail

    def split(self, text: str) -> list[DocumentChunk]:
        if not text or not text.strip():
            return []

        lines = text.splitlines()

        contents = []
        current = []

        for line in lines:
            candidate = "\n".join([*current, line])

            if current and len(candidate) > self.chunk_size:
                contents.append("\n".join(current))
                current = self._overlap_lines(current)

                candidate = "\n".join([*current, line])

                if len(candidate) > self.chunk_size:
                    current = []

            current.append(line)

        if current:
            contents.append("\n".join(current))

        return [
            DocumentChunk(
                content=content,
                chunk_index=index,
            )
            for index, content in enumerate(contents)
        ]