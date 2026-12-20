
from tree_sitter import Node

from ai_engine.services.analysis.semantic.references.base_reference_extractor import (
    BaseReferenceExtractor,
)


class JavaReferenceExtractor(BaseReferenceExtractor):
    def __init__(self) -> None:
        super().__init__("java")

    def _is_reference(self, node: Node) -> bool:
        return node.type in {"identifier", "type_identifier"}

    def _should_include(self, node: Node, source: str) -> bool:
        parent = node.parent

        if parent is None:
            return False

        declaration_types = {
            "class_declaration",
            "interface_declaration",
            "enum_declaration",
            "method_declaration",
            "constructor_declaration",
            "variable_declarator",
            "formal_parameter",
            "spread_parameter",
            "catch_formal_parameter",
            "type_parameter",
            "record_declaration",
        }

        # Names declared by a class, method, variable, etc.
        if parent.type in declaration_types:
            if self._is_field_name(node, "name"):
                return False

        # Method invocation name: obj.calculate(), calculate() .
        if parent.type == "method_invocation":
            if self._is_field_name(node, "name"):
                return False

        # Field name in obj.value is a member name, not a variable.
        if parent.type == "field_access":
            if self._is_field_name(node, "field"):
                return False

        # Labels are not variable references.
        if parent.type in {"labeled_statement", "break_statement",
                           "continue_statement"}:
            if self._is_field_name(node, "label"):
                return False

        # Package and import declarations are handled separately.
        if self._has_ancestor_type(
            node,
            {"package_declaration", "import_declaration"},
            max_depth=5,
        ):
            return False

        return True
