from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator

MAX_ANALYSIS_BODY_BYTES = 512 * 1024
Line = Annotated[int, Field(strict=True, ge=1, le=10_000_000)]
Identifier = Annotated[str, Field(min_length=1, max_length=256)]


class CodeContext(BaseModel):
    content: Annotated[str, Field(max_length=24_000)]
    relative_path: Annotated[str, Field(min_length=1, max_length=1024)]
    start_line: Line
    end_line: Line

    @model_validator(mode="after")
    def check_line_order(self):
        if self.end_line < self.start_line:
            raise ValueError("end_line must be at least start_line")
        return self


class ParsedError(BaseModel):
    error_type: Annotated[str, Field(min_length=1, max_length=120)]
    message: Annotated[str, Field(max_length=2048)] = ""
    error_line: Line | None = None
    relative_path: Annotated[str, Field(max_length=1024)] | None = None


class AnalysisRequest(BaseModel):
    request_id: Identifier
    session_id: Identifier | None = None
    user_id: Identifier
    project_id: Identifier
    hint_level: Literal["Level 1", "Level 2", "Level 3"]
    language: Literal["python"]
    user_message: Annotated[str, Field(max_length=8000)] = ""
    code_context: CodeContext
    parsed_error: ParsedError | None = None
    raw_diagnostics: Annotated[list[dict[str, Any]], Field(max_length=128)] = Field(default_factory=list)
    terminal_log: Annotated[str, Field(max_length=48_000)] | None = None
    execution_trace: Annotated[str, Field(max_length=48_000)] | dict[str, Any] | None = None
    conversation_history: Annotated[list[dict[str, Any]], Field(max_length=50)] = Field(default_factory=list)


class Evidence(BaseModel):
    id: str
    sources: list[str]
    error_type: str | None = None
    message: str
    path: str | None = None
    line: Line | None = None


class Finding(BaseModel):
    rule: str
    error_type: str
    line: Line
    message: str
    assessment: Literal["static", "possible", "corroborated"]
    evidence_ids: list[str] = Field(default_factory=list)


class Assignment(BaseModel):
    name: str
    line: Line
    inferred_type: str
    integer: int | None = None
    length: int | None = None


class AnalysisResult(BaseModel):
    request_id: str
    relative_path: str
    status: Literal["ok", "partial", "syntax_error"]
    findings: list[Finding]
    evidence: list[Evidence]
    data_flow: list[Assignment]
    analysis_limits: list[str]
