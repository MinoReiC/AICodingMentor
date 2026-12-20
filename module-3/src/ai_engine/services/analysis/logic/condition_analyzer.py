
from __future__ import annotations

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation

from .condition_analysis import (
    ConditionAnalysisResult,
    ConditionExpression,
    ConditionType,
)


class ConditionAnalyzer:
    """Extract and classify condition expressions using Tree-sitter."""

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    COMPARISON_NODE_TYPES = {
        "comparison_operator",
        "binary_expression",
        "binary_expression",
    }

    LOGICAL_NODE_TYPES = {
        "boolean_operator",
        "binary_expression",
        "logical_expression",
    }

    UNARY_NODE_TYPES = {
        "not_operator",
        "unary_expression",
    }

    CONDITION_FIELD_NAMES = {
        "if_statement": ("condition",),
        "elif_clause": ("condition",),
        "while_statement": ("condition",),
        "for_statement": ("condition",),
        "conditional_expression": ("condition",),
        "ternary_expression": ("condition",),
    }

    def __init__(self) -> None:
        self.pack = Pack.default()
        self._next_id = 1

    def analyze(
        self,
        source: str,
        language: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> ConditionAnalysisResult:

        normalized_language = language.strip().lower()

        if normalized_language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")

        if line_offset < 1:
            raise ValueError(
                "line_offset must be greater than or equal to 1"
            )

        if not source or not source.strip():
            return ConditionAnalysisResult()

        parser = self.pack.parser(normalized_language)
        source_bytes = source.encode("utf-8")
        tree = parser.parse(source_bytes)

        self._next_id = 1

        conditions: list[ConditionExpression] = []

        self._visit(
            node=tree.root_node,
            source_bytes=source_bytes,
            language=normalized_language,
            relative_path=relative_path,
            line_offset=line_offset,
            conditions=conditions,
            parent_id=None,
        )

        return ConditionAnalysisResult(
            conditions=sorted(
                conditions,
                key=lambda item: (
                    item.location.start_line,
                    item.location.start_column,
                    item.location.end_line,
                    item.location.end_column,
                ),
            )
        )

    def _visit(
        self,
        node: Node,
        source_bytes: bytes,
        language: str,
        relative_path: str | None,
        line_offset: int,
        conditions: list[ConditionExpression],
        parent_id: str | None,
    ) -> None:

        condition_node = self._get_condition_node(node)

        if condition_node is not None:
            self._extract_expression_tree(
                node=condition_node,
                source_bytes=source_bytes,
                relative_path=relative_path,
                line_offset=line_offset,
                conditions=conditions,
                parent_id=parent_id,
            )

            # Avoid extracting the same condition again when visiting
            # its children through the ordinary AST traversal.
            condition_id = (
                conditions[-1].condition_id
                if conditions else parent_id
            )

            for child in node.children:
                if child.id == condition_node.id:
                    continue

                self._visit(
                    child,
                    source_bytes,
                    language,
                    relative_path,
                    line_offset,
                    conditions,
                    parent_id,
                )

            return

        for child in node.children:
            self._visit(
                child,
                source_bytes,
                language,
                relative_path,
                line_offset,
                conditions,
                parent_id,
            )

    def _extract_expression_tree(
        self,
        node: Node,
        source_bytes: bytes,
        relative_path: str | None,
        line_offset: int,
        conditions: list[ConditionExpression],
        parent_id: str | None,
    ) -> None:

        condition_type = self._detect_condition_type(node)

        current_id = parent_id

        if condition_type is not None:
            expression = self._node_text(node, source_bytes)

            condition = ConditionExpression(
                condition_type=condition_type,
                location=self._location(
                    node,
                    relative_path,
                    line_offset,
                ),
                expression=expression,
                operator=self._extract_operator(
                    node,
                    source_bytes,
                    condition_type,
                ),
                operands=self._extract_operands(
                    node,
                    source_bytes,
                ),
                parent_id=parent_id,
                condition_id=f"condition_{self._next_id}",
                is_constant=self._is_boolean_literal(
                    expression.strip()
                ),
                constant_value=self._boolean_value(
                    expression.strip()
                ),
            )

            self._next_id += 1
            conditions.append(condition)
            current_id = condition.condition_id

        for child in node.named_children:
            self._extract_expression_tree(
                child,
                source_bytes,
                relative_path,
                line_offset,
                conditions,
                current_id,
            )

    def _get_condition_node(self, node: Node) -> Node | None:

        field_names = self.CONDITION_FIELD_NAMES.get(
            node.type,
            (),
        )

        for field_name in field_names:
            condition = node.child_by_field_name(field_name)

            if condition is not None:
                return condition

        # Some grammars use condition_clause or named children.
        if node.type in {
            "if_statement",
            "while_statement",
        }:
            for child in node.named_children:
                if child.type in {
                    "parenthesized_expression",
                    "comparison_operator",
                    "boolean_operator",
                    "binary_expression",
                }:
                    return child

        return None

    @staticmethod
    def _detect_condition_type(
        node: Node,
    ) -> ConditionType | None:

        node_type = node.type

        if node_type == "comparison_operator":
            return ConditionType.COMPARISON

        if node_type in {
            "boolean_operator",
            "logical_expression",
        }:
            return ConditionType.LOGICAL

        if node_type in {
            "not_operator",
        }:
            return ConditionType.UNARY

        if node_type == "unary_expression":
            return ConditionType.UNARY

        if node_type in {
            "true",
            "false",
        }:
            return ConditionType.BOOLEAN_LITERAL

        if node.type == "binary_expression":
            operator = ConditionAnalyzer._operator_text(node)

            if operator in {
                "==", "!=", ">", "<", ">=", "<=",
                "&&", "||", "&", "|",
            }:
                if operator in {"&&", "||"}:
                    return ConditionType.LOGICAL

                if operator in {"&", "|"}:
                    return ConditionType.LOGICAL

                return ConditionType.COMPARISON

        return None

    @staticmethod
    def _operator_text(node: Node) -> str | None:

        for child in node.children:
            if not child.is_named:
                return child.type

        return None

    @classmethod
    def _extract_operator(
        cls,
        node: Node,
        source_bytes: bytes,
        condition_type: ConditionType,
    ) -> str | None:

        if condition_type == ConditionType.BOOLEAN_LITERAL:
            return None

        for child in node.children:
            if not child.is_named:
                return cls._node_text(
                    child,
                    source_bytes,
                ).strip()

        return None

    @staticmethod
    def _extract_operands(
        node: Node,
        source_bytes: bytes,
    ) -> list[str]:

        return [
            ConditionAnalyzer._node_text(
                child,
                source_bytes,
            ).strip()
            for child in node.named_children
        ]

    @staticmethod
    def _is_boolean_literal(expression: str) -> bool:
        return expression in {
            "True",
            "False",
            "true",
            "false",
        }

    @staticmethod
    def _boolean_value(expression: str) -> bool | None:

        if expression in {"True", "true"}:
            return True

        if expression in {"False", "false"}:
            return False

        return None

    @staticmethod
    def _node_text(
        node: Node,
        source_bytes: bytes,
    ) -> str:

        return source_bytes[
            node.start_byte:node.end_byte
        ].decode("utf-8", errors="replace")

    @staticmethod
    def _location(
        node: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> CodeLocation:

        return CodeLocation(
            relative_path=relative_path,
            start_line=node.start_point.row + line_offset,
            start_column=node.start_point.column,
            end_line=node.end_point.row + line_offset,
            end_column=node.end_point.column,
        )
