from typing import Any
from uuid import UUID
from ai_engine.schemas.code_analysis import CodeFileAnalysis

from pydantic import BaseModel, Field

from ai_engine.schemas.analysis_request import (
    ConversationMessage, HintLevel, ParsedError,
)


class CodeContext(BaseModel):
    content: str
    relative_path: str | None = None
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class DebugCase(BaseModel):
    request_id: UUID
    session_id: UUID
    user_id: str
    project_id: UUID | None = None
    use_user_docs: bool

    hint_level: HintLevel
    language: str
    user_message: str
    code_context: CodeContext

    parsed_error: ParsedError | None = None
    raw_diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    terminal_log: str | None = None
    execution_trace: dict[str, Any] | None = None
    conversation_history: list[ConversationMessage] = Field(default_factory=list)
    code_analysis: CodeFileAnalysis | None = None
    analysis_context: list[str] = Field(default_factory=list)