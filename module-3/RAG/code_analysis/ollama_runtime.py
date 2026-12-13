import ipaddress
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .diagnosis_models import DiagnosisProposal


class RuntimeConfigurationError(ValueError):
    pass


class RuntimeUnavailable(Exception):
    pass


class InvalidModelOutput(Exception):
    pass


@dataclass(frozen=True)
class OllamaRuntime:
    model: str
    base_url: str
    transport: httpx.AsyncBaseTransport | None = None

    def __post_init__(self) -> None:
        if not self.model.strip() or any(part == "cloud" for part in
                                         self.model.lower().replace(":", "-").replace("/", "-").split("-")):
            raise RuntimeConfigurationError("LLM_MODEL must name a locally installed Ollama model.")
        try:
            url = urlsplit(self.base_url)
            port = url.port
            hostname = url.hostname
            local = hostname == "localhost" or bool(hostname and ipaddress.ip_address(hostname).is_loopback)
        except ValueError as error:
            raise RuntimeConfigurationError("OLLAMA_BASE_URL must be a loopback HTTP origin.") from error
        if (not local or url.scheme != "http" or url.username or url.password
                or url.path not in ("", "/") or url.query or url.fragment or port == 0):
            raise RuntimeConfigurationError("OLLAMA_BASE_URL must be a loopback HTTP origin.")

    @classmethod
    def from_env(cls):
        if os.getenv("LLM_PROVIDER", "ollama").strip().lower() != "ollama":
            raise RuntimeConfigurationError("This runtime supports LLM_PROVIDER=ollama.")
        return cls(
            model=os.getenv("LLM_MODEL", "").strip(),
            base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip(),
        )

    async def generate(
        self, messages: list[dict[str, str]], timeout: float, *, schema: dict | None = None,
    ) -> str:
        try:
            async with httpx.AsyncClient(
                timeout=timeout, trust_env=False, transport=self.transport,
            ) as client:
                response = await client.post(
                    self.base_url.rstrip("/") + "/api/chat",
                    json={
                        "model": self.model, "messages": messages, "stream": False,
                        "format": schema if schema is not None else DiagnosisProposal.model_json_schema(),
                        "options": {"temperature": 0, "num_predict": 2048},
                    },
                )
                response.raise_for_status()
        except httpx.TimeoutException as error:
            raise TimeoutError from error
        except httpx.HTTPError as error:
            raise RuntimeUnavailable from error

        try:
            body = response.json()
            text = body["message"]["content"]
            if not isinstance(text, str) or not text.strip() or len(text) > 32_000 or body.get("done_reason") == "length":
                raise ValueError("Incomplete or oversized Ollama output.")
        except (ValueError, KeyError, TypeError) as error:
            raise InvalidModelOutput from error
        return text
