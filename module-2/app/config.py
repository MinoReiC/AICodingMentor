from pathlib import Path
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
    ai_timeout_seconds: float = 110.0
    mock_ai_mode: bool = True

    access_token: str = ""
    admin_api_key: str = "admin-secret-key-2026"
    upload_dir: str = "./uploads"

    max_debug_payload_bytes: int = 100 * 1024
    max_document_bytes: int = 10 * 1024 * 1024


settings = Settings()
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
