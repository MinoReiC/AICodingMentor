
from ai_engine.schemas.code_analysis import (
    CodeLocation,
    CodeSymbol,
    SupportedLanguage,
)

from .location_mapper import LocationMapper


class AstSymbolExtractor:
    """
    Extract structural symbols from an existing Tree-sitter AST.

    Supported symbol categories:
    - class
    - function
    - method
    - variable
    - parameter

    This component does not perform type checking or
    determine whether a symbol is semantically valid.
    """

    CLASS_NODES = {
        "class_definition",       # Python
        "class_declaration",      # Java, JavaScript
        "interface_declaration",  # Java
        "enum_declaration",       # Java, JavaScript
        "class_specifier",        # C++
        "struct_specifier",       # C++
    }

    FUNCTION_NODES = {
        "function_definition",    # Python, C++
        "function_declaration",   # JavaScript
        "method_declaration",     # Java
        "constructor_declaration",
        "method_definition",      # JavaScript
    }

    VARIABLE_NODES = {
        "variable_declarator",    # Java, JavaScript
        "init_declarator",        # C++
    }

    PARAMETER_NODES = {
        "parameters",
        "formal_parameters",
        "formal_parameter",
        "spread_parameter",
        "required_parameter",
        "optional_parameter",
        "parameter_declaration",
        "typed_parameter",
        "default_parameter",
        "catch_formal_parameter",
    }

    def extract(
        self,
        root_node,
        source: bytes,
        language: SupportedLanguage,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> list[CodeSymbol]:

        self._source = source
        self._language = language
        self._mapper = LocationMapper(
            source=source,
            line_offset=line_offset,
        )
        self._relative_path = relative_path
        self._symbols: list[CodeSymbol] = []

        self._visit(
            node=root_node,
            parent_scope=None,
        )

        return self._symbols

    def _visit(
        self,
        node,
        parent_scope: str | None,
    ) -> None:

        symbol = self._build_symbol(
            node=node,
            parent_scope=parent_scope,
        )

        current_scope = parent_scope

        if symbol is not None:
            self._symbols.append(symbol)

            if symbol.kind in {"class", "function", "method"}:
                current_scope = symbol.qualified_name

        if self._language == "python" and node.type == "for_statement":
            self._symbols.extend(
                self._build_python_for_targets(
                    node=node,
                    parent_scope=parent_scope,
                )
            )

        for child in node.children:
            self._visit(
                node=child,
                parent_scope=current_scope,
            )

    def _build_symbol(
        self,
        node,
        parent_scope: str | None,
    ) -> CodeSymbol | None:

        node_type = node.type

        if node_type in self.CLASS_NODES:
            kind = "class"

        elif node_type in self.FUNCTION_NODES:
            if node_type in {
                "method_declaration",
                "constructor_declaration",
                "method_definition",
            }:
                kind = "method"
            elif parent_scope is not None:
                kind = "method"
            else:
                kind = "function"

        elif node_type in self.VARIABLE_NODES:
            kind = "variable"

        elif node_type in self.PARAMETER_NODES:
            if node_type in {"parameters", "formal_parameters"}:
                return None

            kind = "parameter"

        elif (
            self._language == "python"
            and node_type == "identifier"
            and node.parent is not None
            and node.parent.type == "parameters"
        ):
            kind = "parameter"

        elif (
            self._language == "python"
            and node_type in {
                "assignment",
                "annotated_assignment",
                "augmented_assignment",
            }
        ):
            return self._build_python_assignment(
                node=node,
                parent_scope=parent_scope,
            )

        else:
            return None

        name = self._extract_name(node)

        if not name:
            return None

        qualified_name = (
            f"{parent_scope}.{name}"
            if parent_scope
            else name
        )

        location = self._create_location(node)

        signature = None
        if kind in {"class", "function", "method"}:
            signature = self._extract_signature(node)

        return CodeSymbol(
            name=name,
            kind=kind,
            qualified_name=qualified_name,
            parent_symbol=parent_scope,
            signature=signature,
            location=location,
        )

    def _build_python_assignment(
        self,
        node,
        parent_scope: str | None,
    ) -> CodeSymbol | None:

        left_node = (
            node.child_by_field_name("left")
            or node.child_by_field_name("name")
        )

        if left_node is None:
            return None

        if left_node.type != "identifier":
            return None

        name = self._node_text(left_node)

        if not name:
            return None

        qualified_name = (
            f"{parent_scope}.{name}"
            if parent_scope
            else name
        )

        return CodeSymbol(
            name=name,
            kind="variable",
            qualified_name=qualified_name,
            parent_symbol=parent_scope,
            location=self._create_location(left_node),
        )

    def _build_python_for_targets(
        self,
        node,
        parent_scope: str | None,
    ) -> list[CodeSymbol]:
        target = node.child_by_field_name("left")
        if target is None:
            return []

        targets = []
        stack = [target]
        while stack:
            current = stack.pop()
            if current.type == "identifier":
                targets.append(current)
            elif current.type in {
                "pattern_list",
                "tuple_pattern",
                "list_pattern",
            }:
                stack.extend(reversed(current.named_children))

        symbols = []
        for target in targets:
            name = self._node_text(target)
            if not name:
                continue

            symbols.append(
                CodeSymbol(
                    name=name,
                    kind="variable",
                    qualified_name=(
                        f"{parent_scope}.{name}" if parent_scope else name
                    ),
                    parent_symbol=parent_scope,
                    location=self._create_location(target),
                )
            )

        return symbols

    def _extract_name(self, node) -> str | None:
        """
        Prefer Tree-sitter's named 'name' field.

        Some grammars, especially C++, put the function name
        inside a nested declarator. A conservative fallback
        searches for the first identifier-like node.
        """

        name_node = node.child_by_field_name("name")

        if name_node is not None:
            return self._node_text(name_node)

        if node.type == "init_declarator":
            declarator = node.child_by_field_name("declarator")
            if declarator is not None:
                return self._find_identifier(declarator)

        if node.type == "function_definition":
            declarator = node.child_by_field_name("declarator")
            if declarator is not None:
                return self._find_identifier(declarator)

        return self._find_identifier(node)

    def _find_identifier(self, node) -> str | None:
        identifier_types = {
            "identifier",
            "type_identifier",
            "field_identifier",
        }

        stack = [node]

        while stack:
            current = stack.pop()

            if current.type in identifier_types:
                return self._node_text(current)

            # Do not accidentally use a parameter name as
            # the name of a function or variable.
            if current.type in {
                "parameter_list",
                "parameters",
                "formal_parameters",
                "argument_list",
            }:
                continue

            stack.extend(reversed(current.children))

        return None

    def _extract_signature(self, node) -> str | None:
        """
        Extract the declaration header, excluding the body
        where the grammar exposes a body field.
        """

        body_node = node.child_by_field_name("body")

        if body_node is not None:
            end_byte = body_node.start_byte
        else:
            # Abstract methods or declarations without bodies.
            end_byte = node.end_byte

        signature_bytes = self._source[
            node.start_byte:end_byte
        ]

        signature = signature_bytes.decode(
            "utf-8",
            errors="replace",
        ).strip()

        if not signature:
            return None

        if len(signature) > 500:
            signature = signature[:497] + "..."

        return signature

    def _create_location(self, node) -> CodeLocation:
        return self._mapper.to_code_location(
            start_point=node.start_point,
            end_point=node.end_point,
            relative_path=self._relative_path,
        )

    def _node_text(self, node) -> str | None:
        if node is None or node.text is None:
            return None

        value = node.text.decode(
            "utf-8",
            errors="replace",
        ).strip()

        return value or None
