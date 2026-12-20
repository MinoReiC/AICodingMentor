
from dataclasses import dataclass


@dataclass(frozen=True)
class SourcePosition:
    """A zero-based position inside the provided source code."""

    row: int
    column: int


class LocationMapper:
    """
    Convert Tree-sitter byte positions into source-code locations.

    Tree-sitter columns are UTF-8 byte offsets, while editor-facing
    columns are usually character offsets.

    line_offset is the original one-based line number of source row 0.
    """

    def __init__(self, source: bytes, line_offset: int = 1) -> None:
        if line_offset < 1:
            raise ValueError("line_offset must be >= 1")

        self._source = source
        self._lines = source.splitlines()
        self._line_offset = line_offset

    def to_source_position(
        self,
        row: int,
        byte_column: int,
    ) -> SourcePosition:
        """Convert a Tree-sitter row and byte column to character position."""

        if row < 0:
            raise ValueError("row must be >= 0")

        if byte_column < 0:
            raise ValueError("byte_column must be >= 0")

        if row >= len(self._lines):
            return SourcePosition(
                row=row + self._line_offset - 1,
                column=byte_column,
            )

        line = self._lines[row]
        safe_byte_column = min(byte_column, len(line))

        prefix = line[:safe_byte_column]
        character_column = len(
            prefix.decode("utf-8", errors="replace")
        )

        return SourcePosition(
            row=row + self._line_offset - 1,
            column=character_column,
        )

    def to_code_location(
        self,
        start_point: tuple,
        end_point: tuple,
        relative_path: str | None = None,
    ):
        """Create a normalized CodeLocation from Tree-sitter points."""

        from ai_engine.schemas.code_analysis import CodeLocation

        start = self.to_source_position(
            row=start_point.row if hasattr(start_point, "row") else start_point[0],
            byte_column=(
                start_point.column
                if hasattr(start_point, "column")
                else start_point[1]
            ),
        )

        end = self.to_source_position(
            row=end_point.row if hasattr(end_point, "row") else end_point[0],
            byte_column=(
                end_point.column
                if hasattr(end_point, "column")
                else end_point[1]
            ),
        )

        return CodeLocation(
            relative_path=relative_path,
            start_line=start.row + 1,
            start_column=start.column,
            end_line=end.row + 1,
            end_column=end.column,
        )

