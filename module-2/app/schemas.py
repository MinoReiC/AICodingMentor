from typing import Any, Literal
import json
from uuid import UUID
from pathlib import PurePath, PureWindowsPath
from pydantic import BaseModel, Field, field_validator, model_validator

SelectedLevel = Literal["BASIC_HINT", "DETAILED_EXPLANATION", "SOLUTION"]
HintLevel = Literal["Level 1", "Level 2", "Level 3"]
AnalysisMode = Literal["AUTO", "STANDARD", "BUSINESS_DOCS"]
ResolvedAnalysisMode = Literal["STANDARD", "BUSINESS_DOCS"]
ConfidenceLevel = Literal["LOW", "MEDIUM", "HIGH"]
ValidationStatus = Literal["passed", "partial", "failed"]
CheckStatus = Literal["passed", "failed", "skipped", "warning"]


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
    document_version: int | str | None = None
    cursor_line: int | None = Field(default=None, ge=1)

    @field_validator("document_version")
    @classmethod
    def validate_document_version(cls, value: int | str | None) -> int | str | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("document_version phải là số nguyên không âm hoặc chuỗi không rỗng.")
        if isinstance(value, int):
            if value < 0:
                raise ValueError("document_version không được âm.")
            return value
        stripped = value.strip()
        if not stripped:
            raise ValueError("document_version không được rỗng.")
        return stripped

    @field_validator("relative_path")
    @classmethod
    def require_relative_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if PurePath(value).is_absolute() or PureWindowsPath(value).is_absolute():
            raise ValueError("relative_path phải là đường dẫn tương đối.")
        if ".." in PurePath(value).parts or ".." in PureWindowsPath(value).parts:
            raise ValueError("relative_path không được thoát khỏi workspace.")
        return value


class DebugAnalyzeRequest(BaseModel):
    request_id: UUID
    session_id: UUID | None = None
    message: str = Field(default="", max_length=4000)
    code: str = Field(default="", max_length=400000)
    language: str | None = "plaintext"
    selected_level: SelectedLevel = "DETAILED_EXPLANATION"
    diagnostics: list[DiagnosticItem] = Field(default_factory=list)
    terminal_log: str | None = None
    file_context: FileContext | None = None
    use_user_docs: bool = True
    analysis_mode: AnalysisMode = "AUTO"
    selected_document_ids: list[UUID] = Field(default_factory=list, max_length=20)
    debug_runtime_state: dict[str, Any] | None = None
    user_hypothesis: str | None = Field(default=None, max_length=1500)

    @field_validator("debug_runtime_state")
    @classmethod
    def enforce_debug_runtime_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
        if len(encoded) > 8192:
            raise ValueError("debug_runtime_state vượt quá giới hạn 8 KB.")
        return value

    @field_validator("request_id", "session_id")
    @classmethod
    def require_uuid_v4(cls, value: UUID | None) -> UUID | None:
        if value is not None and value.version != 4:
            raise ValueError("UUID phải có phiên bản 4.")
        return value

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, v: Any) -> str:
        if v is None or not str(v).strip():
            return "plaintext"
        return str(v).strip().lower()

    @model_validator(mode="after")
    def validate_code_or_message(self) -> "DebugAnalyzeRequest":
        if (
            not self.code.strip()
            and not self.message.strip()
            and not (self.terminal_log and self.terminal_log.strip())
            and not self.diagnostics
        ):
            raise ValueError("Cần có code, câu hỏi, diagnostic hoặc terminal log.")
        return self


class ReferenceItem(BaseModel):
    title: str
    source: str
    programming_language: str
    snippet: str = ""
    document_id: str | None = None
    page: int | None = Field(default=None, ge=1)
    relevance: float | None = Field(default=None, ge=0, le=1)


class ErrorDetail(BaseModel):
    code: str
    message: str


class ConfidenceReport(BaseModel):
    level: ConfidenceLevel
    basis: list[str] = Field(default_factory=list)


class ValidationCheck(BaseModel):
    name: str
    status: CheckStatus
    detail: str


class ValidationReport(BaseModel):
    status: ValidationStatus
    checks: list[ValidationCheck] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Contract2DiagnoseResponse(BaseModel):
    request_id: UUID
    session_id: UUID
    hint_level: HintLevel
    status: Literal["success"]
    level: HintLevel
    answer: str = Field(min_length=1)
    suggested_code: str | None
    references: list[ReferenceItem] = Field(default_factory=list)
    confidence: ConfidenceReport
    validation: ValidationReport
    error_category: str | None = None
    hypothesis_feedback: str | None = None
    agent_trace: dict[str, Any] | None = None
    error: None = None

    @model_validator(mode="after")
    def enforce_response_level(self) -> "Contract2DiagnoseResponse":
        if self.level != self.hint_level:
            raise ValueError("AI Engine level không khớp hint_level.")
        if self.level != "Level 3" and self.suggested_code is not None:
            raise ValueError("AI Engine không được trả suggested_code ở Level 1–2.")
        return self


class DebugAnalyzeResponse(BaseModel):
    request_id: str
    session_id: str
    status: Literal["success", "error"] = "success"
    level: SelectedLevel
    hint_level: HintLevel | None = None
    answer: str
    suggested_code: str | None = None
    references: list[ReferenceItem] = Field(default_factory=list)
    confidence: ConfidenceReport | None = None
    validation: ValidationReport | None = None
    analysis_mode: ResolvedAnalysisMode = "STANDARD"
    used_user_docs: list[str] = Field(default_factory=list)
    error_category: str | None = None
    hypothesis_feedback: str | None = None
    agent_trace: dict[str, Any] | None = None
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
    analysis_mode: ResolvedAnalysisMode = "STANDARD"
    selected_document_ids: list[str] = Field(default_factory=list)
    user_doc_names: list[str] = Field(default_factory=list)
    message: str = ""
    code_snippet: str = ""
    relative_path: str | None = None
    scope_mode: Literal["SELECTION", "ACTIVE_FILE"] = "ACTIVE_FILE"
    line_offset: int = 1
    language: str = "plaintext"
    hint_level: HintLevel = "Level 1"
    parsed_error: ParsedError | None = None
    raw_diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    terminal_log: str | None = None
    conversation_history: list[HistoryMessage] = Field(default_factory=list)
    cursor_line: int | None = Field(default=None, ge=1)
    debug_runtime_state: dict[str, Any] | None = None
    user_hypothesis: str | None = None
    recurring_mistakes: list[str] = Field(default_factory=list)
    execution_trace: dict[str, Any] | None = None


class DocumentItemResponse(BaseModel):
    document_id: str
    scope: Literal["USER", "GLOBAL"]
    user_id: str | None = None
    file_name: str
    file_type: Literal["pdf", "docx", "txt", "md"]
    file_size_bytes: int
    status: Literal["PROCESSING", "SUCCESS", "FAILED"]
    chunk_count: int = 0
    error_message: str | None = None
    created_at: str
    updated_at: str


class MistakeStatItem(BaseModel):
    language: str
    error_category: str
    count: int = Field(ge=1)
    last_error_type: str | None = None
    last_seen_at: str | None = None


class UserMistakesResponse(BaseModel):
    client_id: str
    mistakes: list[MistakeStatItem] = Field(default_factory=list)
    total_recorded: int = 0
    storage_backend: str = "memory"
