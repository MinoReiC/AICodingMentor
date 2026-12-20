
from __future__ import annotations

from ai_engine.services.analysis.logic.loop_structure import (
    LoopControlType,
    LoopStructureAnalysisResult,
)

from .loop_behavior import (
    LoopBehavior,
    LoopBehaviorAnalysisResult,
    LoopBehaviorSeverity,
    LoopBehaviorType,
)


class LoopBehaviorAnalyzer:
    """
    Analyze basic loop behavior using previously extracted
    loop structures and loop control statements.

    This analyzer uses conservative, literal-based checks.
    It does not perform full control-flow or data-flow analysis.
    """

    TRUE_VALUES = {
        "true",
        "True",
    }

    FALSE_VALUES = {
        "false",
        "False",
    }

    def analyze(
        self,
        loop_analysis: LoopStructureAnalysisResult,
    ) -> LoopBehaviorAnalysisResult:

        behaviors: list[LoopBehavior] = []

        break_loop_ids = {
            statement.parent_loop_id
            for statement in loop_analysis.control_statements
            if statement.control_type == LoopControlType.BREAK
            and statement.parent_loop_id is not None
        }

        for loop in loop_analysis.loops:
            condition = self._normalize_condition(loop.condition)

            if condition is None:
                continue

            if condition in self.TRUE_VALUES:
                behaviors.append(
                    LoopBehavior(
                        behavior_type=LoopBehaviorType.CONSTANT_TRUE,
                        severity=LoopBehaviorSeverity.INFO,
                        location=loop.location,
                        loop_id=loop.loop_id,
                        condition=loop.condition,
                        message="Loop condition is always true.",
                        evidence=loop.condition,
                    )
                )

                if loop.loop_id in break_loop_ids:
                    behaviors.append(
                        LoopBehavior(
                            behavior_type=LoopBehaviorType.HAS_EXIT,
                            severity=LoopBehaviorSeverity.INFO,
                            location=loop.location,
                            loop_id=loop.loop_id,
                            condition=loop.condition,
                            message="A break statement may exit this loop.",
                            evidence="break statement detected",
                        )
                    )
                else:
                    behaviors.append(
                        LoopBehavior(
                            behavior_type=LoopBehaviorType.POSSIBLY_INFINITE,
                            severity=LoopBehaviorSeverity.WARNING,
                            location=loop.location,
                            loop_id=loop.loop_id,
                            condition=loop.condition,
                            message=(
                                "Loop condition is always true and "
                                "no associated break statement was found."
                            ),
                            evidence=loop.condition,
                        )
                    )

            elif condition in self.FALSE_VALUES:
                behaviors.append(
                    LoopBehavior(
                        behavior_type=LoopBehaviorType.CONSTANT_FALSE,
                        severity=LoopBehaviorSeverity.WARNING,
                        location=loop.location,
                        loop_id=loop.loop_id,
                        condition=loop.condition,
                        message="Loop condition is always false.",
                        evidence=loop.condition,
                    )
                )

        return LoopBehaviorAnalysisResult(
            behaviors=sorted(
                behaviors,
                key=lambda item: (
                    item.location.start_line,
                    item.location.start_column,
                ),
            )
        )

    @staticmethod
    def _normalize_condition(
        condition: str | None,
    ) -> str | None:

        if condition is None:
            return None

        normalized = condition.strip()

        while (
            normalized.startswith("(")
            and normalized.endswith(")")
        ):
            normalized = normalized[1:-1].strip()

        return normalized or None
