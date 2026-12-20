
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ai_engine.schemas.code_analysis import CodeLocation


class LoopType(str, Enum):
    FOR = "for"
    WHILE = "while"
    DO_WHILE = "do_while"
    FOR_EACH = "for_each"


class LoopControlType(str, Enum):
    BREAK = "break"
    CONTINUE = "continue"


@dataclass
class LoopStructure:
    loop_type: LoopType
    location: CodeLocation
    condition: Optional[str] = None
    parent_id: Optional[str] = None
    loop_id: Optional[str] = None


@dataclass
class LoopControlStatement:
    control_type: LoopControlType
    location: CodeLocation
    parent_loop_id: Optional[str] = None


@dataclass
class LoopStructureAnalysisResult:
    loops: list[LoopStructure] = field(default_factory=list)
    control_statements: list[LoopControlStatement] = field(
        default_factory=list
    )

    @property
    def loop_count(self) -> int:
        return len(self.loops)

    @property
    def for_count(self) -> int:
        return sum(
            loop.loop_type == LoopType.FOR
            for loop in self.loops
        )

    @property
    def while_count(self) -> int:
        return sum(
            loop.loop_type == LoopType.WHILE
            for loop in self.loops
        )

    @property
    def do_while_count(self) -> int:
        return sum(
            loop.loop_type == LoopType.DO_WHILE
            for loop in self.loops
        )

    @property
    def for_each_count(self) -> int:
        return sum(
            loop.loop_type == LoopType.FOR_EACH
            for loop in self.loops
        )

    @property
    def break_count(self) -> int:
        return sum(
            statement.control_type == LoopControlType.BREAK
            for statement in self.control_statements
        )

    @property
    def continue_count(self) -> int:
        return sum(
            statement.control_type == LoopControlType.CONTINUE
            for statement in self.control_statements
        )
