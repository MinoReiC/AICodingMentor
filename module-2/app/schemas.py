import re
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, Field, field_validator, model_validator

SelectedLevel = Literal["BASIC_HINT", "DETAILED_EXPLANATION", "SOLUTION"]
HintLevel = Literal["Level 1", "Level 2", "Level 3"]
ContextMode = Literal["FILE", "FILES", "PROJECT"]

_SAFE_DIAGNOSTIC_COMMAND = re.compile(
    r"^(?:"
    r"uv run (?:pytest|python -m pytest)|"
    r"python -m pytest|pytest|"
    r"npm (?:test|run (?:test|build|typecheck|lint))|"
    r"pnpm (?:test|run (?:test|build|typecheck|lint))|"
    r"yarn (?:test|run (?:test|build|typecheck|lint))|"
    r"npx tsc --noEmit|git (?:diff --check|status --short)|"
    r"go test|cargo test|dotnet test|mvn test|gradle test"
    r")(?: [A-Za-z0-9_./:=,+-]+)*$"
)


def is_safe_diagnostic_command(command: str) -> bool:
    return (
        len(command.strip()) <= 240
        and _SAFE_DIAGNOSTIC_COMMAND.fullmatch(command.strip()) is not None
    )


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


class ProjectFileContext(BaseModel):
    relative_path: str = Field(min_length=1, max_length=260)
    content: str = Field(max_length=8192)
    diagnostics: list[DiagnosticItem] = Field(default_factory=list, max_length=10)

    @field_validator("relative_path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        segments = normalized.split("/")
        basename = segments[-1].lower()
        extension = f".{basename.rsplit('.', 1)[-1]}" if "." in basename else ""
        sensitive_names = (
            ".env",
            "secret",
            "credential",
            "token",
            "private",
        )
        sensitive_extensions = {".pem", ".key", ".p12", ".pfx", ".keystore"}
        if (
            normalized.startswith("/")
            or (len(normalized) > 1 and normalized[1] == ":")
            or any(segment in {".", ".."} for segment in segments)
            or any(
                part.lower() in {".git", "node_modules", "vendor", ".venv", "venv"}
                for part in segments
            )
            or any(
                term in segment.lower()
                for segment in segments
                for term in sensitive_names
            )
            or extension in sensitive_extensions
        ):
            raise ValueError("Project context path is not allowed.")
        return normalized

    @field_validator("content")
    @classmethod
    def validate_content_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 8192:
            raise ValueError("Each project context file must be at most 8 KB.")
        return value


def validate_workspace_paths(paths: list[str]) -> list[str]:
    for path in paths:
        normalized = path.replace("\\", "/")
        segments = normalized.split("/")
        if (
            not normalized
            or normalized.startswith("/")
            or (len(normalized) > 1 and normalized[1] == ":")
            or any(segment in {".", ".."} for segment in segments)
            or any(
                segment.lower()
                in {".git", "node_modules", "vendor", ".venv", "venv"}
                for segment in segments
            )
            or any(
                term in segment.lower()
                for segment in segments
                for term in (".env", "secret", "credential", "token", "private")
            )
        ):
            raise ValueError("Workspace map contains a disallowed path.")
    return [path.replace("\\", "/") for path in paths]


class DebugAnalyzeRequest(BaseModel):
    request_id: UUID | None = None
    session_id: UUID | None = None
    message: str = Field(default="", max_length=4000)
    code: str = Field(default="", max_length=50000)
    language: str | None = "plaintext"
    selected_level: SelectedLevel = "BASIC_HINT"
    diagnostics: list[DiagnosticItem] = Field(default_factory=list)
    terminal_log: str | None = None
    terminal_round: int = Field(default=0, ge=0, le=2)
    file_context: FileContext | None = None
    project_files: list[ProjectFileContext] = Field(
        default_factory=list, max_length=6
    )
    context_mode: ContextMode = "FILE"
    workspace_files: list[str] = Field(default_factory=list, max_length=80)
    use_user_docs: bool = True

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, v: Any) -> str:
        if v is None or not str(v).strip():
            return "plaintext"
        return str(v).strip().lower()

    @field_validator("workspace_files")
    @classmethod
    def validate_workspace_file_paths(cls, paths: list[str]) -> list[str]:
        return validate_workspace_paths(paths)

    @model_validator(mode="after")
    def validate_code_or_message(self) -> "DebugAnalyzeRequest":
        if not self.code.strip() and not self.message.strip():
            raise ValueError("Trường 'code' và 'message' không được đồng thời rỗng.")
        total_bytes = sum(
            len(project_file.content.encode("utf-8"))
            for project_file in self.project_files
        )
        if total_bytes > 12 * 1024:
            raise ValueError("Total project context must be at most 12 KB.")
        if len(self.code.encode("utf-8")) + total_bytes > 12 * 1024:
            raise ValueError("Combined code context must be at most 12 KB.")
        if sum(len(path.encode("utf-8")) + 1 for path in self.workspace_files) > 4 * 1024:
            raise ValueError("Project structure context must be at most 4 KB.")
        if self.context_mode != "PROJECT" and self.workspace_files:
            raise ValueError("workspace_files requires context_mode=PROJECT.")
        return self


class ReferenceItem(BaseModel):
    title: str
    source: str
    programming_language: str
    snippet: str = ""


class ErrorDetail(BaseModel):
    code: str
    message: str


class FindingLocation(BaseModel):
    relative_path: str | None = None
    line: int | None = Field(default=None, ge=1)


class SuggestedCodeTargetRange(BaseModel):
    relative_path: str = Field(min_length=1, max_length=260)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_line_order(self) -> "SuggestedCodeTargetRange":
        if self.end_line < self.start_line:
            raise ValueError("Target range end_line must not precede start_line.")
        return self


class AnalysisFinding(BaseModel):
    category: Literal[
        "SYNTAX",
        "TYPE",
        "NAME_RESOLUTION",
        "RUNTIME",
        "LOGIC",
        "BUSINESS_RULE",
        "ENVIRONMENT_DEPENDENCY",
        "UNKNOWN",
    ] = "UNKNOWN"
    error_type: str
    error_code: str | None = None
    error_location: FindingLocation | None = None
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


class AIResponseValidation(BaseModel):
    status: Literal["passed", "failed"]
    retries: int = Field(default=0, ge=0)


class DebugAnalyzeResponse(BaseModel):
    request_id: str
    session_id: str
    status: Literal[
        "success",
        "need_more_context",
        "need_terminal",
        "error",
    ] = "success"
    level: SelectedLevel
    answer: str
    suggested_code: str | None = None
    target_range: SuggestedCodeTargetRange | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    analysis_limitations: list[str] = Field(default_factory=list)
    validation: AIResponseValidation | None = None
    findings: list[AnalysisFinding] = Field(default_factory=list)
    references: list[ReferenceItem] = Field(default_factory=list)
    required_context: list[str] = Field(default_factory=list, max_length=3)
    terminal_command: str | None = Field(default=None, max_length=240)
    error: ErrorDetail | None = None

    @model_validator(mode="after")
    def validate_terminal_command(self) -> "DebugAnalyzeResponse":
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
    terminal_round: int = Field(default=0, ge=0, le=2)
    project_files: list[ProjectFileContext] = Field(
        default_factory=list, max_length=6
    )
    context_mode: ContextMode = "FILE"
    workspace_files: list[str] = Field(default_factory=list, max_length=80)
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
