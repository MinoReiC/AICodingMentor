"""Budgeted focus-window packing for long single-file debug requests.

Files up to SMALL_FILE_LINE_LIMIT lines keep sending the full source snippet.
For longer files the LLM receives a deterministic map instead of raw source:
a file outline from static analysis plus budgeted focus windows around
evidence anchors (parsed error, diagnostics, DAP state, static findings,
cursor, symbols mentioned by the user) and the file header.
"""

from __future__ import annotations

import re
from typing import Any

from app.schemas import DiagnoseRequest

SMALL_FILE_LINE_LIMIT = 300
MAX_CONTEXT_LINES = 200
WINDOW_RADIUS = 20
MAX_FUNCTION_SPAN = 80
HEADER_LINES = 25
JOIN_GAP = 8
MAX_OUTLINE_SYMBOLS = 12
MAX_ANCHORS = 12
MAX_MENTIONED_LINES = 6

MENTION_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
LINE_MENTION_RE = re.compile(r"\b(?:dòng|line)\s*(?:thứ|số|#|:)?\s*(\d+)", re.IGNORECASE)


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _resolve_line(item: dict[str, Any], base: int, offset_key: str, snippet_key: str) -> int | None:
    absolute = _as_int(item.get(offset_key))
    if absolute is not None:
        return absolute
    snippet_line = _as_int(item.get(snippet_key))
    if snippet_line is None:
        return None
    return base + snippet_line - 1


def _build_outline(static_analysis: dict[str, Any], base: int, total: int) -> list[dict[str, Any]]:
    outline: list[dict[str, Any]] = []
    max_line = base + total - 1
    for symbol in static_analysis.get("symbols", []) or []:
        if not isinstance(symbol, dict):
            continue
        name = symbol.get("name")
        if not name:
            continue
        start = _resolve_line(symbol, base, "file_line", "snippet_line")
        if start is None or start < base or start > max_line:
            continue
        end = _resolve_line(symbol, base, "end_line", "end_snippet_line") or start
        end = max(start, min(end, max_line))
        outline.append(
            {
                "kind": symbol.get("kind"),
                "name": str(name),
                "start_line": start,
                "end_line": end,
            }
        )
    outline.sort(key=lambda item: (item["start_line"], item["end_line"]))
    return outline


def _collect_anchor_lines(
    request: DiagnoseRequest,
    static_analysis: dict[str, Any],
    outline: list[dict[str, Any]],
    base: int,
    total: int,
) -> list[int]:
    ordered: list[int] = []
    max_line = base + total - 1

    def add(line: Any) -> None:
        value = _as_int(line)
        if value is not None and base <= value <= max_line and value not in ordered:
            ordered.append(value)

    if request.parsed_error and request.parsed_error.error_line:
        add(request.parsed_error.error_line)

    runtime = request.debug_runtime_state if isinstance(request.debug_runtime_state, dict) else {}
    add(runtime.get("line") or runtime.get("paused_line"))
    exception_line = _as_int(runtime.get("exception_line"))
    add(exception_line)

    error_diags: list[dict[str, Any]] = []
    other_diags: list[dict[str, Any]] = []
    for diag in request.raw_diagnostics or []:
        if not isinstance(diag, dict):
            continue
        if str(diag.get("severity") or "Error").strip().lower() == "error":
            error_diags.append(diag)
        else:
            other_diags.append(diag)
    for diag in [*error_diags, *other_diags]:
        add(diag.get("start_line"))
        add(diag.get("line"))

    for err in static_analysis.get("errors", []) or []:
        if isinstance(err, dict):
            add(_resolve_line(err, base, "file_line", "snippet_line"))
    for issue in static_analysis.get("issues", []) or []:
        if isinstance(issue, dict):
            add(_resolve_line(issue, base, "file_line", "snippet_line"))

    add(getattr(request, "cursor_line", None))

    mention_text = " ".join(filter(None, [request.message or "", request.user_hypothesis or ""]))
    mentioned_lines: list[int] = []
    for match in LINE_MENTION_RE.finditer(mention_text):
        value = _as_int(match.group(1))
        if value is not None and value not in mentioned_lines:
            mentioned_lines.append(value)
    for line in mentioned_lines[:MAX_MENTIONED_LINES]:
        add(line)

    symbols_by_name = {item["name"]: item for item in outline}
    for token in MENTION_TOKEN_RE.findall(mention_text):
        symbol = symbols_by_name.get(token)
        if symbol:
            add(symbol["start_line"])
    return ordered


