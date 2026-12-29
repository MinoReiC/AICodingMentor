from __future__ import annotations

import ast
import re
from typing import Any

from tree_sitter_language_pack import get_parser

LANGUAGE_ALIASES = {
    "py": "python",
    "python": "python",
    "java": "java",
    "c": "cpp",
    "c++": "cpp",
    "cpp": "cpp",
    "javascript": "javascript",
    "js": "javascript",
    "javascriptreact": "javascript",
}

SYMBOL_NODES = {
    "python": {"function_definition", "class_definition"},
    "java": {"class_declaration", "interface_declaration", "method_declaration"},
    "cpp": {"function_definition", "class_specifier", "struct_specifier"},
    "javascript": {"function_declaration", "class_declaration", "method_definition"},
}
CONTROL_NODES = {
    "python": {"for_statement", "while_statement", "if_statement", "conditional_expression"},
    "java": {"for_statement", "enhanced_for_statement", "while_statement", "if_statement", "ternary_expression"},
    "cpp": {"for_statement", "for_range_loop", "while_statement", "if_statement", "conditional_expression"},
    "javascript": {"for_statement", "for_in_statement", "while_statement", "if_statement", "ternary_expression"},
}
ASSIGNMENT_NODES = {
    "assignment",
    "assignment_expression",
    "variable_declarator",
    "init_declarator",
    "augmented_assignment",
}


def _absolute_line(line_offset: int | None, row: int) -> int | None:
    return line_offset + row if line_offset is not None else None


def _node_name(node: Any) -> str | None:
    name = node.child_by_field_name("name")
    if name is None:
        return None
    return name.text.decode("utf-8", errors="replace")


_PYTHON_HEADER_RE = re.compile(
    r"^\s*(?:async\s+def|def|class|if|elif|else|for|while|try|except|finally|with)\b"
)


def _strip_python_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and (in_single or in_double):
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _python_bracket_delta(code_segment: str) -> int:
    in_single = False
    in_double = False
    escaped = False
    delta = 0
    for ch in code_segment:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and (in_single or in_double):
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "([{":
                delta += 1
            elif ch in ")]}":
                delta -= 1
    return delta


def _analyze_python_syntax_details(
    source: str,
    line_offset: int | None,
) -> tuple[bool, list[dict[str, Any]]]:
    source_lines = source.splitlines()
    findings: list[dict[str, Any]] = []
    seen_lines: set[int] = set()
    ast_valid = True

    try:
        ast.parse(source)
    except SyntaxError as exc:
        ast_valid = False
        lineno = exc.lineno or 1
        row = max(0, lineno - 1)
        msg = str(exc.msg or "invalid syntax")
        detail = (
            "expected ':' (Python bắt buộc dùng dấu hai chấm ':' ở cuối dòng def/if/elif/else/for/while/class, không dùng ';')"
            if "expected ':'" in msg.lower()
            else msg
        )
        findings.append(
            {
                "kind": "syntax_error",
                "snippet_line": lineno,
                "file_line": _absolute_line(line_offset, row),
                "column": exc.offset or 1,
                "detail": detail,
                "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
            }
        )
        seen_lines.add(lineno)

    bracket_depth = 0
    in_triple = False
    triple_quote = ""
    for lineno, raw_line in enumerate(source_lines, start=1):
        stripped_raw = raw_line.strip()
        if not in_triple and ('"""' in stripped_raw or "'''" in stripped_raw):
            marker = '"""' if '"""' in stripped_raw else "'''"
            if stripped_raw.count(marker) % 2 == 1:
                in_triple = True
                triple_quote = marker
                continue
        elif in_triple:
            if triple_quote in stripped_raw and stripped_raw.count(triple_quote) % 2 == 1:
                in_triple = False
            continue

        code_part = _strip_python_inline_comment(raw_line).rstrip()
        prev_depth = bracket_depth
        bracket_depth = max(0, bracket_depth + _python_bracket_delta(code_part))
        if prev_depth != 0 or bracket_depth != 0 or not code_part:
            continue
        if not _PYTHON_HEADER_RE.match(code_part):
            continue
        if code_part.endswith("\\") or code_part.endswith(":"):
            continue
        if lineno in seen_lines:
            continue

        if code_part.endswith(";"):
            detail = (
                "Sai cú pháp Python: câu lệnh khối/điều kiện phải kết thúc bằng dấu hai chấm ':', tuyệt đối không dùng dấu chấm phẩy ';'."
            )
            kind = "semicolon_instead_of_colon"
        else:
            detail = "Thiếu dấu hai chấm ':' ở cuối dòng tiêu đề câu lệnh Python."
            kind = "missing_colon"
        findings.append(
            {
                "kind": kind,
                "snippet_line": lineno,
                "file_line": _absolute_line(line_offset, lineno - 1),
                "column": len(code_part) + 1,
                "detail": detail,
                "excerpt": raw_line[:200],
            }
        )
        seen_lines.add(lineno)

    return ast_valid, findings


