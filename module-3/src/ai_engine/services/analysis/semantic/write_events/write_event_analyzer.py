
from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from ai_engine.schemas.code_analysis import CodeSymbol
from ai_engine.services.analysis.semantic.scope_analyzer import (
    ScopeAnalyzer,
)
from ai_engine.services.analysis.semantic.write_event import (
    WriteEvent,
    WriteEventAnalysisResult,
)


class WriteEventAnalyzer:
    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    def __init__(self) -> None:
        self.scope_analyzer = ScopeAnalyzer()

    def analyze(
        self,
        events: Iterable[WriteEvent],
        language: str,
        symbols: Iterable[CodeSymbol] | None = None,
    ) -> WriteEventAnalysisResult:
        normalized_language = language.strip().lower()

        if normalized_language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        event_items = list(events)
        symbol_items = list(symbols or [])

        # Build lexical scope tree.
        self.scope_analyzer.build(symbol_items)

        # Resolve scope for events that do not already
        # have an explicitly assigned scope.
        scoped_events = []

        for event in event_items:
            if event.scope_id == "global":
                resolved_scope = (
                    self.scope_analyzer.resolve_scope_at(
                        event.location
                    )
                )

                event = replace(
                    event,
                    scope_id=resolved_scope.scope_id,
                )

            scoped_events.append(event)

        ordered_events = sorted(
            scoped_events,
            key=lambda event: (
                event.location.relative_path or "",
                event.location.start_line,
                event.location.start_column,
                event.name,
            ),
        )

        # Track declarations independently for each file and scope.
        declared_names: set[tuple[str, str, str]] = set()
        analyzed_events: list[WriteEvent] = []

        for event in ordered_events:
            file_path = event.location.relative_path or ""

            key = (
                file_path,
                event.scope_id,
                event.name,
            )

            normalized_event = event

            if event.event_type == "declaration":
                declared_names.add(key)

            elif (
                normalized_language == "python"
                and event.event_type == "assignment"
            ):
                if key not in declared_names:
                    normalized_event = replace(
                        event,
                        event_type="declaration",
                    )
                    declared_names.add(key)

            analyzed_events.append(normalized_event)

        return WriteEventAnalysisResult(
            events=analyzed_events
        )
