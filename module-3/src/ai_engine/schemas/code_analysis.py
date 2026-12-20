
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


SupportedLanguage = Literal[
    "python",
    "java",
    "cpp",
    "javascript",
]

AnalysisStatus = Literal[
    "success",
    "partial",
    "unsupported",
    "failed",
]

SymbolKind = Literal[
    "class",
    "function",
    "method",
    "variable",
    "parameter",
    "property",
]

DiagnosticSeverity = Literal[
    "error",
    "warning",
    "info",
]


class CodeLocation(BaseModel):
    """Location of a code element inside a source file."""

    model_config = ConfigDict(extra="forbid")

    relative_path: str | None = None
    start_line: int = Field(ge=1)
    start_column: int = Field(default=0, ge=0)
    end_line: int = Field(ge=1)
    end_column: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_line_range(self):
        if self.end_line < self.start_line:
            raise ValueError(
                "end_line must be greater than or equal to start_line"
            )
        return self


class CodeSymbol(BaseModel):
    """A class, function, method, variable, or other code symbol."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    kind: SymbolKind
    qualified_name: str | None = None
    parent_symbol: str | None = None
    signature: str | None = None
    location: CodeLocation


class ImportReference(BaseModel):
    """An import or module dependency found in source code."""

    model_config = ConfigDict(extra="forbid")

    module: str = Field(min_length=1)
    imported_names: list[str] = Field(default_factory=list)
    alias: str | None = None
    is_relative: bool = False
    location: CodeLocation


class CodeDiagnostic(BaseModel):
    """A syntax or static-analysis diagnostic."""

    model_config = ConfigDict(extra="forbid")

    code: str | None = None
    message: str = Field(min_length=1)
    severity: DiagnosticSeverity
    location: CodeLocation | None = None
    source: Literal["parser", "static_analysis", "editor"]


class CodeFileAnalysis(BaseModel):
    """Normalized analysis result for one source file."""

    model_config = ConfigDict(extra="forbid")

    language: SupportedLanguage
    relative_path: str | None = None
    status: AnalysisStatus

    symbols: list[CodeSymbol] = Field(default_factory=list)
    imports: list[ImportReference] = Field(default_factory=list)
    diagnostics: list[CodeDiagnostic] = Field(default_factory=list)

    summary: str = ""
    analysis_limitations: list[str] = Field(default_factory=list)
