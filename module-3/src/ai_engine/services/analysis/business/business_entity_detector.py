
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import (
    CodeLocation,
    SupportedLanguage,
)
from ai_engine.services.analysis.analyzers.location_mapper import (
    LocationMapper,
)


BusinessEntityKind = Literal[
    "domain_entity",
    "value_object",
    "business_object",
]


@dataclass(frozen=True)
class BusinessAttribute:
    name: str
    location: CodeLocation
    type_hint: str | None = None


@dataclass(frozen=True)
class BusinessBehavior:
    name: str
    location: CodeLocation
    signature: str | None = None


@dataclass(frozen=True)
class BusinessEntityEvidence:
    category: str
    description: str
    location: CodeLocation


@dataclass
class BusinessEntity:
    name: str
    qualified_name: str
    kind: BusinessEntityKind
    location: CodeLocation
    attributes: list[BusinessAttribute] = field(default_factory=list)
    behaviors: list[BusinessBehavior] = field(default_factory=list)
    evidence: list[BusinessEntityEvidence] = field(default_factory=list)
    confidence: float = 0.0


@dataclass
class BusinessEntityDetectionResult:
    language: SupportedLanguage
    entities: list[BusinessEntity] = field(default_factory=list)
    analysis_limitations: list[str] = field(default_factory=list)

    @property
    def total_entities(self) -> int:
        return len(self.entities)

    @property
    def has_entities(self) -> bool:
        return bool(self.entities)


