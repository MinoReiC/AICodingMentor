
from typing import Any

import httpx

from ai_engine.core.config import get_settings


class OllamaClientError(Exception):
    """Base exception for Ollama client errors."""


class OllamaConnectionError(OllamaClientError):
    """Ollama server cannot be reached."""


class OllamaTimeoutError(OllamaClientError):
    """Ollama request timed out."""


class OllamaClient:
    def __init__(self):
        self.settings = get_settings()
        self.base_url = self.settings.ollama_base_url
        self.model = self.settings.ollama_model
        self.timeout = self.settings.ollama_timeout

    async def generate(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        response_format: dict[str, Any] | str | None = None,
        model: str | None = None,
        num_predict: int | None = None,
    ) -> str:
        """
        Send chat messages to Ollama and return generated content.
        """

        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": (
                    temperature
                    if temperature is not None
                    else self.settings.ollama_temperature
                ),
                "num_predict": (
                    num_predict
                    if num_predict is not None
                    else self.settings.ollama_num_predict
                ),
            },
        }

        if response_format is not None:
            payload["format"] = response_format

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:
                response = await client.post(
                    f"{self.base_url}/api/chat",
                    json=payload,
                )

                response.raise_for_status()

                result = response.json()

                content = result.get("message", {}).get("content")

                if not isinstance(content, str) or not content.strip():
                    raise OllamaClientError(
                        "Ollama returned an empty response."
                    )

                return content.strip()

        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(
                "Ollama request timed out."
            ) from exc

        except httpx.HTTPStatusError as exc:
            raise OllamaClientError(
                f"Ollama HTTP error: {exc.response.status_code}"
            ) from exc

        except httpx.RequestError as exc:
            raise OllamaConnectionError(
                f"Cannot connect to Ollama: {exc}"
            ) from exc

        except ValueError as exc:
            raise OllamaClientError(
                "Invalid JSON response from Ollama."
            ) from exc

    async def health_check(self) -> bool:
        """Check whether the Ollama server is reachable."""

        try:
            async with httpx.AsyncClient(
                timeout=10.0
            ) as client:
                response = await client.get(
                    f"{self.base_url}/api/tags"
                )

                response.raise_for_status()
                return True

        except (httpx.HTTPError, ValueError):
            return False