def analyze_source(
    language: str | None,
    source: str | None,
    *,
    line_offset: int | None = None,
) -> dict[str, Any]:
    normalized = (language or "plaintext").strip().lower()
    parser_language = LANGUAGE_ALIASES.get(normalized)
    if not parser_language or not source:
        return {
            "language": normalized,
            "supported": False,
            "syntax_valid": None,
            "errors": [],
            "issues": [],
            "symbols": [],
            "control_flow": [],
            "assignments": [],
        }

    tree = get_parser(parser_language).parse(source.encode("utf-8"))
    source_lines = source.splitlines()
    errors: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []
    control_flow: list[dict[str, Any]] = []
    assignments: list[dict[str, Any]] = []
    stack = [tree.root_node]
    visited = 0

    def _enclosing_python_function(node: Any) -> str:
        cur = node.parent
        while cur is not None:
            if cur.type == "function_definition":
                return _node_name(cur) or "<function>"
            cur = cur.parent
        return "<function>"

    def _is_mutable_default_value(value_node: Any) -> bool:
        if value_node is None:
            return False
        if value_node.type in {"list", "dictionary", "set"}:
            return True
        if value_node.type == "call":
            fn = value_node.child_by_field_name("function")
            fn_name = fn.text.decode("utf-8", errors="replace").strip() if fn else ""
            if fn_name in {"list", "dict", "set"}:
                return True
        return False

    seen_loop_mutations: set[tuple[str, int, str]] = set()
    _py_mutating_methods = {"remove", "pop", "clear", "append", "insert", "extend"}

    def _target_var_name(expr_node: Any) -> str | None:
        if expr_node is None:
            return None
        if expr_node.type in {"identifier", "attribute"}:
            name = expr_node.text.decode("utf-8", errors="replace").strip()
            return name or None
        return None

    def _statement_exits_loop_immediately(inner_node: Any) -> bool:
        stmt = inner_node
        while stmt is not None and stmt.parent is not None and stmt.parent.type != "block":
            stmt = stmt.parent
        if stmt is None or stmt.parent is None:
            return False
        nxt = stmt.next_named_sibling
        while nxt is not None:
            if nxt.type in {"break_statement", "return_statement"}:
                return True
            nxt = nxt.next_named_sibling
        return False

    def _inspect_python_for_mutation(for_node: Any) -> None:
        target_name = _target_var_name(for_node.child_by_field_name("right"))
        body_node = for_node.child_by_field_name("body")
        if not target_name or body_node is None:
            return
        fn_name = _enclosing_python_function(for_node)
        body_stack = [body_node]
        body_visited = 0
        while body_stack and body_visited < 2000 and len(issues) < 25:
            cur = body_stack.pop()
            body_visited += 1
            if cur is not body_node and cur.type in {"function_definition", "class_definition"}:
                continue
            method_name: str | None = None
            if cur.type == "call":
                fn = cur.child_by_field_name("function")
                if fn is not None and fn.type == "attribute":
                    obj = fn.child_by_field_name("object")
                    attr = fn.child_by_field_name("attribute")
                    attr_name = attr.text.decode("utf-8", errors="replace").strip() if attr else ""
                    if _target_var_name(obj) == target_name and attr_name in _py_mutating_methods:
                        method_name = attr_name
            elif cur.type == "delete_statement":
                for child in cur.named_children:
                    if child.type == "subscript" and _target_var_name(child.child_by_field_name("value")) == target_name:
                        method_name = "del"
                        break
            if method_name and not _statement_exits_loop_immediately(cur):
                row, _ = cur.start_point
                key = (target_name, row + 1, method_name)
                if key not in seen_loop_mutations:
                    seen_loop_mutations.add(key)
                    issues.append(
                        {
                            "kind": "mutating_collection_while_iterating",
                            "symbol": fn_name,
                            "target": target_name,
                            "method": method_name,
                            "snippet_line": row + 1,
                            "file_line": _absolute_line(line_offset, row),
                            "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                            "detail": (
                                f"Hàm {fn_name} đang duyệt vòng lặp trực tiếp trên danh sách {target_name} "
                                f"nhưng lại thay đổi kích thước danh sách bằng {method_name} ngay bên trong vòng lặp; "
                                "khi một phần tử bị xóa, các phần tử phía sau bị dịch chỉ số lên trước trong khi con trỏ vòng lặp vẫn tiến tiếp, dẫn đến bỏ sót phần tử kế tiếp."
                            ),
                        }
                    )
            body_stack.extend(reversed(cur.children))

    while stack and visited < 10000:
        node = stack.pop()
        visited += 1
        if (
            parser_language == "python"
            and node.type in {"default_parameter", "typed_default_parameter"}
            and len(issues) < 25
        ):
            param_node = node.child_by_field_name("name")
            value_node = node.child_by_field_name("value")
            if _is_mutable_default_value(value_node):
                row, _ = node.start_point
                param_name = param_node.text.decode("utf-8", errors="replace") if param_node else "param"
                fn_name = _enclosing_python_function(node)
                issues.append(
                    {
                        "kind": "mutable_default",
                        "symbol": fn_name,
                        "parameter": param_name,
                        "snippet_line": row + 1,
                        "file_line": _absolute_line(line_offset, row),
                        "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                        "detail": (
                            f"Tham số mặc định kiểu mutable trên tham số {param_name} của hàm {fn_name} "
                            "được dùng chung cho mọi lần gọi hàm; nên đặt mặc định là None và khởi tạo mới bên trong thân hàm."
                        ),
                    }
                )
        if parser_language == "python" and node.type == "for_statement" and len(issues) < 25:
            _inspect_python_for_mutation(node)
        if node.type == "ERROR" or node.is_missing:
            row, column = node.start_point
            end_row, _ = node.end_point
            errors.append(
                {
                    "kind": "missing_node" if node.is_missing else "syntax_error",
                    "snippet_line": row + 1,
                    "_end_snippet_line": end_row + 1,
                    "file_line": _absolute_line(line_offset, row),
                    "column": column + 1,
                    "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                }
            )
        if node.type in SYMBOL_NODES[parser_language] and len(symbols) < 100:
            row, _ = node.start_point
            symbols.append(
                {
                    "kind": node.type,
                    "name": _node_name(node),
                    "snippet_line": row + 1,
                    "file_line": _absolute_line(line_offset, row),
                }
            )
        if node.type in CONTROL_NODES[parser_language] and len(control_flow) < 50:
            row, _ = node.start_point
            control_flow.append(
                {
                    "kind": node.type,
                    "snippet_line": row + 1,
                    "file_line": _absolute_line(line_offset, row),
                    "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                }
            )
        if node.type in ASSIGNMENT_NODES and len(assignments) < 50:
            left = node.child_by_field_name("left")
            if left is None:
                left = node.child_by_field_name("name")
            right = node.child_by_field_name("right")
            if right is None:
                right = node.child_by_field_name("value")
            row, _ = node.start_point
            assignments.append(
                {
                    "target": left.text.decode("utf-8", errors="replace")[:120] if left else None,
                    "value": right.text.decode("utf-8", errors="replace")[:200] if right else None,
                    "snippet_line": row + 1,
                    "file_line": _absolute_line(line_offset, row),
                }
            )
        stack.extend(reversed(node.children))

    if visited >= 10000:
        errors.append(
            {
                "kind": "analysis_limit",
                "snippet_line": None,
                "file_line": None,
                "column": None,
                "excerpt": "Phân tích dừng ở giới hạn nút AST.",
            }
        )

    syntax_valid = not tree.root_node.has_error and visited < 10000
    if parser_language == "python":
        py_ast_valid, py_findings = _analyze_python_syntax_details(source, line_offset)
        if not py_ast_valid:
            syntax_valid = False
        if py_findings:
            py_lines = [int(item.get("snippet_line") or 0) for item in py_findings if item.get("snippet_line")]
            merged: list[dict[str, Any]] = []
            seen_err_lines: set[int] = set()
            for item in py_findings + errors:
                line_key = int(item.get("snippet_line") or 0)
                end_line_key = int(item.pop("_end_snippet_line", line_key) or line_key)
                if not item.get("detail"):
                    if line_key and line_key in seen_err_lines:
                        continue
                    # Drop broad Tree-sitter enclosing recovery wrappers whose span contains a concrete Python finding
                    if line_key and end_line_key > line_key and any(
                        line_key <= py_ln <= end_line_key for py_ln in py_lines
                    ):
                        continue
                if line_key:
                    seen_err_lines.add(line_key)
                merged.append(item)
            errors = merged
        else:
            for item in errors:
                item.pop("_end_snippet_line", None)
    else:
        for item in errors:
            item.pop("_end_snippet_line", None)

    return {
        "language": normalized,
        "supported": True,
        "syntax_valid": syntax_valid,
        "errors": errors[:20],
        "issues": issues[:20],
        "symbols": symbols,
        "control_flow": control_flow,
        "assignments": assignments,
    }


def validate_suggested_code(language: str | None, source: str | None) -> dict[str, Any]:
    result = analyze_source(language, source)
    return {
        "supported": result["supported"],
        "syntax_valid": result["syntax_valid"],
        "errors": result["errors"],
        "issues": result.get("issues", []),
    }
