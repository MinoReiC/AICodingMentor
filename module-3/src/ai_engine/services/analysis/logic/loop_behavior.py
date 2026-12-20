
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ai_engine.schemas.code_analysis import CodeLocation


class LoopBehaviorType(str, Enum):
    CONSTANT_TRUE = "constant_true"
    CONSTANT_FALSE = "constant_false"
    POSSIBLY_INFINITE = "possibly_infinite"
    UNREACHABLE = "unreachable"
    HAS_EXIT = "has_exit"


class LoopBehaviorSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass
class LoopBehavior:
    behavior_type: LoopBehaviorType
    severity: LoopBehaviorSeverity
    location: CodeLocation

    loop_id: Optional[str] = None
    condition: Optional[str] = None
    message: Optional[str] = None
    evidence: Optional[str] = None


@dataclass
class LoopBehaviorAnalysisResult:
    behaviors: list[LoopBehavior] = field(default_factory=list)

    @property
    def behavior_count(self) -> int:
        return len(self.behaviors)

    @property
    def constant_true_count(self) -> int:
        return sum(
            item.behavior_type == LoopBehaviorType.CONSTANT_TRUE
            for item in self.behaviors
        )

    @property
    def constant_false_count(self) -> int:
        return sum(
            item.behavior_type == LoopBehaviorType.CONSTANT_FALSE
            for item in self.behaviors
        )

    @property
    def possibly_infinite_count(self) -> int:
        return sum(
            item.behavior_type == LoopBehaviorType.POSSIBLY_INFINITE
            for item in self.behaviors
        )

    @property
    def unreachable_count(self) -> int:
        return sum(
            item.behavior_type == LoopBehaviorType.UNREACHABLE
            for item in self.behaviors
        )

    @property
    def has_exit_count(self) -> int:
        return sum(
            item.behavior_type == LoopBehaviorType.HAS_EXIT
            for item in self.behaviors
        )
