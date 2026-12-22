from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HintLevel = Literal["Level 1", "Level 2", "Level 3"]
ContextMode = Literal["FILE", "FILES", "PROJECT"]


class ParsedError(BaseModel):
    model_config = ConfigDict(extra="allow")

    error_category: str | None = None
    error_type: str | None = None
    error_message: str | None = None
    error_line: int | None = None


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    hint_level: HintLevel | None = None


class ProjectFileContext(BaseModel):
    relative_path: str = Field(min_length=1, max_length=260)
    content: str = Field(max_length=8192)
    diagnostics: list[dict[str, Any]] = Field(default_factory=list, max_length=10)

    @field_validator("relative_path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        segments = normalized.split("/")
        basename = segments[-1].lower()
        extension = f".{basename.rsplit('.', 1)[-1]}" if "." in basename else ""
        if (
            normalized.startswith("/")
            or (len(normalized) > 1 and normalized[1] == ":")
            or any(segment in {".", ".."} for segment in segments)
            or any(
                part.lower() in {".git", "node_modules", "vendor", ".venv", "venv"}
                for part in segments
            )
            or any(
                term in segment.lower()
                for segment in segments
                for term in (".env", "secret", "credential", "token", "private")
            )
            or extension in {".pem", ".key", ".p12", ".pfx", ".keystore"}
        ):
            raise ValueError("Project context path is not allowed.")
        return normalized

    @field_validator("content")
    @classmethod
    def validate_content_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 8192:
            raise ValueError("Each project context file must be at most 8 KB.")
        return value


def validate_workspace_paths(paths: list[str]) -> list[str]:
    for path in paths:
        normalized = path.replace("\\", "/")
        segments = normalized.split("/")
        if (
            not normalized
            or normalized.startswith("/")
            or (len(normalized) > 1 and normalized[1] == ":")
            or any(segment in {".", ".."} for segment in segments)
            or any(
                segment.lower()
                in {".git", "node_modules", "vendor", ".venv", "venv"}
                for segment in segments
            )
            or any(
                term in segment.lower()
                for segment in segments
                for term in (".env", "secret", "credential", "token", "private")
            )
        ):
            raise ValueError("Workspace map contains a disallowed path.")
    return [path.replace("\\", "/") for path in paths]


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # field lạ sẽ bị lỗi 422

    request_id: UUID
    session_id: UUID
    user_id: str                    # có thể là "anonymous-local-user"
    project_id: UUID | None = None  # Module 2 chưa gửi
    use_user_docs: bool = True

    message: str = ""
    code_snippet: str = ""
    relative_path: str | None = None
    line_offset: int = Field(default=1, ge=1)
    language: str = "plaintext"
    hint_level: HintLevel

    parsed_error: ParsedError | None = None
    raw_diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    terminal_log: str | None = None
    terminal_round: int = Field(default=0, ge=0, le=2)
    project_files: list[ProjectFileContext] = Field(
        default_factory=list, max_length=6
    )
    context_mode: ContextMode = "FILE"
    workspace_files: list[str] = Field(default_factory=list, max_length=80)
    conversation_history: list[ConversationMessage] = Field(default_factory=list)
    execution_trace: dict[str, Any] | None = None

    @field_validator("workspace_files")
    @classmethod
    def validate_workspace_file_paths(cls, paths: list[str]) -> list[str]:
        return validate_workspace_paths(paths)

    @model_validator(mode="after")
    def validate_project_context_size(self) -> "AnalysisRequest":
        total_bytes = sum(
            len(project_file.content.encode("utf-8"))
            for project_file in self.project_files
        )
        if total_bytes > 12 * 1024:
            raise ValueError("Total project context must be at most 12 KB.")
        if len(self.code_snippet.encode("utf-8")) + total_bytes > 12 * 1024:
            raise ValueError("Combined code context must be at most 12 KB.")
        if sum(len(path.encode("utf-8")) + 1 for path in self.workspace_files) > 4 * 1024:
            raise ValueError("Project structure context must be at most 4 KB.")
        if self.context_mode != "PROJECT" and self.workspace_files:
            raise ValueError("workspace_files requires context_mode=PROJECT.")
        return self