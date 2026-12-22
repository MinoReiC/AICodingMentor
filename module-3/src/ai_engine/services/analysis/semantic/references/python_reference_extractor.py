
import builtins

from tree_sitter import Node

from ai_engine.services.analysis.semantic.references.base_reference_extractor import (
    BaseReferenceExtractor,
)


class PythonReferenceExtractor(BaseReferenceExtractor):
    BUILTIN_NAMES = frozenset(builtins.__dict__)

    DECLARATION_TYPES = {
        "function_definition",
        "class_definition",
        "parameters",
        "default_parameter",
        "typed_default_parameter",
        "typed_parameter",
        "assignment",
        "augmented_assignment",
        "named_expression",
        "for_statement",
        "as_pattern",
        "except_clause",
        "import_statement",
        "import_from_statement",
    }

    def __init__(self) -> None:
        super().__init__("python")

    def _is_reference(self, node: Node) -> bool:
        return node.type == "identifier"

    def _should_include(self, node: Node, source: str) -> bool:
        parent = node.parent

        if parent is None:
            return False

        # Function/class declaration names.
        if parent.type in {"function_definition", "class_definition"}:
            if self._is_field_name(node, "name"):
                return False

        # Function parameters are declarations, not references.
        if self._has_ancestor_type(
            node,
            {
                "parameters",
                "default_parameter",
                "typed_default_parameter",
                "typed_parameter",
            },
            max_depth=3,
        ):
            return False

        # Assignment targets are declarations or writes.
        if parent.type in {
            "assignment",
            "augmented_assignment",
            "named_expression",
        }:
            if self._is_field_name(node, "left") or self._is_field_name(
                node, "name"
            ):
                return False

        # Loop target.
        if parent.type == "for_statement":
            if self._is_field_name(node, "left"):
                return False

        # Import aliases and imported names are declarations.
        if self._has_ancestor_type(
            node,
            {"import_statement", "import_from_statement"},
            max_depth=3,
        ):
            return False

        # Attribute name in obj.attribute is not a variable reference.
        if parent.type == "attribute" and self._is_field_name(
            node, "attribute"
        ):
            return False

        # Keyword argument labels are not variable references.
        if parent.type == "keyword_argument" and self._is_field_name(
            node, "name"
        ):
            return False

        # Named function/class pattern bindings.
        if parent.type == "as_pattern" and self._is_field_name(
            node, "alias"
        ):
            return False

        return True
