
from dataclasses import dataclass


@dataclass(frozen=True)
class ContextLine:
    """One source line included in an error context."""

    line_number: int
    content: str
    is_error_line: bool
    error_column: int | None = None


@dataclass(frozen=True)
class ErrorContext:
    """Source-code context surrounding a diagnostic."""

    relative_path: str | None
    error_line: int
    error_column: int
    lines: tuple[ContextLine, ...]
    before_lines: int
    after_lines: int

    @property
    def error_content(self) -> str:
        for line in self.lines:
            if line.is_error_line:
                return line.content
        return ""

    @property
    def formatted(self) -> str:
        """Render context with line numbers and an error marker."""

        rendered = []

        for line in self.lines:
            marker = ">" if line.is_error_line else " "
            rendered.append(
                f"{marker} {line.line_number:4} | {line.content}"
            )

            if line.is_error_line and line.error_column is not None:
                prefix = " " * (8 + line.error_column)
                rendered.append(f"{prefix}^")

        return "\n".join(rendered)


class ErrorContextAnalyzer:
    """
    Extract source lines around a diagnostic location.

    The analyzer does not classify or fix errors.
    It only collects nearby source evidence.

    Line numbers in the result are one-based source line numbers.
    Columns are zero-based character offsets.
    """

    def analyze(
        self,
        source: str,
        diagnostic,
        context_lines: int = 3,
        line_offset: int = 1,
    ) -> ErrorContext:

        if context_lines < 0:
            raise ValueError(
                "context_lines must be >= 0"
            )

        if line_offset < 1:
            raise ValueError(
                "line_offset must be >= 1"
            )

        location = getattr(diagnostic, "location", None)

        if location is None:
            raise ValueError(
                "Diagnostic must contain a location."
            )

        error_line = getattr(location, "start_line", None)
        error_column = getattr(location, "start_column", None)

        if error_line is None or error_column is None:
            raise ValueError(
                "Diagnostic location must contain start_line "
                "and start_column."
            )

        if error_line < line_offset:
            raise ValueError(
                "Diagnostic line is before the source line offset."
            )

        if error_column < 0:
            raise ValueError(
                "Diagnostic column must be >= 0."
            )

        source_lines = source.splitlines()

        if not source_lines:
            raise ValueError(
                "Cannot analyze context from empty source."
            )

        # Convert the original one-based line number into
        # a zero-based index inside the supplied source snippet.
        error_index = error_line - line_offset

        if error_index >= len(source_lines):
            raise ValueError(
                "Diagnostic line is outside the supplied source."
            )

        start_index = max(
            0,
            error_index - context_lines,
        )

        end_index = min(
            len(source_lines),
            error_index + context_lines + 1,
        )

        result_lines = []

        for index in range(start_index, end_index):
            is_error_line = index == error_index

            result_lines.append(
                ContextLine(
                    line_number=index + line_offset,
                    content=source_lines[index],
                    is_error_line=is_error_line,
                    error_column=(
                        error_column if is_error_line else None
                    ),
                )
            )

        return ErrorContext(
            relative_path=getattr(
                location,
                "relative_path",
                None,
            ),
            error_line=error_line,
            error_column=error_column,
            lines=tuple(result_lines),
            before_lines=error_index - start_index,
            after_lines=end_index - error_index - 1,
        )
