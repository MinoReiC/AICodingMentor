from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .diagnosis_models import DiagnosisProposal, TargetRange
from .models import Line

Level = Literal["Level 1", "Level 2", "Level 3"]
Confidence = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class AiProposal(DiagnosisProposal):
    answer: Annotated[str, Field(max_length=8_000, pattern=r"\S")]
    suggested_code: Annotated[str, Field(max_length=24_000, pattern=r"\S")] | None


class ErrorLocation(BaseModel):
    relative_path: str
    line: Line


class ApiFinding(BaseModel):
    error_type: Literal["SYNTAX_ERROR", "RUNTIME_ERROR", "LOGIC_ERROR", "UNKNOWN"]
    error_code: str | None
    error_location: ErrorLocation | None
    root_cause: str | None
    finding_status: Literal["CORROBORATED", "SUSPECTED", "INSUFFICIENT_CONTEXT"]
    confidence: Confidence
    evidence: list[str]


class Reference(BaseModel):
    title: str
    source: str
    programming_language: str


class ApiValidation(BaseModel):
    status: Literal["passed", "failed"]
    retries: Annotated[int, Field(ge=0, le=2)]


class ApiError(BaseModel):
    code: Literal["GUARDRAIL_VIOLATION", "LLM_TIMEOUT", "LLM_UNAVAILABLE"]
    message: str


class AiResponse(BaseModel):
    request_id: str
    hint_level: Level
    status: Literal["success", "error"]
    answer: str | None
    suggested_code: str | None = None
    findings: list[ApiFinding] = Field(default_factory=list)
    target_range: TargetRange | None = None
    required_context: list[str] = Field(default_factory=list)
    analysis_limitations: list[str] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    validation: ApiValidation
    error: ApiError | None = None
