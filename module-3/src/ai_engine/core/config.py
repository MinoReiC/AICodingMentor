import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


@dataclass(frozen=True)
class Settings:
    app_host: str
    app_port: int

    ollama_base_url: str
    ollama_model: str
    ollama_fast_model: str
    ollama_timeout: float
    ollama_temperature: float
    ollama_num_predict: int
    analysis_timeout_seconds: float

    def __post_init__(self):
        parsed_url = urlparse(self.ollama_base_url)

        if parsed_url.scheme not in ("http", "https"):
            raise ValueError("OLLAMA_BASE_URL must use HTTP or HTTPS")

        if not parsed_url.netloc:
            raise ValueError("OLLAMA_BASE_URL is invalid")

        if self.ollama_timeout <= 0:
            raise ValueError("OLLAMA_TIMEOUT must be positive")

        if self.ollama_num_predict <= 0:
            raise ValueError("OLLAMA_NUM_PREDICT must be positive")

        if self.analysis_timeout_seconds <= 0:
            raise ValueError("ANALYSIS_TIMEOUT_SECONDS must be positive")

        if not 0 <= self.ollama_temperature <= 2:
            raise ValueError("OLLAMA_TEMPERATURE must be between 0 and 2")


@lru_cache
def get_settings() -> Settings:
    return Settings(
        app_host=os.getenv("HOST", "0.0.0.0"),
        app_port=int(os.getenv("PORT", "8001")),
        ollama_base_url=os.getenv(
            "OLLAMA_BASE_URL", "http://localhost:11434"
        ).rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5-coder:3b"),
        ollama_fast_model=os.getenv(
            "OLLAMA_FAST_MODEL", "qwen2.5-coder:1.5b"
        ),
        ollama_timeout=float(os.getenv("OLLAMA_TIMEOUT", "120")),
        ollama_temperature=float(os.getenv("OLLAMA_TEMPERATURE", "0.2")),
        ollama_num_predict=int(os.getenv("OLLAMA_NUM_PREDICT", "192")),
        analysis_timeout_seconds=float(
            os.getenv("ANALYSIS_TIMEOUT_SECONDS", "100")
        ),
    )