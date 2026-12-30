import ast
import re
from typing import Any
from app.schemas import DiagnosticItem, FileContext, ParsedError

PYTHON_TRACEBACK_RE = re.compile(r'File\s+"[^"]+",\s+line\s+(\d+)')
PYTHON_EXC_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning)):\s*(.+)$", re.MULTILINE)
JS_ERROR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*Error):\s*(.+)$", re.MULTILINE)
JS_LINE_RE = re.compile(r":(\d+):\d+")
JAVA_EXC_RE = re.compile(r"([a-zA-Z0-9_.$]+Exception|[a-zA-Z0-9_.$]+Error):\s*(.+)")
JAVA_LINE_RE = re.compile(r"\([A-Za-z0-9_]+\.java:(\d+)\)")
CPP_ERROR_RE = re.compile(r":(\d+):\d+:\s*(?:fatal\s+)?error:\s*(.+)")
ERROR_TYPE_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception))\b")


def _parse_terminal_error(terminal_log: str | None) -> ParsedError | None:
    if not terminal_log or not terminal_log.strip():
        return None

    log_text = terminal_log.strip()
    py_exc = PYTHON_EXC_RE.findall(log_text)
    py_lines = PYTHON_TRACEBACK_RE.findall(log_text)
    if py_exc:
        err_type, err_msg = py_exc[-1]
        category = "SYNTAX" if "Syntax" in err_type or "Indentation" in err_type else "RUNTIME"
        return ParsedError(
            error_category=category,
            error_type=err_type,
            error_message=err_msg.strip(),
            error_line=int(py_lines[-1]) if py_lines else None,
        )

    java_exc = JAVA_EXC_RE.search(log_text)
    if java_exc:
        java_line = JAVA_LINE_RE.search(log_text)
        return ParsedError(
            error_category="RUNTIME",
            error_type=java_exc.group(1).split(".")[-1],
            error_message=java_exc.group(2).strip(),
            error_line=int(java_line.group(1)) if java_line else None,
        )

    cpp_err = CPP_ERROR_RE.search(log_text)
    if cpp_err:
        return ParsedError(
            error_category="COMPILATION",
            error_type="CompilerError",
            error_message=cpp_err.group(2).strip(),
            error_line=int(cpp_err.group(1)),
        )

    js_err = JS_ERROR_RE.search(log_text)
    if js_err:
        return ParsedError(
            error_category="SYNTAX" if "Syntax" in js_err.group(1) else "RUNTIME",
            error_type=js_err.group(1),
            error_message=js_err.group(2).strip(),
            error_line=int(JS_LINE_RE.search(log_text).group(1)) if JS_LINE_RE.search(log_text) else None,
        )

    return ParsedError(
        error_category="RUNTIME",
        error_type="TerminalError",
        error_message=log_text.splitlines()[-1][:300],
    )


def parse_error_context(
    language: str,
    diagnostics: list[DiagnosticItem],
    terminal_log: str | None,
) -> ParsedError:
    terminal_error = _parse_terminal_error(terminal_log)
    error_diags = [d for d in diagnostics if d.severity.lower() == "error"]
    target_diag = error_diags[0] if error_diags else (diagnostics[0] if diagnostics else None)

    if target_diag:
        message = target_diag.message.strip()
        is_syntax = any(
            keyword in message.lower()
            for keyword in ("syntax", "expected", "unexpected", "indent", "parse")
        )
        matched_type = ERROR_TYPE_RE.search(" ".join((message, target_diag.source or "")))
        error_type = (
            matched_type.group(1).split(".")[-1]
            if matched_type
            else terminal_error.error_type
            if terminal_error and terminal_error.error_type != "TerminalError"
            else "SyntaxError"
            if is_syntax
            else "DiagnosticError"
        )
        return ParsedError(
            error_category=(
                "SYNTAX"
                if is_syntax
                else terminal_error.error_category
                if terminal_error and terminal_error.error_type != "TerminalError"
                else "RUNTIME"
            ),
            error_type=error_type,
            error_message=message or (terminal_error.error_message if terminal_error else ""),
            error_line=target_diag.start_line or target_diag.line,
        )

    if terminal_error:
        return terminal_error

    return ParsedError(
        error_category="LOGIC_OR_MANUAL",
        error_type="LOGIC_OR_MANUAL",
        error_message="Không có log lỗi biên dịch/runtime; phân tích dựa trên mô tả người dùng.",
        error_line=None,
    )


