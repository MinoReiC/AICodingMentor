
from dataclasses import dataclass
import re
from typing import Iterable


@dataclass(frozen=True)
class DeduplicationResult:
    """Result and statistics of syntax diagnostic deduplication."""

    diagnostics: tuple
    original_count: int
    remaining_count: int
    removed_count: int

    @property
    def removal_ratio(self) -> float:
        if self.original_count == 0:
            return 0.0

        return self.removed_count / self.original_count


class SyntaxErrorDeduplicator:
    """
    Remove duplicate syntax diagnostics conservatively.

    Two diagnostics are considered duplicates only when they have:
    - The same diagnostic code.
    - The same source location.
    - The same normalized message.

    Diagnostics at nearby but different locations are preserved.
    Diagnostics with different messages are also preserved.
    """

    def deduplicate(
        self,
        diagnostics: Iterable,
    ) -> DeduplicationResult:

        items = list(diagnostics)

        unique = []
        seen = {}

        for diagnostic in items:
            signature = self._build_signature(diagnostic)

            if signature not in seen:
                seen[signature] = len(unique)
                unique.append(diagnostic)
                continue

            existing_index = seen[signature]
            existing = unique[existing_index]

            # Keep the diagnostic with more informative content.
            if self._information_score(diagnostic) > self._information_score(existing):
                unique[existing_index] = diagnostic

        return DeduplicationResult(
            diagnostics=tuple(unique),
            original_count=len(items),
            remaining_count=len(unique),
            removed_count=len(items) - len(unique),
        )

    def _build_signature(self, diagnostic) -> tuple:
        code = getattr(diagnostic, "code", None)
        message = self._normalize_message(
            getattr(diagnostic, "message", "")
        )

        location = getattr(diagnostic, "location", None)

        if location is None:
            location_signature = None
        else:
            location_signature = (
                getattr(location, "relative_path", None),
                getattr(location, "start_line", None),
                getattr(location, "start_column", None),
                getattr(location, "end_line", None),
                getattr(location, "end_column", None),
            )

        return (
            code,
            location_signature,
            message,
        )

    @staticmethod
    def _normalize_message(message) -> str:
        if message is None:
            return ""

        normalized = str(message).strip().lower()

        # Collapse repeated whitespace without changing the
        # actual words or punctuation in the diagnostic.
        normalized = re.sub(r"\s+", " ", normalized)

        return normalized

    @staticmethod
    def _information_score(diagnostic) -> int:
        """
        Estimate how informative a diagnostic is.

        The original diagnostic object is preserved. This score
        only decides which duplicate object to keep.
        """

        score = 0

        message = getattr(diagnostic, "message", None)
        code = getattr(diagnostic, "code", None)
        location = getattr(diagnostic, "location", None)

        if message:
            score += len(str(message))

        if code:
            score += 20

        if location is not None:
            score += 20

            if getattr(location, "start_line", None) is not None:
                score += 5

            if getattr(location, "start_column", None) is not None:
                score += 5

        return score
