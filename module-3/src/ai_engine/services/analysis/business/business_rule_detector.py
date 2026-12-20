
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from ai_engine.schemas.code_analysis import (
    CodeLocation,
    SupportedLanguage,
)
from ai_engine.services.analysis.logic.condition_analyzer import (
    ConditionAnalyzer,
)
from ai_engine.services.analysis.logic.condition_analysis import (
    ConditionType,
)


BusinessRuleType = Literal[
    "age_restriction",
    "minimum_value",
    "maximum_value",
    "positive_quantity",
    "sufficient_balance",
    "status_constraint",
    "date_constraint",
    "existence_requirement",
    "business_threshold",
]


@dataclass(frozen=True)
class BusinessRuleEvidence:
    category: str
    description: str


@dataclass
class BusinessRule:
    rule_id: str
    rule_type: BusinessRuleType
    expression: str
    operator: str | None
    operands: list[str]
    location: CodeLocation
    context: str | None = None
    evidence: list[BusinessRuleEvidence] = field(
        default_factory=list
    )
    confidence: float = 0.0


@dataclass
class BusinessRuleDetectionResult:
    language: SupportedLanguage
    rules: list[BusinessRule] = field(default_factory=list)
    analysis_limitations: list[str] = field(default_factory=list)

    @property
    def total_rules(self) -> int:
        return len(self.rules)

    @property
    def has_rules(self) -> bool:
        return bool(self.rules)


