
import httpx

from ai_engine.core.config import get_settings


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


class OllamaEmbedding:
    """Generate text embeddings using Ollama."""

    def __init__(self):
        settings = get_settings()
        self.base_url = settings.ollama_base_url
        self.model = "nomic-embed-text"
        self.timeout = settings.ollama_timeout

    async def embed(self, text: str) -> list[float]:
        if not text or not text.strip():
            raise ValueError("Text cannot be empty")

        payload = {
            "model": self.model,
            "input": text,
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:
                response = await client.post(
                    f"{self.base_url}/api/embed",
                    json=payload,
                )
                response.raise_for_status()

                result = response.json()
                embeddings = result.get("embeddings")

                if (
                    not isinstance(embeddings, list)
                    or not embeddings
                    or not isinstance(embeddings[0], list)
                    or not embeddings[0]
                ):
                    raise EmbeddingError(
                        "Ollama returned invalid embeddings."
                    )

                vector = embeddings[0]

                if not all(
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    for value in vector
                ):
                    raise EmbeddingError(
                        "Embedding contains invalid values."
                    )

                return [float(value) for value in vector]

        except httpx.HTTPStatusError as exc:
            raise EmbeddingError(
                f"Ollama embedding HTTP error: "
                f"{exc.response.status_code}"
            ) from exc

        except httpx.RequestError as exc:
            raise EmbeddingError(
                "Cannot connect to Ollama embedding service."
            ) from exc

        except ValueError as exc:
            raise EmbeddingError(
                "Invalid JSON response from Ollama."
            ) from exc

    async def embed_many(
        self,
        texts: list[str],
    ) -> list[list[float]]:
        if not texts:
            return []

        return [
            await self.embed(text)
            for text in texts
        ]