def extract_code_window(
    code: str,
    file_context: FileContext | None,
    error_line: int | None,
    context_radius: int = 20,
) -> tuple[str, int]:
    if not code:
        return "", 1

    base_offset = file_context.start_line if (file_context and file_context.start_line) else 1
    lines = code.splitlines()
    total = len(lines)

    if error_line is not None and base_offset <= error_line < base_offset + total:
        rel_idx = error_line - base_offset
        start_idx = max(0, rel_idx - context_radius)
        end_idx = min(total, rel_idx + context_radius + 1)
        return "\n".join(lines[start_idx:end_idx]), base_offset + start_idx

    return code, base_offset


_CALL_NAME_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_CALL_STOPWORDS = {
    "if", "elif", "for", "while", "with", "return", "assert", "yield", "switch",
    "catch", "sizeof", "typeof", "new", "delete", "print", "len", "range", "int",
    "str", "float", "bool", "list", "dict", "set", "tuple", "sum", "min", "max",
    "abs", "round", "enumerate", "zip", "map", "filter", "sorted", "reversed",
    "isinstance", "type", "input", "open", "super", "console", "System", "Math",
    "String", "Array", "Object", "Promise", "Error", "printf", "scanf", "cout",
    "cin", "malloc", "free", "strlen", "vector", "function", "class", "def",
}
_NON_PY_DEF_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:public\s+|private\s+|protected\s+|static\s+|virtual\s+|inline\s+)*"
    r"(?:function\s+([A-Za-z_]\w*)|class\s+([A-Za-z_]\w*)|"
    r"(?:[A-Za-z_][\w<>\[\]*&:\s]*\s+)?([A-Za-z_]\w*)\s*\([^;]*\)\s*(?:const\s*)?\{)"
)
_IMPORT_LINE_RE = re.compile(r"^\s*(?:import\s|from\s+\S+\s+import\s|#include\s|using\s|package\s)")


def _collect_error_lines(
    diagnostics: list[DiagnosticItem],
    terminal_log: str | None,
    error_line: int | None,
) -> list[int]:
    lines: set[int] = set()
    if error_line and error_line > 0:
        lines.add(int(error_line))
    for diag in diagnostics:
        ln = diag.start_line or diag.line
        if ln and ln > 0:
            lines.add(int(ln))
    if terminal_log:
        for raw in PYTHON_TRACEBACK_RE.findall(terminal_log):
            lines.add(int(raw))
        for raw in JAVA_LINE_RE.findall(terminal_log):
            lines.add(int(raw))
        for match in CPP_ERROR_RE.finditer(terminal_log):
            lines.add(int(match.group(1)))
        for raw in JS_LINE_RE.findall(terminal_log):
            lines.add(int(raw))
    return sorted(lines)


def _cluster_error_lines(
    all_lines: list[int],
    primary_line: int | None,
    *,
    gap_threshold: int = 12,
) -> tuple[int, int] | None:
    if not all_lines:
        return None
    clusters: list[list[int]] = [[all_lines[0]]]
    for ln in all_lines[1:]:
        if ln - clusters[-1][-1] <= gap_threshold:
            clusters[-1].append(ln)
        else:
            clusters.append([ln])
    chosen: list[int]
    if primary_line is not None:
        chosen = next((c for c in clusters if primary_line in c), max(clusters, key=len))
    else:
        chosen = max(clusters, key=len)
    return chosen[0], chosen[-1]