class BusinessRuleDetector:
    """
    Detect business-oriented rules from condition expressions.

    ConditionAnalyzer handles AST condition extraction.
    This class adds business-oriented semantic heuristics.

    It does not execute source code or guarantee domain correctness.
    """

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    AGE_TERMS = {
        "age",
        "minimum_age",
        "maximum_age",
        "birth_date",
        "date_of_birth",
    }

    QUANTITY_TERMS = {
        "quantity",
        "stock",
        "inventory",
        "available_quantity",
        "item_count",
    }

    BALANCE_TERMS = {
        "balance",
        "account_balance",
        "available_balance",
        "credit",
        "funds",
    }

    VALUE_TERMS = {
        "price",
        "total",
        "amount",
        "cost",
        "salary",
        "payment",
        "discount",
        "order_value",
        "minimum_amount",
        "maximum_amount",
    }

    STATUS_TERMS = {
        "status",
        "state",
        "payment_status",
        "order_status",
        "is_paid",
        "is_active",
        "is_approved",
        "is_verified",
        "is_cancelled",
    }

    DATE_TERMS = {
        "date",
        "deadline",
        "expiry",
        "expiration",
        "start_date",
        "end_date",
        "due_date",
        "created_at",
        "updated_at",
    }

    EXISTENCE_TERMS = {
        "user",
        "customer",
        "account",
        "order",
        "product",
        "payment",
        "address",
        "token",
        "session",
        "record",
    }

    TECHNICAL_TERMS = {
        "i",
        "j",
        "k",
        "index",
        "idx",
        "length",
        "len",
        "size",
        "capacity",
        "offset",
        "pointer",
    }

    def __init__(self) -> None:
        self._condition_analyzer = ConditionAnalyzer()

    def analyze(
        self,
        code: str,
        language: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> BusinessRuleDetectionResult:

        normalized_language = language.strip().lower()

        if normalized_language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        if line_offset < 1:
            raise ValueError("line_offset must be >= 1")

        result = BusinessRuleDetectionResult(
            language=normalized_language,
        )

        if not code or not code.strip():
            result.analysis_limitations.append(
                "Empty source code."
            )
            return result

        try:
            condition_result = self._condition_analyzer.analyze(
                source=code,
                language=normalized_language,
                relative_path=relative_path,
                line_offset=line_offset,
            )
        except Exception as exc:
            result.analysis_limitations.append(
                f"Condition analysis error: "
                f"{type(exc).__name__}: {exc}"
            )
            return result

        candidates = [
            condition
            for condition in condition_result.conditions
            if condition.condition_type in {
                ConditionType.COMPARISON,
                ConditionType.UNARY,
            }
            and not condition.is_constant
        ]

        seen: set[tuple[int, int, str]] = set()

        for condition in candidates:
            expression = (condition.expression or "").strip()

            if not expression:
                continue

            key = (
                condition.location.start_line,
                condition.location.start_column,
                expression,
            )

            if key in seen:
                continue

            seen.add(key)

            detected = self._classify_condition(
                expression=expression,
                operator=condition.operator,
                operands=condition.operands,
            )

            if detected is None:
                continue

            rule_type, evidence, confidence = detected

            result.rules.append(
                BusinessRule(
                    rule_id=f"business_rule_{len(result.rules) + 1}",
                    rule_type=rule_type,
                    expression=expression,
                    operator=condition.operator,
                    operands=condition.operands,
                    location=condition.location,
                    evidence=evidence,
                    confidence=confidence,
                )
            )

        result.rules.sort(
            key=lambda rule: (
                rule.location.start_line,
                rule.location.start_column,
            )
        )

        result.analysis_limitations.append(
            "Business rule detection uses condition-based "
            "semantic heuristics. It does not prove that a "
            "detected condition is an actual business requirement."
        )

        return result

    def _classify_condition(
        self,
        expression: str,
        operator: str | None,
        operands: list[str],
    ) -> tuple[
        BusinessRuleType,
        list[BusinessRuleEvidence],
        float,
    ] | None:

        normalized = self._normalize(expression)
        tokens = set(
            re.findall(r"[a-z][a-z0-9_]*", normalized)
        )

        if tokens & self.TECHNICAL_TERMS:
            return None

        evidence: list[BusinessRuleEvidence] = []

        def has_terms(terms: set[str]) -> bool:
            return bool(tokens & terms)

        def add_evidence(category: str, description: str):
            evidence.append(
                BusinessRuleEvidence(
                    category=category,
                    description=description,
                )
            )

        # Age-related restrictions.
        if has_terms(self.AGE_TERMS):
            add_evidence(
                "age_reference",
                "Condition references an age or birth-date concept.",
            )

            if operator in {">=", ">"}:
                rule_type: BusinessRuleType = "age_restriction"
                add_evidence(
                    "comparison",
                    "Age is compared against a threshold.",
                )
                return rule_type, evidence, 0.9

            if operator in {"<=", "<"}:
                rule_type = "age_restriction"
                add_evidence(
                    "comparison",
                    "Age is checked against an upper or lower boundary.",
                )
                return rule_type, evidence, 0.85

        # Quantity and inventory constraints.
        if has_terms(self.QUANTITY_TERMS):
            add_evidence(
                "quantity_reference",
                "Condition references quantity or inventory.",
            )

            if operator in {">", ">="} and self._has_zero_literal(
                expression
            ):
                add_evidence(
                    "positive_quantity",
                    "Quantity is required to be positive.",
                )
                return "positive_quantity", evidence, 0.95

            if operator in {"<", "<="}:
                add_evidence(
                    "quantity_boundary",
                    "Quantity is checked against a limit.",
                )
                return "business_threshold", evidence, 0.85

        # Account balance and payment availability.
        if has_terms(self.BALANCE_TERMS):
            add_evidence(
                "balance_reference",
                "Condition references an account balance or funds.",
            )

            if operator in {">=", ">"}:
                add_evidence(
                    "sufficiency_check",
                    "Balance is compared with a required amount.",
                )
                return "sufficient_balance", evidence, 0.95

            return "business_threshold", evidence, 0.8

        # Financial and commercial values.
        if has_terms(self.VALUE_TERMS):
            add_evidence(
                "business_value",
                "Condition references a financial or commercial value.",
            )

            if operator in {">=", ">"}:
                add_evidence(
                    "minimum_boundary",
                    "Value is checked against a lower boundary.",
                )
                return "minimum_value", evidence, 0.9

            if operator in {"<=", "<"}:
                add_evidence(
                    "maximum_boundary",
                    "Value is checked against an upper boundary.",
                )
                return "maximum_value", evidence, 0.9

            return "business_threshold", evidence, 0.8

        # Status and lifecycle constraints.
        if has_terms(self.STATUS_TERMS):
            add_evidence(
                "status_reference",
                "Condition references a business status or lifecycle flag.",
            )

            return "status_constraint", evidence, 0.9

        # Date and deadline constraints.
        if has_terms(self.DATE_TERMS):
            add_evidence(
                "date_reference",
                "Condition references a date, deadline or expiry concept.",
            )

            return "date_constraint", evidence, 0.85

        # Existence and null checks on domain objects.
        if has_terms(self.EXISTENCE_TERMS):
            if self._contains_null_check(expression):
                add_evidence(
                    "existence_check",
                    "A domain object is checked for existence or absence.",
                )
                return "existence_requirement", evidence, 0.85

        # Generic domain-oriented condition.
        if self._contains_business_identifier(tokens):
            add_evidence(
                "business_identifier",
                "Condition references a recognized business concept.",
            )

            if operator is not None:
                add_evidence(
                    "comparison",
                    "Business data is evaluated using a comparison.",
                )

                return "business_threshold", evidence, 0.7

        return None

    def _contains_business_identifier(
        self,
        tokens: set[str],
    ) -> bool:
        business_terms = (
            self.AGE_TERMS
            | self.QUANTITY_TERMS
            | self.BALANCE_TERMS
            | self.VALUE_TERMS
            | self.STATUS_TERMS
            | self.DATE_TERMS
            | self.EXISTENCE_TERMS
        )

        return bool(tokens & business_terms)

    @staticmethod
    def _normalize(expression: str) -> str:
        expression = re.sub(
            r"([a-z0-9])([A-Z])",
            r"\1_\2",
            expression,
        )
        return expression.lower()

    @staticmethod
    def _has_zero_literal(expression: str) -> bool:
        return bool(
            re.search(
                r"(?:==|!=|>=|<=|>|<)\s*0(?:\D|$)",
                expression,
            )
            or re.search(
                r"\b0\s*(?:==|!=|>=|<=|>|<)",
                expression,
            )
        )

    @staticmethod
    def _contains_null_check(expression: str) -> bool:
        return bool(
            re.search(
                r"\b(?:None|null|NULL|undefined)\b",
                expression,
            )
        )
