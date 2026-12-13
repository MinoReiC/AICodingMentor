import posixpath
import re
from urllib.parse import unquote

from .models import AnalysisRequest, Evidence

_FRAME = re.compile(r'^\s*File "([^"]+)", line (\d{1,7})(?:, in .*)?\s*$')
_ERROR = re.compile(r"^\s*((?:[\w.]+\.)?(?:\w*(?:Error|Exception)|KeyboardInterrupt|SystemExit))"
                    r"(?::\s*(.*))?\s*$")
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def normalized_path(path: str) -> str:
    if path.startswith("file://"):
        path = unquote(path[7:])
        if re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
    return posixpath.normpath(path.replace("\\", "/"))


def same_file(path: str, relative_path: str) -> bool:
    left, right = normalized_path(path), normalized_path(relative_path)
    if re.match(r"^[A-Za-z]:/", left):
        left, right = left.casefold(), right.casefold()
    absolute = left.startswith("/") or bool(re.match(r"^[A-Za-z]:/", left))
    return left == right or bool(absolute and left.endswith("/" + right))


def _tracebacks(text: str):
    frame = (None, None)
    for line in text.splitlines():
        line = _ANSI.sub("", line)
        if line.lstrip().startswith("Traceback (most recent call last):"):
            frame = (None, None)
        match = _FRAME.fullmatch(line)
        if match:
            frame = (match[1], int(match[2]))
        if error := _ERROR.fullmatch(line):
            yield error[1], error[2] or "", *frame
            frame = (None, None)


def _location(record: dict):
    path = record.get("relative_path") or record.get("path") or record.get("file") or record.get("uri")
    line = record.get("line", record.get("start_line"))
    position = record.get("range")
    if line is None and isinstance(position, dict) and isinstance(position.get("start"), dict):
        zero_based = position["start"].get("line")
        if type(zero_based) is int and zero_based >= 0:
            line = zero_based + 1
    return path, line


def collect_evidence(request: AnalysisRequest) -> list[Evidence]:
    selected_file = request.code_context.relative_path
    collected: dict[tuple, Evidence] = {}

    def add(source, error_type, message, path, line):
        path = _CONTROL.sub("", path)[:1024] if isinstance(path, str) and path else None
        if path and same_file(path, selected_file):
            path = selected_file
        line = line if type(line) is int and 1 <= line <= 10_000_000 else None
        error_type = error_type.rsplit(".", 1)[-1][:120] if isinstance(error_type, str) else None
        message = _CONTROL.sub("", _ANSI.sub("", message))[:512] if isinstance(message, str) else ""
        # The parsed error often comes from the traceback. Group by exception and location.
        key = (error_type, path, line, message if not error_type or line is None else "")
        if key in collected:
            if source not in collected[key].sources:
                collected[key].sources.append(source)
        elif len(collected) < 64:
            collected[key] = Evidence(
                id=f"e{len(collected) + 1}", sources=[source], error_type=error_type,
                message=message, path=path, line=line,
            )

    runtime = list(_tracebacks(request.terminal_log or ""))
    trace = request.execution_trace
    trace_events = []
    if isinstance(trace, str):
        trace_events = list(_tracebacks(trace))
    elif isinstance(trace, dict):
        frames = trace.get("frames")
        last = frames[-1] if isinstance(frames, list) and frames else trace
        path, line = _location(last) if isinstance(last, dict) else (None, None)
        if path or line or trace.get("error_type"):
            trace_events.append((trace.get("error_type"), trace.get("message"), path, line))

    for source, events in (("terminal_log", runtime), ("execution_trace", trace_events)):
        for event in events:
            add(source, *event)
    if error := request.parsed_error:
        path = error.relative_path
        if path is None and error.error_line is not None:
            # An explicit runtime frame takes precedence over an inferred file from the selection.
            runtime_paths = {
                normalized_path(path) for kind, _, path, line in runtime + trace_events
                if isinstance(kind, str) and kind.rsplit(".", 1)[-1] == error.error_type.rsplit(".", 1)[-1]
                and isinstance(path, str) and line == error.error_line
            }
            if len(runtime_paths) == 1:
                path = next(iter(runtime_paths))
            elif not runtime_paths or all(same_file(path, selected_file) for path in runtime_paths):
                path = selected_file
        add("parsed_error", error.error_type, error.message, path, error.error_line)
    for diagnostic in request.raw_diagnostics:
        path, line = _location(diagnostic)
        add("raw_diagnostics", diagnostic.get("error_type"), diagnostic.get("message"),
            selected_file if path is None else path, line)
    return list(collected.values())