def _find_python_blocks(source: str) -> list[dict[str, Any]]:
    """Return function/class blocks (1-indexed relative to source) using Python AST, with indent fallback."""
    blocks: list[dict[str, Any]] = []
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = getattr(node, "lineno", 1)
                end = getattr(node, "end_lineno", start) or start
                calls: list[str] = []
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call):
                            if isinstance(sub.func, ast.Name):
                                calls.append(sub.func.id)
                            elif isinstance(sub.func, ast.Attribute):
                                calls.append(sub.func.attr)
                blocks.append(
                    {
                        "name": node.name,
                        "kind": "class" if isinstance(node, ast.ClassDef) else "function",
                        "start": start,
                        "end": end,
                        "calls": list(dict.fromkeys(c for c in calls if c not in _CALL_STOPWORDS)),
                    }
                )
        return blocks
    except SyntaxError:
        pass

    lines = source.splitlines()
    total = len(lines)
    header_re = re.compile(r"^(\s*)(?:async\s+)?(def|class)\s+([A-Za-z_]\w*)\b")
    for idx, text in enumerate(lines):
        m = header_re.match(text)
        if not m:
            continue
        indent = len(m.group(1).expandtabs(4))
        end_idx = idx
        for j in range(idx + 1, total):
            nxt = lines[j]
            if not nxt.strip():
                continue
            nxt_indent = len(nxt[: len(nxt) - len(nxt.lstrip())].expandtabs(4))
            if nxt_indent <= indent:
                break
            end_idx = j
        body = "\n".join(lines[idx : end_idx + 1])
        calls = [c for c in _CALL_NAME_RE.findall(body) if c not in _CALL_STOPWORDS and c != m.group(3)]
        blocks.append(
            {
                "name": m.group(3),
                "kind": "class" if m.group(2) == "class" else "function",
                "start": idx + 1,
                "end": end_idx + 1,
                "calls": list(dict.fromkeys(calls)),
            }
        )
    return blocks


def _find_brace_blocks(source: str) -> list[dict[str, Any]]:
    """Heuristic AST-like block detector for JS/TS/Java/C++ using declaration regex + brace depth."""
    lines = source.splitlines()
    total = len(lines)
    blocks: list[dict[str, Any]] = []
    for idx, text in enumerate(lines):
        m = _NON_PY_DEF_RE.match(text)
        if not m:
            continue
        name = m.group(1) or m.group(2) or m.group(3)
        if not name or name in _CALL_STOPWORDS:
            continue
        kind = "class" if m.group(2) else "function"
        depth = 0
        opened = False
        end_idx = idx
        for j in range(idx, total):
            depth += lines[j].count("{")
            if "{" in lines[j]:
                opened = True
            depth -= lines[j].count("}")
            end_idx = j
            if opened and depth <= 0:
                break
        if opened:
            body = "\n".join(lines[idx : end_idx + 1])
            calls = [c for c in _CALL_NAME_RE.findall(body) if c not in _CALL_STOPWORDS and c != name]
            blocks.append(
                {
                    "name": name,
                    "kind": kind,
                    "start": idx + 1,
                    "end": end_idx + 1,
                    "calls": list(dict.fromkeys(calls)),
                }
            )
    return blocks


def _find_enclosing_block(
    blocks: list[dict[str, Any]],
    rel_start: int,
    rel_end: int,
) -> dict[str, Any] | None:
    enclosing = [b for b in blocks if b["start"] <= rel_start and b["end"] >= rel_end]
    if not enclosing:
        enclosing = [b for b in blocks if b["start"] <= rel_start <= b["end"]]
    if not enclosing:
        return None
    return min(enclosing, key=lambda b: (b["end"] - b["start"], 0 if b["kind"] == "function" else 1))


