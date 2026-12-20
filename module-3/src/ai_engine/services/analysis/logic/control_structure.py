
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ai_engine.schemas.code_analysis import CodeLocation


class ControlStructureType(str, Enum):
    """Supported control structure types."""

    IF = "if"
    ELIF = "elif"
    ELSE = "else"
    SWITCH = "switch"
    CASE = "case"


@dataclass(frozen=True)
class ControlStructure:
    """
    Represents a control structure extracted from a Tree-sitter AST.
    """

    structure_type: ControlStructureType

    location: CodeLocation

    condition: str | None = None

    parent_id: str | None = None

    structure_id: str | None = None


@dataclass
class ControlStructureAnalysisResult:
    """
    Result of control structure analysis.
    """

    structures: list[ControlStructure] = field(
        default_factory=list
    )

    @property
    def structure_count(self) -> int:
        return len(self.structures)

    @property
    def if_count(self) -> int:
        return sum(
            structure.structure_type == ControlStructureType.IF
            for structure in self.structures
        )

    @property
    def elif_count(self) -> int:
        return sum(
            structure.structure_type == ControlStructureType.ELIF
            for structure in self.structures
        )

    @property
    def else_count(self) -> int:
        return sum(
            structure.structure_type == ControlStructureType.ELSE
            for structure in self.structures
        )

    @property
    def switch_count(self) -> int:
        return sum(
            structure.structure_type == ControlStructureType.SWITCH
            for structure in self.structures
        )

    @property
    def case_count(self) -> int:
        return sum(
            structure.structure_type == ControlStructureType.CASE
            for structure in self.structures
        )
