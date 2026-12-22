from typing import Any
from uuid import UUID
from ai_engine.schemas.code_analysis import CodeFileAnalysis

from pydantic import BaseModel, Field

from ai_engine.schemas.analysis_request import (
    ContextMode, ConversationMessage, HintLevel, ParsedError, ProjectFileContext,
)
from ai_engine.schemas.analysis_response import Finding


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
    terminal_round: int = Field(default=0, ge=0, le=2)
    project_files: list[ProjectFileContext] = Field(default_factory=list)
    context_mode: ContextMode = "FILE"
    workspace_files: list[str] = Field(default_factory=list)
    execution_trace: dict[str, Any] | None = None
    conversation_history: list[ConversationMessage] = Field(default_factory=list)
    code_analysis: CodeFileAnalysis | None = None
    related_code_analysis: list[CodeFileAnalysis] = Field(default_factory=list)
    cross_file_dependencies: list[str] = Field(default_factory=list)
    analysis_context: list[str] = Field(default_factory=list)
    analysis_findings: list[Finding] = Field(default_factory=list)