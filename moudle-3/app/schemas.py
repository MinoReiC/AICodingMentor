"""Contract 2 JSON models for the internal API."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StrictBool, StringConstraints, model_validator

RequestId = Annotated[
    str,
    Field(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89aAbB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"),
]
LineNumber = Annotated[int, Field(ge=1, strict=True)]
HintLevel = Literal["Level 1", "Level 2", "Level 3"]
AnalysisMode = Literal["STANDARD", "BUSINESS_DOCS"]
ConfidenceLevel = Literal["LOW", "MEDIUM", "HIGH"]
ValidationStatus = Literal["passed", "partial", "failed"]
CheckStatus = Literal["passed", "failed", "skipped", "warning"]


class ParsedError(BaseModel):
    error_category: str | None = None
    error_type: str | None = None
    error_message: str | None = None
    error_line: LineNumber | None = None


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    hint_level: HintLevel | None = None


class DiagnoseRequest(BaseModel):
    request_id: RequestId
    session_id: RequestId
    hint_level: HintLevel
    user_id: str | None = None
    use_user_docs: StrictBool = True
    analysis_mode: AnalysisMode = "STANDARD"
    selected_document_ids: list[str] = Field(default_factory=list)
    user_doc_names: list[str] = Field(default_factory=list)
    message: Annotated[str, StringConstraints(strip_whitespace=True)]
    code_snippet: str | None = None
    relative_path: str | None = None
    scope_mode: Literal["SELECTION", "ACTIVE_FILE"] = "ACTIVE_FILE"
    line_offset: LineNumber | None = None
    language: str | None = "plaintext"
    parsed_error: ParsedError | None = None
    raw_diagnostics: list[dict] = Field(default_factory=list)
    terminal_log: str | None = None
    conversation_history: list[HistoryMessage] = Field(default_factory=list)
    cursor_line: LineNumber | None = None
    execution_trace: dict | None = None
    debug_runtime_state: dict[str, Any] | None = None
    user_hypothesis: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500)] | None = None
    recurring_mistakes: list[str] = Field(default_factory=list, max_length=10)


class Reference(BaseModel):
    title: str
    source: str
    programming_language: str
    snippet: str
    document_id: str | None = None
    page: int | None = Field(default=None, ge=1)
    relevance: float | None = Field(default=None, ge=0, le=1)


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


class ErrorDetails(BaseModel):
    code: str
    message: str


class DiagnoseResponse(BaseModel):
    request_id: RequestId
    session_id: RequestId
    hint_level: HintLevel
    status: Literal["success"] = "success"
    level: HintLevel
    answer: Annotated[str, Field(min_length=1)]
    suggested_code: str | None
    references: list[Reference]
    confidence: ConfidenceReport
    validation: ValidationReport
    error_category: str | None = None
    hypothesis_feedback: str | None = None
    agent_trace: dict[str, Any] | None = None
    error: None = None

    @model_validator(mode="after")
    def protect_lower_levels(self):
        if self.level != "Level 3" and self.suggested_code is not None:
            raise ValueError("suggested_code phải là null ở Level 1–2.")
        if self.level != self.hint_level:
            raise ValueError("level phải khớp với hint_level trong request.")
        return self


class ErrorResponse(BaseModel):
    request_id: RequestId | None
    session_id: RequestId | None = None
    hint_level: HintLevel | None = None
    status: Literal["error"] = "error"
    level: HintLevel | None = None
    answer: None = None
    suggested_code: None = None
    references: list[Reference] = Field(default_factory=list)
    confidence: ConfidenceReport | None = None
    validation: ValidationReport | None = None
    error: ErrorDetails
