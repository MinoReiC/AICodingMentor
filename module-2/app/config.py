from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "module2-backend-orchestrator"
    app_version: str = "2.0.0"
    host: str = "0.0.0.0"
    port: int = 8000

    database_url: str = "postgresql://postgres:password123@localhost:5432/coding_mentor"
    sqlite_fallback_path: str = "./mentor_local.db"
    enable_history_storage: bool = True

    ai_engine_url: str = "http://localhost:8001"
    ai_timeout_seconds: float = 175.0
    module3_internal_token: str = ""
    mock_ai_mode: bool = True

    access_token: str = ""
    admin_api_key: str = ""
    upload_dir: str = "./uploads"

    max_debug_payload_bytes: int = 512 * 1024
    max_document_bytes: int = 10 * 1024 * 1024

    @model_validator(mode="after")
    def validate_required_settings(self) -> "Settings":
        if self.ai_timeout_seconds <= 0:
            raise ValueError("AI_TIMEOUT_SECONDS phải lớn hơn 0.")
        if not self.mock_ai_mode:
            if not self.module3_internal_token.strip():
                raise ValueError("MODULE3_INTERNAL_TOKEN là bắt buộc khi MOCK_AI_MODE=false (FR-BE-12).")
            if not self.ai_engine_url.strip():
                raise ValueError("AI_ENGINE_URL là bắt buộc khi MOCK_AI_MODE=false.")
        return self


def validate_runtime_config(current_settings: Settings) -> None:
    """Re-validate mutable settings at application startup."""
    current_settings.validate_required_settings()


settings = Settings()
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
