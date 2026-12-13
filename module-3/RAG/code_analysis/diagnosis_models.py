from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import Line

Text = Annotated[str, Field(min_length=1, max_length=1_200, pattern=r"\S")]
EvidenceId = Annotated[str, Field(min_length=1, max_length=128)]
Status = Literal["corroborated", "suspected", "insufficient_context"]


class TargetRange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    relative_path: Annotated[str, Field(min_length=1, max_length=1_024)]
    start_line: Line
    end_line: Line

    @model_validator(mode="after")
    def validate_range(self):
        if self.start_line > self.end_line:
            raise ValueError("Invalid target range.")
        return self


class FindingProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    error_type: Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")] | None
    finding_status: Status
    confidence: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    root_cause: Text | None
    evidence: Annotated[list[EvidenceId], Field(max_length=8)]
    target_range: TargetRange | None
    required_context: Annotated[list[Text], Field(max_length=5)]

    @model_validator(mode="after")
    def validate_status(self):
        if self.finding_status == "insufficient_context":
            if self.root_cause is not None or self.confidence >= 0.7 or not self.required_context:
                raise ValueError("Insufficient context requires a low confidence, no root cause, and missing context.")
        elif self.error_type is None or self.root_cause is None or not self.evidence:
            raise ValueError("A diagnosis requires an error type, a root cause, and evidence.")
        if self.finding_status == "corroborated" and (self.confidence < 0.7 or self.target_range is None):
            raise ValueError("Corroborated findings require confidence >= 0.7 and a target range.")
        if self.finding_status == "suspected" and self.confidence >= 0.7:
            raise ValueError("Suspected findings require confidence below 0.7.")
        return self


class DiagnosisProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    findings: Annotated[list[FindingProposal], Field(max_length=5)]


class DiagnosisEvidence(BaseModel):
    id: str
    source: Literal["ast", "runtime", "diagnostic", "rag"]
    summary: str
    relative_path: str | None = None
    line: Line | None = None
    document_title: str | None = None
    document_source: str | None = None


class DiagnosisFinding(BaseModel):
    error_type: str | None
    finding_status: Status
    confidence: float
    root_cause: str | None
    evidence: list[DiagnosisEvidence]
    target_range: TargetRange | None
    required_context: list[str]


class DiagnosisResult(BaseModel):
    request_id: str
    findings: list[DiagnosisFinding]
    analysis_limits: list[str]
    rag_status: Literal["used", "empty", "unavailable"]
    retries: int
