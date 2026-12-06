"""Contract 2 JSON models for the internal API."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, StringConstraints, model_validator

RequestId = Annotated[
    str,
    Field(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89aAbB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"),
]
LineNumber = Annotated[int, Field(ge=1, strict=True)]
HintLevel = Literal["Level 1", "Level 2", "Level 3"]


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
    message: Annotated[str, StringConstraints(strip_whitespace=True)]
    code_snippet: str | None = None
    relative_path: str | None = None
    line_offset: LineNumber | None = None
    language: str | None = "plaintext"
    parsed_error: ParsedError | None = None
    raw_diagnostics: list[dict] = Field(default_factory=list)
    terminal_log: str | None = None
    conversation_history: list[HistoryMessage] = Field(default_factory=list)
    execution_trace: dict | None = None


class Reference(BaseModel):
    title: str
    source: str
    programming_language: str
    snippet: str


class DiagnoseResponse(BaseModel):
    level: HintLevel
    answer: Annotated[str, Field(min_length=1)]
    suggested_code: str | None
    references: list[Reference]

    @model_validator(mode="after")
    def protect_lower_levels(self):
        if self.level != "Level 3" and self.suggested_code is not None:
            raise ValueError("suggested_code phải là null ở Level 1–2.")
        return self


class ErrorDetails(BaseModel):
    code: Literal["INVALID_PAYLOAD", "AI_ENGINE_UNAVAILABLE", "AI_TIMEOUT"]
    message: str


class ErrorResponse(BaseModel):
    request_id: RequestId | None
    error: ErrorDetails
