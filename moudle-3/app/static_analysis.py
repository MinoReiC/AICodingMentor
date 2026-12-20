from __future__ import annotations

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
            "symbols": [],
            "control_flow": [],
            "assignments": [],
        }

    tree = get_parser(parser_language).parse(source.encode("utf-8"))
    source_lines = source.splitlines()
    errors: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []
    control_flow: list[dict[str, Any]] = []
    assignments: list[dict[str, Any]] = []
    stack = [tree.root_node]
    visited = 0

    while stack and visited < 10000:
        node = stack.pop()
        visited += 1
        if node.type == "ERROR" or node.is_missing:
            row, column = node.start_point
            errors.append(
                {
                    "kind": "missing_node" if node.is_missing else "syntax_error",
                    "snippet_line": row + 1,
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

    return {
        "language": normalized,
        "supported": True,
        "syntax_valid": not tree.root_node.has_error and visited < 10000,
        "errors": errors[:20],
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
    }
