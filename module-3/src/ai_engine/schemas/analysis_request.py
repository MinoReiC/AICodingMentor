from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

HintLevel = Literal["Level 1", "Level 2", "Level 3"]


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
    conversation_history: list[ConversationMessage] = Field(default_factory=list)
    execution_trace: dict[str, Any] | None = None