def extract_smart_code_context(
    code: str,
    *,
    language: str,
    file_context: FileContext | None,
    diagnostics: list[DiagnosticItem] | None = None,
    terminal_log: str | None = None,
    error_line: int | None = None,
    max_lines: int = 80,
) -> tuple[str, int, dict[str, Any]]:
    """
    Combine 4 strategies instead of fixed ±20 lines:
      1. Error Clustering (group nearby diagnostics/traceback lines)
      2. AST-based Context (enclosing function/class block)
      3. Call Relationship Context (local helper functions called by the block)
      4. Dynamic Window (expand/cap gracefully within max_lines)
    """
    if not code:
        return "", 1, {"strategy": "empty", "total_lines": 0}

    base_offset = file_context.start_line if (file_context and file_context.start_line) else 1
    lines = code.splitlines()
    total = len(lines)
    budget = max(15, int(max_lines))

    raw_error_lines = _collect_error_lines(diagnostics or [], terminal_log, error_line)
    in_range_lines = [ln for ln in raw_error_lines if base_offset <= ln < base_offset + total]
    cluster = _cluster_error_lines(in_range_lines, error_line)

    if total <= budget:
        norm_lang = (language or "").lower()
        blocks = _find_python_blocks(code) if norm_lang == "python" else _find_brace_blocks(code)
        enclosing = (
            _find_enclosing_block(blocks, cluster[0] - base_offset + 1, cluster[1] - base_offset + 1)
            if cluster
            else None
        )
        return (
            code,
            base_offset,
            {
                "strategy": "full_within_budget",
                "error_cluster": list(cluster) if cluster else None,
                "enclosing_symbol": enclosing["name"] if enclosing else None,
                "called_helpers": enclosing["calls"][:6] if enclosing else [],
                "total_lines": total,
            },
        )

    norm_lang = (language or "").lower()
    blocks = _find_python_blocks(code) if norm_lang == "python" else _find_brace_blocks(code)

    if cluster is not None:
        rel_cluster_start = cluster[0] - base_offset + 1
        rel_cluster_end = cluster[1] - base_offset + 1
    else:
        rel_cluster_start = 1
        rel_cluster_end = min(total, budget)

    enclosing = _find_enclosing_block(blocks, rel_cluster_start, rel_cluster_end)
    selected_indices: set[int] = set()
    included_helpers: list[str] = []

    if enclosing:
        block_len = enclosing["end"] - enclosing["start"] + 1
        if block_len <= budget:
            selected_indices.update(range(enclosing["start"] - 1, enclosing["end"]))
            # Ensure full error cluster is covered even if a line falls slightly outside the block.
            for idx in range(max(0, rel_cluster_start - 3), min(total, rel_cluster_end + 2)):
                if len(selected_indices) < budget:
                    selected_indices.add(idx)
        else:
            # Keep signature/header lines plus dynamic window around error cluster.
            for idx in range(enclosing["start"] - 1, min(enclosing["start"] + 1, total)):
                selected_indices.add(idx)
            center = (rel_cluster_start + rel_cluster_end) // 2 - 1
            remaining = max(5, budget - len(selected_indices))
            half = remaining // 2
            w_start = max(enclosing["start"] - 1, center - half)
            w_end = min(enclosing["end"], w_start + remaining)
            w_start = max(enclosing["start"] - 1, w_end - remaining)
            selected_indices.update(range(w_start, w_end))

        # 3. Call Relationship Context: include local helper definitions within remaining budget.
        blocks_by_name: dict[str, dict[str, Any]] = {
            b["name"]: b for b in blocks if b["name"] != enclosing["name"]
        }
        for call_name in enclosing.get("calls", []):
            helper = blocks_by_name.get(call_name)
            if not helper:
                continue
            helper_indices = [i for i in range(helper["start"] - 1, helper["end"]) if i not in selected_indices]
            if helper_indices and len(selected_indices) + len(helper_indices) <= budget:
                selected_indices.update(helper_indices)
                included_helpers.append(call_name)
    else:
        # 4. Dynamic Window centered on the error cluster when no AST block encloses it.
        pad = max(6, (budget - (rel_cluster_end - rel_cluster_start + 1)) // 2)
        w_start = max(0, rel_cluster_start - 1 - pad)
        w_end = min(total, rel_cluster_end + pad)
        if w_end - w_start > budget:
            w_end = w_start + budget
        selected_indices.update(range(w_start, w_end))

    # Add relevant top-level import lines if budget still has room.
    for idx in range(min(total, 20)):
        if len(selected_indices) >= budget:
            break
        if idx not in selected_indices and _IMPORT_LINE_RE.match(lines[idx]):
            selected_indices.add(idx)

    ordered = sorted(selected_indices)
    snippet_lines: list[str] = []
    prev_idx: int | None = None
    comment_prefix = "#" if norm_lang == "python" else "//"
    for idx in ordered:
        if prev_idx is not None and idx > prev_idx + 1:
            snippet_lines.append(f"{comment_prefix} ... (omitted lines {base_offset + prev_idx + 1}-{base_offset + idx - 1}) ...")
        snippet_lines.append(lines[idx])
        prev_idx = idx

    first_line_offset = base_offset + ordered[0] if ordered else base_offset
    return (
        "\n".join(snippet_lines),
        first_line_offset,
        {
            "strategy": "ast_cluster_call_dynamic",
            "error_cluster": list(cluster) if cluster else None,
            "enclosing_symbol": enclosing["name"] if enclosing else None,
            "called_helpers": included_helpers,
            "total_lines": len(ordered),
        },
    )
