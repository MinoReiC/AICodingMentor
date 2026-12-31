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

# Large enough that 1000-2500 line single files parse without hitting the guard.
MAX_AST_NODES = 60000
MAX_SYMBOLS = 300
MAX_CONTROL_FLOW = 200
MAX_ASSIGNMENTS = 200
MAX_ISSUES = 50
MAX_LOOP_BODY_NODES = 5000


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

    def _node_text(node: Any) -> str:
        return node.text.decode("utf-8", errors="replace").strip() if node is not None else ""

    def _python_call_args(call_node: Any) -> list[Any]:
        args = call_node.child_by_field_name("arguments")
        if args is None:
            return []
        return [child for child in args.named_children if child.type != "comment"]

    def _len_call_target(expr: Any) -> str | None:
        if expr is None or expr.type != "call" or _node_text(expr.child_by_field_name("function")) != "len":
            return None
        args = _python_call_args(expr)
        if len(args) != 1 or args[0].type != "identifier":
            return None
        return _node_text(args[0]) or None

    def _range_len_bounds(for_node: Any) -> tuple[str, int] | None:
        """Match range(len(x)) or range(len(x) + k) and return (x, k)."""
        right = for_node.child_by_field_name("right")
        if right is None or right.type != "call" or _node_text(right.child_by_field_name("function")) != "range":
            return None
        args = _python_call_args(right)
        if len(args) == 2 and _node_text(args[0]) == "0":
            args = args[1:]
        if len(args) != 1:
            return None
        stop = args[0]
        direct = _len_call_target(stop)
        if direct:
            return direct, 0
        if stop.type == "binary_operator":
            left = stop.child_by_field_name("left")
            right_operand = stop.child_by_field_name("right")
            if left is None or right_operand is None:
                return None
            op = left.next_sibling
            while op is not None and op.type == "comment":
                op = op.next_sibling
            op_text = _node_text(op) if op is not None else ""
            if op_text != "+":
                return None
            if right_operand.type == "integer" and _len_call_target(left):
                len_side, num_side = left, right_operand
            elif left.type == "integer" and _len_call_target(right_operand):
                len_side, num_side = right_operand, left
            else:
                return None
            try:
                extra = int(_node_text(num_side))
            except ValueError:
                return None
            target = _len_call_target(len_side)
            if target and extra >= 1:
                return target, extra
        return None

    def _python_index_offset(index_node: Any, loop_var: str) -> tuple[str, int] | None:
        """Return (direction, offset) for x[i], x[i + k] or x[i - k]."""
        if index_node is None:
            return None
        if index_node.type == "identifier":
            return ("+", 0) if _node_text(index_node) == loop_var else None
        if index_node.type != "binary_operator":
            return None
        left = index_node.child_by_field_name("left")
        index_right = index_node.child_by_field_name("right")
        if left is None or index_right is None:
            return None
        operator = left.next_sibling
        while operator is not None and operator.type == "comment":
            operator = operator.next_sibling
        op_text = _node_text(operator) if operator is not None else ""
        if (
            op_text in {"+", "-"}
            and left.type == "identifier"
            and _node_text(left) == loop_var
            and index_right.type == "integer"
        ):
            try:
                offset = int(_node_text(index_right))
            except ValueError:
                return None
            if offset >= 1:
                return op_text, offset
        return None

    def _subscript_is_guarded(node: Any, loop_node: Any, loop_var: str) -> bool:
        cur = node.parent
        while cur is not None and cur is not loop_node:
            if cur.type in {"if_statement", "conditional_expression", "while_statement"}:
                cond = cur.child_by_field_name("condition")
                if cond is not None and not (
                    cond.start_byte <= node.start_byte and node.end_byte <= cond.end_byte
                ):
                    cond_text = _node_text(cond)
                    if (
                        re.search(rf"\b{re.escape(loop_var)}\b", cond_text)
                        and re.search(r"[<>]=?", cond_text)
                        and re.search(r"\d|\blen\s*\(", cond_text)
                    ):
                        return True
            cur = cur.parent
        return False

    def _inspect_python_for_index(for_node: Any) -> None:
        if len(issues) >= MAX_ISSUES:
            return
        left = for_node.child_by_field_name("left")
        if left is None or left.type != "identifier":
            return
        bounds = _range_len_bounds(for_node)
        if not bounds:
            return
        target, extra = bounds
        loop_var = _node_text(left)
        body_node = for_node.child_by_field_name("body")
        if body_node is None:
            return
        fn_name = _enclosing_python_function(for_node)
        range_expr = _node_text(for_node.child_by_field_name("right"))
        body_stack = [body_node]
        body_visited = 0
        while body_stack and body_visited < MAX_LOOP_BODY_NODES and len(issues) < MAX_ISSUES:
            cur = body_stack.pop()
            body_visited += 1
            if cur is not body_node and cur.type in {"function_definition", "class_definition"}:
                continue
            if cur.type == "subscript":
                value = cur.child_by_field_name("value")
                index = cur.child_by_field_name("subscript")
                if value is not None and value.type == "identifier" and _node_text(value) == target:
                    parsed = _python_index_offset(index, loop_var)
                    if parsed is not None:
                        direction, offset = parsed
                        flag = (extra > 0 and direction == "+") or (extra == 0 and offset >= 1)
                        if flag and not _subscript_is_guarded(cur, for_node, loop_var):
                            row, _ = cur.start_point
                            index_expr = _node_text(cur)
                            excess = extra if extra > 0 else offset
                            if direction == "-":
                                detail = (
                                    f"Vòng lặp for {loop_var} in {range_expr} trong hàm {fn_name} nhưng lại truy cập {index_expr}: "
                                    f"khi {loop_var} < {excess} thì chỉ số bị âm, trong Python chỉ số âm sẽ lấy nhầm phần tử tính từ cuối danh sách {target} thay vì báo lỗi."
                                )
                            elif extra > 0 and offset == 0:
                                detail = (
                                    f"Vòng lặp for {loop_var} in {range_expr} trong hàm {fn_name} chạy vượt quá độ dài {target} thêm {extra} bước "
                                    f"nhưng vẫn truy cập {index_expr}; ở các lượt cuối chỉ số vượt quá phần tử cuối của {target} gây IndexError."
                                )
                            else:
                                detail = (
                                    f"Vòng lặp for {loop_var} in {range_expr} trong hàm {fn_name} nhưng lại truy cập {index_expr}: "
                                    f"khi {loop_var} từ {excess} đơn vị trở lên sát cuối danh sách thì chỉ số vượt quá phần tử cuối của {target} gây IndexError."
                                )
                            issues.append(
                                {
                                    "kind": "index_out_of_range",
                                    "symbol": fn_name,
                                    "target": target,
                                    "loop_var": loop_var,
                                    "range_expr": range_expr,
                                    "index_expr": index_expr,
                                    "direction": "minus" if direction == "-" else "plus",
                                    "excess": excess,
                                    "snippet_line": row + 1,
                                    "file_line": _absolute_line(line_offset, row),
                                    "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                                    "detail": detail,
                                }
                            )
                            return
            body_stack.extend(reversed(cur.children))

    def _inspect_python_loop_return(loop_node: Any, is_while: bool) -> None:
        if len(issues) >= MAX_ISSUES:
            return
        if is_while:
            cond = loop_node.child_by_field_name("condition")
            if cond is not None and _node_text(cond) in {"True", "1"}:
                return
        body_node = loop_node.child_by_field_name("body")
        if body_node is None or body_node.type != "block":
            return
        for child in body_node.named_children:
            if child.type == "return_statement":
                row, _ = child.start_point
                fn_name = _enclosing_python_function(loop_node)
                loop_label = "while" if is_while else "for"
                issues.append(
                    {
                        "kind": "return_inside_loop",
                        "symbol": fn_name,
                        "loop_kind": loop_label,
                        "snippet_line": row + 1,
                        "file_line": _absolute_line(line_offset, row),
                        "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                        "detail": (
                            f"Hàm {fn_name} có lệnh return nằm trực tiếp trong thân vòng lặp {loop_label} "
                            "nên hàm sẽ trả về ngay ở lần lặp đầu tiên và bỏ dở các phần tử còn lại; "
                            "nếu ý định là trả về sau khi duyệt hết thì cần lùi return ra ngoài vòng lặp (giảm thụt lề)."
                        ),
                    }
                )
                return

    def _condition_variable_names(condition_node: Any) -> list[str]:
        found: list[str] = []
        stack_cond = [condition_node]
        while stack_cond:
            cur = stack_cond.pop()
            if cur.type == "identifier":
                parent = cur.parent
                skip = False
                if parent is not None:
                    if parent.type == "call" and parent.child_by_field_name("function") is cur:
                        skip = True
                    elif parent.type == "attribute" and parent.child_by_field_name("attribute") is cur:
                        skip = True
                    elif parent.type == "keyword_argument" and parent.child_by_field_name("name") is cur:
                        skip = True
                if not skip:
                    name = _node_text(cur)
                    if name and name not in found:
                        found.append(name)
            stack_cond.extend(cur.children)
        return found

    def _identifiers_within(node: Any) -> set[str]:
        names: set[str] = set()
        stack_ids = [node]
        while stack_ids:
            cur = stack_ids.pop()
            if cur.type == "identifier":
                names.add(_node_text(cur))
            stack_ids.extend(cur.children)
        names.discard("")
        return names

    def _root_identifier(node: Any) -> str | None:
        cur = node
        while cur is not None:
            if cur.type == "identifier":
                return _node_text(cur) or None
            if cur.type == "attribute":
                cur = cur.child_by_field_name("object")
                continue
            if cur.type == "call":
                cur = cur.child_by_field_name("function")
                continue
            if cur.type == "subscript":
                cur = cur.child_by_field_name("value")
                continue
            return None
        return None

    def _inspect_python_while_condition(while_node: Any) -> None:
        if len(issues) >= MAX_ISSUES:
            return
        condition = while_node.child_by_field_name("condition")
        body_node = while_node.child_by_field_name("body")
        if condition is None or body_node is None:
            return
        cond_text = _node_text(condition)
        if condition.type in {"true", "false", "none", "integer", "float", "string"} or cond_text in {
            "True",
            "False",
            "None",
            "1",
            "0",
        }:
            return
        cond_vars = _condition_variable_names(condition)
        if not cond_vars:
            return
        cond_var_set = set(cond_vars)
        modified: set[str] = set()
        has_exit = False
        scan_stack = [body_node]
        scan_visited = 0
        while scan_stack and scan_visited < MAX_LOOP_BODY_NODES:
            cur = scan_stack.pop()
            scan_visited += 1
            if cur is not body_node and cur.type in {"function_definition", "class_definition", "lambda"}:
                continue
            if cur.type in {"break_statement", "return_statement", "raise_statement"}:
                has_exit = True
                break
            if cur.type in {"assignment", "augmented_assignment", "named_expression"}:
                left = cur.child_by_field_name("left")
                if left is not None:
                    modified |= _identifiers_within(left) & cond_var_set
            elif cur.type == "for_statement":
                left = cur.child_by_field_name("left")
                if left is not None:
                    modified |= _identifiers_within(left) & cond_var_set
            elif cur.type == "delete_statement":
                modified |= _identifiers_within(cur) & cond_var_set
            elif cur.type == "call":
                fn = cur.child_by_field_name("function")
                if fn is not None and fn.type == "attribute":
                    root = _root_identifier(fn.child_by_field_name("object"))
                    if root in cond_var_set:
                        modified.add(root)
            if modified:
                break
            scan_stack.extend(reversed(cur.children))
        if has_exit or modified:
            return
        row, _ = while_node.start_point
        fn_name = _enclosing_python_function(while_node)
        vars_text = ", ".join(cond_vars)
        issues.append(
            {
                "kind": "while_loop_never_updates",
                "symbol": fn_name,
                "variables": cond_vars,
                "snippet_line": row + 1,
                "file_line": _absolute_line(line_offset, row),
                "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                "detail": (
                    f"Vòng lặp while trong hàm {fn_name} có điều kiện phụ thuộc biến {vars_text} "
                    "nhưng trong thân vòng lặp không có lệnh nào cập nhật các biến này và cũng không có break/return, "
                    "nên điều kiện sẽ không bao giờ đổi và vòng lặp chạy vô hạn."
                ),
            }
        )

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
        while body_stack and body_visited < MAX_LOOP_BODY_NODES and len(issues) < MAX_ISSUES:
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

    while stack and visited < MAX_AST_NODES:
        node = stack.pop()
        visited += 1
        if (
            parser_language == "python"
            and node.type in {"default_parameter", "typed_default_parameter"}
            and len(issues) < MAX_ISSUES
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
        if parser_language == "python" and node.type == "for_statement" and len(issues) < MAX_ISSUES:
            _inspect_python_for_mutation(node)
            _inspect_python_for_index(node)
            _inspect_python_loop_return(node, is_while=False)
        if parser_language == "python" and node.type == "while_statement" and len(issues) < MAX_ISSUES:
            _inspect_python_loop_return(node, is_while=True)
            _inspect_python_while_condition(node)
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
        if node.type in SYMBOL_NODES[parser_language] and len(symbols) < MAX_SYMBOLS:
            row, _ = node.start_point
            end_row, _ = node.end_point
            symbols.append(
                {
                    "kind": node.type,
                    "name": _node_name(node),
                    "snippet_line": row + 1,
                    "file_line": _absolute_line(line_offset, row),
                    "end_snippet_line": end_row + 1,
                    "end_line": _absolute_line(line_offset, end_row),
                }
            )
        if node.type in CONTROL_NODES[parser_language] and len(control_flow) < MAX_CONTROL_FLOW:
            row, _ = node.start_point
            control_flow.append(
                {
                    "kind": node.type,
                    "snippet_line": row + 1,
                    "file_line": _absolute_line(line_offset, row),
                    "excerpt": source_lines[row][:200] if row < len(source_lines) else "",
                }
            )
        if node.type in ASSIGNMENT_NODES and len(assignments) < MAX_ASSIGNMENTS:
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

    if visited >= MAX_AST_NODES:
        errors.append(
            {
                "kind": "analysis_limit",
                "snippet_line": None,
                "file_line": None,
                "column": None,
                "excerpt": "Phân tích dừng ở giới hạn nút AST.",
            }
        )

    syntax_valid = not tree.root_node.has_error and visited < MAX_AST_NODES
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
        "issues": issues[:MAX_ISSUES],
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