class BusinessEntityDetector:
    """
    Detect business-oriented classes using Tree-sitter AST.

    This analyzer uses transparent structural heuristics.
    It does not execute source code or infer runtime behavior.
    """

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    CLASS_NODES = {
        "class_definition",
        "class_declaration",
        "class_specifier",
        "struct_specifier",
    }

    METHOD_NODES = {
        "function_definition",
        "method_declaration",
        "method_definition",
        "constructor_declaration",
    }

    TECHNICAL_NAMES = {
        "logger",
        "databaseconnection",
        "dbconnection",
        "httpclient",
        "restclient",
        "socketclient",
        "server",
        "serverconnection",
        "connectionpool",
        "repository",
        "controller",
        "middleware",
        "router",
        "serializer",
        "deserializer",
        "factory",
        "builder",
        "manager",
        "handler",
        "adapter",
        "configuration",
        "config",
        "settings",
        "utility",
        "utils",
        "helper",
    }

    BUSINESS_TERMS = {
        "user",
        "customer",
        "client",
        "order",
        "product",
        "item",
        "invoice",
        "payment",
        "account",
        "employee",
        "student",
        "teacher",
        "course",
        "enrollment",
        "booking",
        "reservation",
        "shipment",
        "subscription",
        "transaction",
        "cart",
        "warehouse",
        "supplier",
        "department",
        "address",
        "person",
    }

    BUSINESS_ATTRIBUTES = {
        "name",
        "email",
        "phone",
        "address",
        "price",
        "quantity",
        "amount",
        "status",
        "total",
        "balance",
        "description",
        "created_at",
        "updated_at",
        "birth_date",
        "date",
        "identifier",
        "id",
        "code",
        "number",
        "salary",
        "role",
        "type",
    }

    BUSINESS_BEHAVIORS = {
        "calculate_total",
        "calculate_price",
        "apply_discount",
        "validate",
        "validate_order",
        "checkout",
        "cancel",
        "confirm",
        "approve",
        "reject",
        "pay",
        "refund",
        "transfer",
        "enroll",
        "register",
        "reserve",
        "book",
        "ship",
        "deliver",
        "activate",
        "deactivate",
        "change_status",
        "update_balance",
    }

    def __init__(self, language: str) -> None:
        if language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        self._language: SupportedLanguage = language
        self._pack = Pack.default()
        self._parser = self._pack.parser(language)

    @property
    def language(self) -> SupportedLanguage:
        return self._language

    def analyze(
        self,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> BusinessEntityDetectionResult:

        if line_offset < 1:
            raise ValueError("line_offset must be >= 1")

        result = BusinessEntityDetectionResult(
            language=self.language,
        )

        if not code or not code.strip():
            result.analysis_limitations.append(
                "Empty source code."
            )
            return result

        source = code.encode("utf-8")

        try:
            tree = self._parser.parse(source)
        except Exception as exc:
            result.analysis_limitations.append(
                f"Parser error: {type(exc).__name__}: {exc}"
            )
            return result

        mapper = LocationMapper(
            source=source,
            line_offset=line_offset,
        )

        self._source = source
        self._mapper = mapper
        self._relative_path = relative_path

        self._visit_classes(
            tree.root_node,
            result,
            parent_scope=None,
        )

        if tree.root_node.has_error:
            result.analysis_limitations.append(
                "Source contains syntax errors; "
                "some entities may not have been detected."
            )

        result.analysis_limitations.append(
            "Business entity detection uses structural heuristics "
            "and does not guarantee domain correctness."
        )

        return result

    def _visit_classes(
        self,
        node,
        result: BusinessEntityDetectionResult,
        parent_scope: str | None,
    ) -> None:

        current_scope = parent_scope

        if node.type in self.CLASS_NODES:
            entity = self._analyze_class(
                node,
                parent_scope,
            )

            name = self._extract_class_name(node)

            if entity is not None:
                result.entities.append(entity)

            if name:
                current_scope = (
                    f"{parent_scope}.{name}"
                    if parent_scope
                    else name
                )

        for child in node.children:
            self._visit_classes(
                child,
                result,
                current_scope,
            )

    def _analyze_class(
        self,
        node,
        parent_scope: str | None,
    ) -> BusinessEntity | None:

        name = self._extract_class_name(node)

        if not name:
            return None

        normalized_name = self._normalize(name)

        if normalized_name in self.TECHNICAL_NAMES:
            return None

        attributes = self._extract_attributes(node)
        behaviors = self._extract_behaviors(node)

        evidence: list[BusinessEntityEvidence] = []

        class_location = self._location(node)

        name_terms = set(
            re.findall(
                r"[a-z]+",
                self._split_name(name).lower(),
            )
        )

        if name_terms & self.BUSINESS_TERMS:
            evidence.append(
                BusinessEntityEvidence(
                    category="business_name",
                    description=(
                        "Class name contains a recognized "
                        "business-domain term."
                    ),
                    location=class_location,
                )
            )

        business_attributes = [
            attribute
            for attribute in attributes
            if self._normalize(attribute.name)
            in self.BUSINESS_ATTRIBUTES
        ]

        for attribute in business_attributes:
            evidence.append(
                BusinessEntityEvidence(
                    category="business_attribute",
                    description=(
                        f"Attribute '{attribute.name}' "
                        "matches a business data concept."
                    ),
                    location=attribute.location,
                )
            )

        business_behaviors = [
            behavior
            for behavior in behaviors
            if self._normalize(behavior.name)
            in self.BUSINESS_BEHAVIORS
        ]

        for behavior in business_behaviors:
            evidence.append(
                BusinessEntityEvidence(
                    category="business_behavior",
                    description=(
                        f"Method '{behavior.name}' "
                        "matches a business operation."
                    ),
                    location=behavior.location,
                )
            )

        categories = {
            item.category
            for item in evidence
        }

        if len(categories) < 2:
            return None

        score = min(
            1.0,
            0.4
            + 0.2 * ("business_name" in categories)
            + 0.2 * ("business_attribute" in categories)
            + 0.2 * ("business_behavior" in categories),
        )

        kind: BusinessEntityKind = (
            "domain_entity"
            if "business_name" in categories
            else "business_object"
        )

        qualified_name = (
            f"{parent_scope}.{name}"
            if parent_scope
            else name
        )

        return BusinessEntity(
            name=name,
            qualified_name=qualified_name,
            kind=kind,
            location=class_location,
            attributes=attributes,
            behaviors=behaviors,
            evidence=evidence,
            confidence=round(score, 2),
        )

    def _extract_class_name(self, node) -> str | None:
        name_node = node.child_by_field_name("name")

        if name_node is None and node.type in {
            "class_specifier",
            "struct_specifier",
        }:
            name_node = self._find_identifier(node)

        return self._text(name_node)

    def _get_class_body(self, class_node):
        body = class_node.child_by_field_name("body")

        if body is not None:
            return body

        body_types = {
            "block",
            "declaration_list",
            "field_declaration_list",
        }

        for child in class_node.named_children:
            if child.type in body_types:
                return child

        return None

    def _extract_attributes(self, class_node):
        attributes: list[BusinessAttribute] = []
        seen: set[tuple[str, int]] = set()

        body = self._get_class_body(class_node)

        if body is None:
            return attributes

        def add_attribute(name_node, type_hint=None):
            if name_node is None:
                return

            name = self._text(name_node)

            if not name or not re.match(
                r"^[A-Za-z_$][A-Za-z0-9_$]*$",
                name,
            ):
                return

            key = (name, name_node.start_byte)

            if key in seen:
                return

            seen.add(key)

            attributes.append(
                BusinessAttribute(
                    name=name,
                    location=self._location(name_node),
                    type_hint=type_hint,
                )
            )

        for node in body.named_children:

            # Python class-level attributes.
            if self._language == "python":
                if node.type in {
                    "assignment",
                    "annotated_assignment",
                }:
                    name_node = node.child_by_field_name("left")
                    type_node = node.child_by_field_name("type")

                    add_attribute(
                        name_node,
                        self._text(type_node),
                    )

                elif node.type == "expression_statement":
                    for child in node.named_children:
                        if child.type not in {
                            "assignment",
                            "annotated_assignment",
                        }:
                            continue

                        name_node = child.child_by_field_name("left")
                        type_node = child.child_by_field_name("type")

                        add_attribute(
                            name_node,
                            self._text(type_node),
                        )

                # Python instance attributes are extracted from __init__.
                if node.type == "function_definition":
                    method_name = self._text(
                        node.child_by_field_name("name")
                    )

                    if method_name == "__init__":
                        self._extract_python_instance_attributes(
                            node,
                            add_attribute,
                        )

                continue

            # Java fields.
            if self._language == "java":
                if node.type != "field_declaration":
                    continue

                type_node = node.child_by_field_name("type")
                type_hint = self._text(type_node)

                for child in node.named_children:
                    if child.type != "variable_declarator":
                        continue

                    add_attribute(
                        child.child_by_field_name("name"),
                        type_hint,
                    )

                continue

            # C++ fields.
            if self._language == "cpp":
                if node.type != "field_declaration":
                    continue

                type_node = node.child_by_field_name("type")
                type_hint = self._text(type_node)

                # In tree-sitter-cpp, a simple field such as
                # std::string name; has a direct field_identifier.
                field_node = next(
                    (
                        child
                        for child in node.named_children
                        if child.type == "field_identifier"
                    ),
                    None,
                )

                if field_node is not None:
                    add_attribute(field_node, type_hint)
                    continue

                # Handle declarators with pointers, arrays, etc.
                declarators = [
                    child
                    for child in node.named_children
                    if child.type == "field_declarator"
                ]

                for declarator in declarators:
                    name_node = self._find_identifier(declarator)
                    add_attribute(name_node, type_hint)

                continue

            # JavaScript class fields.
            if self._language == "javascript":
                if node.type != "public_field_definition":
                    continue

                name_node = node.child_by_field_name("name")
                value_node = node.child_by_field_name("value")

                add_attribute(
                    name_node,
                    value_node.type if value_node is not None else None,
                )

        return attributes

    def _extract_python_instance_attributes(
        self,
        init_node,
        add_attribute,
    ) -> None:
        body = init_node.child_by_field_name("body")

        if body is None:
            return

        stack = list(body.named_children)

        while stack:
            node = stack.pop()

            if node.type in {
                "assignment",
                "annotated_assignment",
            }:
                target = (
                    node.child_by_field_name("left")
                    or node.child_by_field_name("target")
                )

                type_node = node.child_by_field_name("type")
                type_hint = self._text(type_node)

                if target is not None and target.type == "attribute":
                    name_node = target.child_by_field_name("attribute")

                    add_attribute(
                        name_node,
                        type_hint,
                    )

            stack.extend(node.named_children)

    def _extract_behaviors(self, class_node):
        behaviors: list[BusinessBehavior] = []

        body = self._get_class_body(class_node)

        if body is None:
            return behaviors

        for node in body.named_children:
            if node.type not in self.METHOD_NODES:
                continue

            name_node = self._extract_method_name(node)

            if name_node is None:
                continue

            name = self._text(name_node)

            if not name:
                continue

            signature_end = (
                node.child_by_field_name("body")
                or node.child_by_field_name("block")
            )

            signature = self._source[
                node.start_byte:
                (
                    signature_end.start_byte
                    if signature_end is not None
                    else node.end_byte
                )
            ].decode(
                "utf-8",
                errors="replace",
            ).strip()

            behaviors.append(
                BusinessBehavior(
                    name=name,
                    location=self._location(name_node),
                    signature=signature[:500],
                )
            )

        return behaviors

    def _extract_method_name(self, method_node):
        name_node = method_node.child_by_field_name("name")

        if name_node is not None:
            return name_node

        if self._language == "cpp":
            declarator = method_node.child_by_field_name("declarator")

            if declarator is not None:
                return self._find_identifier(declarator)

            return self._find_identifier(method_node)

        return None

    def _find_identifier(self, node):
        stack = [node]

        while stack:
            current = stack.pop()

            if current.type in {
                "field_identifier",
                "identifier",
                "type_identifier",
            }:
                return current

            stack.extend(reversed(current.children))

        return None

    def _location(self, node) -> CodeLocation:
        return self._mapper.to_code_location(
            start_point=node.start_point,
            end_point=node.end_point,
            relative_path=self._relative_path,
        )

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"[^a-z0-9]", "", value.lower())

    @staticmethod
    def _split_name(value: str) -> str:
        value = re.sub(
            r"([a-z0-9])([A-Z])",
            r"\1 \2",
            value,
        )
        return value.replace("_", " ")

    @staticmethod
    def _text(node) -> str | None:
        if node is None or node.text is None:
            return None

        value = node.text.decode(
            "utf-8",
            errors="replace",
        ).strip()

        return value or None
