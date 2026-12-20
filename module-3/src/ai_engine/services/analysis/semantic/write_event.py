
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ai_engine.schemas.code_analysis import CodeLocation


WriteEventType = Literal[
    "declaration",
    "assignment",
    "update",
]


@dataclass(frozen=True)
class WriteEvent:
    """
    Represents a variable write operation extracted from an AST.
    """

    name: str

    event_type: WriteEventType

    location: CodeLocation

    operator: str | None = None

    scope_id: str = "global"


@dataclass
class WriteEventAnalysisResult:
    events: list[WriteEvent]

    @property
    def declaration_count(self) -> int:
        return sum(
            event.event_type == "declaration"
            for event in self.events
        )

    @property
    def assignment_count(self) -> int:
        return sum(
            event.event_type == "assignment"
            for event in self.events
        )

    @property
    def update_count(self) -> int:
        return sum(
            event.event_type == "update"
            for event in self.events
        )

    @property
    def event_count(self) -> int:
        return len(self.events)
