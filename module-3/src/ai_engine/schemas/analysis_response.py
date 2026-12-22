from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from ai_engine.services.terminal_commands import is_safe_diagnostic_command


class ErrorLocation(BaseModel):
    relative_path: str | None = None
    line: int | None = Field(default=None, ge=1)


ErrorCategory = Literal[
    "SYNTAX",
    "TYPE",
    "NAME_RESOLUTION",
    "RUNTIME",
    "LOGIC",
    "BUSINESS_RULE",
    "ENVIRONMENT_DEPENDENCY",
    "UNKNOWN",
]


class Finding(BaseModel):
    category: ErrorCategory = "UNKNOWN"
    error_type: str
    error_code: str | None = None
    error_location: ErrorLocation | None = None
    root_cause: str
    finding_status: Literal[
        "CONFIRMED",
        "SUSPECTED",
        "INSUFFICIENT_EVIDENCE",
        "NO_VIOLATION_OBSERVED",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class TargetRange(BaseModel):
    relative_path: str = Field(min_length=1, max_length=260)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_line_order(self) -> "TargetRange":
        if self.end_line < self.start_line:
            raise ValueError("Target range end_line must not precede start_line.")
        return self


class Reference(BaseModel):
    document_id: str | None = None
    title: str
    source: str
    programming_language: str = "plaintext"
    snippet: str = ""


class Validation(BaseModel):
    status: Literal["passed", "failed"]
    retries: int = Field(ge=0)


class ErrorDetail(BaseModel):
    code: str
    message: str


class AnalysisResponse(BaseModel):
    request_id: UUID
    hint_level: Literal["Level 1", "Level 2", "Level 3"]
    status: Literal[
        "success",
        "need_more_context",
        "need_terminal",
        "error",
    ]
    answer: str
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    suggested_code: str | None = None
    findings: list[Finding] = Field(default_factory=list)
    target_range: TargetRange | None = None
    required_context: list[str] = Field(default_factory=list)
    terminal_command: str | None = Field(default=None, max_length=240)
    analysis_limitations: list[str] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    validation: Validation
    error: ErrorDetail | None = None

    @model_validator(mode="after")
    def validate_suggested_code_by_hint_level(self):
        if self.hint_level in ("Level 1", "Level 2"):
            if self.suggested_code is not None:
                raise ValueError(
                    "suggested_code must be null for Level 1 and Level 2"
                )
        if self.status == "need_terminal":
            if (
                self.terminal_command is None
                or not is_safe_diagnostic_command(self.terminal_command)
            ):
                raise ValueError(
                    "need_terminal requires a safe diagnostic command"
                )
        elif self.terminal_command is not None:
            raise ValueError(
                "terminal_command is only allowed with need_terminal status"
            )
        return self