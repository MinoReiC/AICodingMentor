
from tree_sitter import Node

from ai_engine.services.analysis.semantic.references.base_reference_extractor import (
    BaseReferenceExtractor,
)


class CppReferenceExtractor(BaseReferenceExtractor):
    def __init__(self) -> None:
        super().__init__("cpp")

    def _is_reference(self, node: Node) -> bool:
        return node.type in {
            "identifier",
            "type_identifier",
            "namespace_identifier",
        }

    def _should_include(self, node: Node, source: str) -> bool:
        parent = node.parent

        if parent is None:
            return False

        # Names declared by functions, classes, variables, aliases, etc.
        declaration_types = {
            "function_declarator",
            "class_specifier",
            "struct_specifier",
            "union_specifier",
            "enum_specifier",
            "declarator",
            "init_declarator",
            "parameter_declaration",
            "type_definition",
            "namespace_definition",
            "alias_declaration",
            "template_type",
        }

        if parent.type in declaration_types:
            if self._is_field_name(node, "declarator"):
                return False
            if self._is_field_name(node, "name"):
                return False

        # Member name in obj.member is not a standalone variable.
        if node.type == "field_identifier":
            return False

        # Field designators and labels.
        if parent.type in {
            "field_declaration",
            "case_statement",
            "labeled_statement",
        }:
            if self._is_field_name(node, "declarator"):
                return False
            if self._is_field_name(node, "label"):
                return False

        # Namespace declaration name is a declaration.
        if parent.type == "namespace_definition":
            if self._is_field_name(node, "name"):
                return False

        # Include paths are not identifier references.
        if self._has_ancestor_type(
            node,
            {"preproc_include", "preproc_def", "preproc_function_def"},
            max_depth=5,
        ):
            return False

        return True