def _find_enclosing_symbol(outline: list[dict[str, Any]], abs_line: int) -> tuple[int, int] | None:
    best: tuple[int, int] | None = None
    best_span: int | None = None
    for symbol in outline:
        start, end = int(symbol["start_line"]), int(symbol["end_line"])
        if start <= abs_line <= end:
            span = end - start + 1
            if span > MAX_FUNCTION_SPAN:
                continue
            if best_span is None or span < best_span:
                best = (start, end)
                best_span = span
    return best


def _select_windows(
    anchor_lines: list[int],
    outline: list[dict[str, Any]],
    base: int,
    total: int,
) -> tuple[list[tuple[int, int]], int, bool]:
    candidates: list[tuple[int, int, int]] = [(0, 0, min(total - 1, HEADER_LINES - 1))]
    for priority, abs_line in enumerate(anchor_lines[:MAX_ANCHORS], start=1):
        rel = abs_line - base
        if rel < 0 or rel >= total:
            continue
        enclosing = _find_enclosing_symbol(outline, abs_line)
        if enclosing:
            start, end = enclosing[0] - base, enclosing[1] - base
        else:
            start, end = max(0, rel - WINDOW_RADIUS), min(total - 1, rel + WINDOW_RADIUS)
        start = max(0, start)
        end = min(total - 1, end)
        if end >= start:
            candidates.append((priority, start, end))

    groups: list[dict[str, int]] = []
    for priority, start, end in sorted(candidates, key=lambda item: (item[1], item[2])):
        if groups and start <= groups[-1]["end"] + 1 + JOIN_GAP:
            groups[-1]["end"] = max(groups[-1]["end"], end)
            groups[-1]["priority"] = min(groups[-1]["priority"], priority)
        else:
            groups.append({"priority": priority, "start": start, "end": end})

    total_available = sum(group["end"] - group["start"] + 1 for group in groups)
    selected: list[tuple[int, int]] = []
    used = 0
    for group in sorted(groups, key=lambda item: (item["priority"], item["start"])):
        span = group["end"] - group["start"] + 1
        remaining = MAX_CONTEXT_LINES - used
        if span <= remaining:
            selected.append((group["start"], group["end"]))
            used += span
        elif remaining > 0 and group["priority"] <= 1:
            selected.append((group["start"], group["start"] + remaining - 1))
            used += remaining
    selected.sort()
    truncated = used < total_available
    return selected, used, truncated


def _select_outline(
    outline: list[dict[str, Any]],
    anchor_lines: list[int],
    limit: int = MAX_OUTLINE_SYMBOLS,
) -> list[dict[str, Any]]:
    if len(outline) <= limit:
        return outline
    relevant: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    for symbol in outline:
        if any(symbol["start_line"] <= line <= symbol["end_line"] for line in anchor_lines):
            relevant.append(symbol)
        else:
            others.append(symbol)
    selected = relevant[:limit]
    remaining = limit - len(selected)
    if remaining > 0:
        selected.extend(others[:remaining])
    selected.sort(key=lambda item: (item["start_line"], item["end_line"]))
    return selected


def build_context_pack(request: DiagnoseRequest, static_analysis: dict[str, Any]) -> dict[str, Any] | None:
    """Return a focus-window context pack for long files, or None for small files."""
    source = request.code_snippet or ""
    lines = source.splitlines()
    total = len(lines)
    if total <= SMALL_FILE_LINE_LIMIT:
        return None
    base = request.line_offset or 1
    outline = _build_outline(static_analysis, base, total)
    anchor_lines = _collect_anchor_lines(request, static_analysis, outline, base, total)
    windows, included, truncated = _select_windows(anchor_lines, outline, base, total)
    focus_windows = [
        {
            "start_line": base + start,
            "end_line": base + end,
            "code": "\n".join(lines[start : end + 1]),
        }
        for start, end in windows
    ]
    return {
        "windowed": True,
        "whole_file_omitted": True,
        "line_note": (
            "start_line/end_line là số dòng thật (1-based) trong file. "
            "Toàn bộ code_snippet chưa được gửi nguyên văn; chỉ gửi lược đồ file và các cửa sổ trọng tâm dưới đây."
        ),
        "total_lines": total,
        "budget_lines": MAX_CONTEXT_LINES,
        "included_lines": included,
        "truncated": truncated,
        "anchor_lines": anchor_lines[:MAX_ANCHORS],
        "outline_total_symbols": len(outline),
        "outline": _select_outline(outline, anchor_lines),
        "focus_windows": focus_windows,
    }
