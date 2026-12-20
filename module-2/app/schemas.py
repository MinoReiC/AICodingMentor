from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, Field, field_validator, model_validator

SelectedLevel = Literal["BASIC_HINT", "DETAILED_EXPLANATION", "SOLUTION"]
HintLevel = Literal["Level 1", "Level 2", "Level 3"]


class DiagnosticItem(BaseModel):
    message: str = ""
    severity: str = "Error"
    file: str = ""
    start_line: int | None = Field(default=None, ge=1)
    start_column: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    end_column: int | None = Field(default=None, ge=1)
    line: int | None = Field(default=None, ge=1)
    source: str | None = None


class FileContext(BaseModel):
    relative_path: str | None = None
    scope_mode: str | None = None
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)


class DebugAnalyzeRequest(BaseModel):
    request_id: UUID | None = None
    session_id: UUID | None = None
    message: str = Field(default="", max_length=4000)
    code: str = Field(default="", max_length=50000)
    language: str | None = "plaintext"
    selected_level: SelectedLevel = "BASIC_HINT"
    diagnostics: list[DiagnosticItem] = Field(default_factory=list)
    terminal_log: str | None = None
    file_context: FileContext | None = None
    use_user_docs: bool = True

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, v: Any) -> str:
        if v is None or not str(v).strip():
            return "plaintext"
        return str(v).strip().lower()

    @model_validator(mode="after")
    def validate_code_or_message(self) -> "DebugAnalyzeRequest":
        if not self.code.strip() and not self.message.strip():
            raise ValueError("Trường 'code' và 'message' không được đồng thời rỗng.")
        return self


class ReferenceItem(BaseModel):
    title: str
    source: str
    programming_language: str
    snippet: str = ""


class ErrorDetail(BaseModel):
    code: str
    message: str


class DebugAnalyzeResponse(BaseModel):
    request_id: str
    session_id: str
    status: Literal["success", "error"] = "success"
    level: SelectedLevel
    answer: str
    suggested_code: str | None = None
    references: list[ReferenceItem] = Field(default_factory=list)
    error: ErrorDetail | None = None


class ParsedError(BaseModel):
    error_category: str = "LOGIC_OR_MANUAL"
    error_type: str = "UNKNOWN"
    error_message: str = ""
    error_line: int | None = None


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    hint_level: HintLevel | None = None


class Contract2DiagnoseRequest(BaseModel):
    request_id: str
    session_id: str
    user_id: str
    use_user_docs: bool = True
    message: str = ""
    code_snippet: str = ""
    relative_path: str | None = None
    line_offset: int = 1
    language: str = "plaintext"
    hint_level: HintLevel = "Level 1"
    parsed_error: ParsedError | None = None
    raw_diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    terminal_log: str | None = None
    conversation_history: list[HistoryMessage] = Field(default_factory=list)
    execution_trace: dict[str, Any] | None = None


class DocumentItemResponse(BaseModel):
    document_id: str
    scope: Literal["USER", "GLOBAL"]
    user_id: str | None = None
    file_name: str
    file_type: Literal["pdf", "docx"]
    file_size_bytes: int
    status: Literal["PROCESSING", "SUCCESS", "FAILED"]
    chunk_count: int = 0
    error_message: str | None = None
    created_at: str
    updated_at: str
