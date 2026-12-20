
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ai_engine.schemas.code_analysis import CodeLocation


class ConditionType(str, Enum):
    COMPARISON = "comparison"
    LOGICAL = "logical"
    UNARY = "unary"
    BOOLEAN_LITERAL = "boolean_literal"
    OTHER = "other"


@dataclass
class ConditionExpression:
    condition_type: ConditionType
    location: CodeLocation

    expression: Optional[str] = None
    operator: Optional[str] = None
    operands: list[str] = field(default_factory=list)

    parent_id: Optional[str] = None
    condition_id: Optional[str] = None

    is_constant: bool = False
    constant_value: Optional[bool] = None


@dataclass
class ConditionAnalysisResult:
    conditions: list[ConditionExpression] = field(
        default_factory=list
    )

    @property
    def condition_count(self) -> int:
        return len(self.conditions)

    @property
    def comparison_count(self) -> int:
        return sum(
            item.condition_type == ConditionType.COMPARISON
            for item in self.conditions
        )

    @property
    def logical_count(self) -> int:
        return sum(
            item.condition_type == ConditionType.LOGICAL
            for item in self.conditions
        )

    @property
    def unary_count(self) -> int:
        return sum(
            item.condition_type == ConditionType.UNARY
            for item in self.conditions
        )

    @property
    def boolean_literal_count(self) -> int:
        return sum(
            item.condition_type == ConditionType.BOOLEAN_LITERAL
            for item in self.conditions
        )

    @property
    def constant_count(self) -> int:
        return sum(
            item.is_constant
            for item in self.conditions
        )
