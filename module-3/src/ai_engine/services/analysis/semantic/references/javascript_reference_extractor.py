
from tree_sitter import Node

from ai_engine.services.analysis.semantic.references.base_reference_extractor import (
    BaseReferenceExtractor,
)


class JavaScriptReferenceExtractor(BaseReferenceExtractor):
    def __init__(self) -> None:
        super().__init__("javascript")

    def _is_reference(self, node: Node) -> bool:
        return node.type == "identifier"

    def _should_include(self, node: Node, source: str) -> bool:
        parent = node.parent

        if parent is None:
            return False

        # Declaration names.
        declaration_types = {
            "function_declaration",
            "generator_function_declaration",
            "class_declaration",
            "variable_declarator",
            "function_expression",
            "class",
        }

        if parent.type in declaration_types:
            if self._is_field_name(node, "name"):
                return False

        # Parameters are declarations.
        if self._has_ancestor_type(
            node,
            {
                "formal_parameters",
                "required_parameter",
                "optional_parameter",
                "rest_pattern",
            },
            max_depth=3,
        ):
            return False

        # Assignment left-hand side is a write, not a read.
        if parent.type in {
            "assignment_expression",
            "augmented_assignment_expression",
        }:
            if self._is_field_name(node, "left"):
                return False

        # Non-computed property name: obj.name.
        if parent.type == "member_expression":
            if self._is_field_name(node, "property"):
                return False

        # Object literal key: { name: value }.
        if parent.type == "pair":
            if self._is_field_name(node, "key"):
                return False

        # Method/property declaration names.
        if parent.type in {
            "method_definition",
            "public_field_definition",
        }:
            if self._is_field_name(node, "name"):
                return False

        # Import declarations are not ordinary references.
        if self._has_ancestor_type(
            node,
            {"import_statement", "import_clause"},
            max_depth=5,
        ):
            return False

        # Labels are not variable references.
        if parent.type in {"labeled_statement", "break_statement",
                           "continue_statement"}:
            if self._is_field_name(node, "label"):
                return False

        return True
