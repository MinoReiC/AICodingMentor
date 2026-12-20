
from dataclasses import dataclass
from enum import Enum
import re
from typing import Iterable


class SyntaxErrorCategory(str, Enum):
    MISSING_DELIMITER = "MISSING_DELIMITER"
    MISSING_EXPRESSION = "MISSING_EXPRESSION"
    MISSING_OPERATOR = "MISSING_OPERATOR"
    INVALID_DECLARATION = "INVALID_DECLARATION"
    INVALID_STATEMENT = "INVALID_STATEMENT"
    UNEXPECTED_TOKEN = "UNEXPECTED_TOKEN"
    UNKNOWN_SYNTAX_ERROR = "UNKNOWN_SYNTAX_ERROR"


class ClassificationConfidence(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


@dataclass(frozen=True)
class SyntaxErrorClassification:
    category: SyntaxErrorCategory
    confidence: ClassificationConfidence
    reason: str
    suggested_action: str
    diagnostic_code: str | None = None


class SyntaxErrorClassifier:
    """
    Classify Tree-sitter syntax diagnostics into broad error groups.

    The classifier uses diagnostic evidence only.
    It does not modify source code or claim that a suspected
    classification is a confirmed root cause.
    """

    DELIMITERS = {
        ")",
        "]",
        "}",
        "(",
        "[",
        "{",
    }

    DECLARATION_KEYWORDS = {
        "def",
        "class",
        "function",
        "interface",
        "enum",
        "struct",
        "void",
        "int",
        "float",
        "double",
        "const",
        "let",
        "var",
    }

    STATEMENT_KEYWORDS = {
        "if",
        "else",
        "for",
        "while",
        "return",
        "try",
        "catch",
        "switch",
        "case",
    }

    def classify(self, diagnostic) -> SyntaxErrorClassification:
        """
        Classify one CodeDiagnostic-like object.

        Required fields:
        - code
        - message

        Other fields are optional.
        """

        code = getattr(diagnostic, "code", None)
        message = getattr(diagnostic, "message", "") or ""

        normalized_message = message.lower().strip()

        if code == "syntax-missing-node":
            return self._classify_missing_node(
                message=message,
                code=code,
            )

        if code == "syntax-error":
            return self._classify_error_node(
                message=message,
                code=code,
            )

        return self._result(
            category=SyntaxErrorCategory.UNKNOWN_SYNTAX_ERROR,
            confidence=ClassificationConfidence.LOW,
            reason=(
                "Diagnostic does not contain a recognized "
                "Tree-sitter syntax error code."
            ),
            suggested_action=(
                "Inspect the parser diagnostic and source context."
            ),
            code=code,
        )

    def classify_many(
        self,
        diagnostics: Iterable,
    ) -> list[SyntaxErrorClassification]:
        return [
            self.classify(diagnostic)
            for diagnostic in diagnostics
        ]

    def _classify_missing_node(
        self,
        message: str,
        code: str | None,
    ) -> SyntaxErrorClassification:

        missing_type = self._extract_missing_type(message)

        if missing_type in self.DELIMITERS:
            return self._result(
                category=SyntaxErrorCategory.MISSING_DELIMITER,
                confidence=ClassificationConfidence.HIGH,
                reason=(
                    f"Tree-sitter explicitly reported a missing "
                    f"delimiter: {missing_type}."
                ),
                suggested_action=(
                    f"Check whether the delimiter {missing_type!r} "
                    "should be inserted at the reported location."
                ),
                code=code,
            )

        if missing_type in {
            "identifier",
            "expression",
            "primary_expression",
            "integer",
            "string",
            "number",
        }:
            return self._result(
                category=SyntaxErrorCategory.MISSING_EXPRESSION,
                confidence=ClassificationConfidence.MEDIUM,
                reason=(
                    f"Tree-sitter expected an expression-related "
                    f"syntax element: {missing_type}."
                ),
                suggested_action=(
                    "Inspect the surrounding expression and check "
                    "for a missing operand, value, or identifier."
                ),
                code=code,
            )

        if missing_type in {
            ";",
            ",",
            ":",
        }:
            return self._result(
                category=SyntaxErrorCategory.MISSING_DELIMITER,
                confidence=ClassificationConfidence.MEDIUM,
                reason=(
                    f"Tree-sitter expected a separator: {missing_type}."
                ),
                suggested_action=(
                    "Check the statement or declaration separators."
                ),
                code=code,
            )

        return self._result(
            category=SyntaxErrorCategory.UNKNOWN_SYNTAX_ERROR,
            confidence=ClassificationConfidence.LOW,
            reason=(
                f"A syntax element is missing, but its role "
                f"cannot be determined safely: {missing_type!r}."
            ),
            suggested_action=(
                "Inspect the source around the reported location."
            ),
            code=code,
        )

    def _classify_error_node(
        self,
        message: str,
        code: str | None,
    ) -> SyntaxErrorClassification:

        snippet = self._extract_snippet(message)
        normalized = snippet.strip()

        if self._looks_like_unexpected_closing_delimiter(normalized):
            return self._result(
                category=SyntaxErrorCategory.UNEXPECTED_TOKEN,
                confidence=ClassificationConfidence.MEDIUM,
                reason=(
                    "The parser error snippet appears to contain "
                    "an unexpected closing delimiter."
                ),
                suggested_action=(
                    "Check whether the closing delimiter has a "
                    "matching opening delimiter."
                ),
                code=code,
            )

        if self._contains_declaration_keyword(normalized):
            return self._result(
                category=SyntaxErrorCategory.INVALID_DECLARATION,
                confidence=ClassificationConfidence.LOW,
                reason=(
                    "The parser error snippet contains a declaration "
                    "keyword. The declaration structure may be invalid."
                ),
                suggested_action=(
                    "Inspect the function, class, variable, or type "
                    "declaration around the error location."
                ),
                code=code,
            )

        if self._contains_statement_keyword(normalized):
            return self._result(
                category=SyntaxErrorCategory.INVALID_STATEMENT,
                confidence=ClassificationConfidence.LOW,
                reason=(
                    "The parser error snippet contains a control-flow "
                    "or statement keyword."
                ),
                suggested_action=(
                    "Inspect the statement structure and its required "
                    "conditions, blocks, and separators."
                ),
                code=code,
            )

        if self._looks_like_missing_expression(normalized):
            return self._result(
                category=SyntaxErrorCategory.MISSING_EXPRESSION,
                confidence=ClassificationConfidence.LOW,
                reason=(
                    "The source snippet may end after an assignment "
                    "or operator, suggesting an incomplete expression."
                ),
                suggested_action=(
                    "Check whether an operand or expression is missing."
                ),
                code=code,
            )

        return self._result(
            category=SyntaxErrorCategory.UNKNOWN_SYNTAX_ERROR,
            confidence=ClassificationConfidence.LOW,
            reason=(
                "The parser reported invalid syntax, but the available "
                "snippet is insufficient for a more specific category."
            ),
            suggested_action=(
                "Inspect the surrounding source code and parser location."
            ),
            code=code,
        )

    @staticmethod
    def _extract_missing_type(message: str) -> str:
        prefix = "Missing syntax element:"

        if prefix.lower() in message.lower():
            return message.split(":", 1)[-1].strip()

        return ""

    @staticmethod
    def _extract_snippet(message: str) -> str:
        match = re.search(
            r"Invalid syntax near:\s*(['\"])(.*?)\1",
            message,
            flags=re.DOTALL,
        )

        if match:
            return match.group(2)

        return message

    @staticmethod
    def _looks_like_unexpected_closing_delimiter(
        snippet: str,
    ) -> bool:
        return bool(
            re.fullmatch(r"[\)\]\}]+", snippet)
        )

    def _contains_declaration_keyword(
        self,
        snippet: str,
    ) -> bool:
        tokens = set(
            re.findall(r"[A-Za-z_][A-Za-z0-9_]*", snippet)
        )

        return bool(tokens & self.DECLARATION_KEYWORDS)

    def _contains_statement_keyword(
        self,
        snippet: str,
    ) -> bool:
        tokens = set(
            re.findall(r"[A-Za-z_][A-Za-z0-9_]*", snippet)
        )

        return bool(tokens & self.STATEMENT_KEYWORDS)

    @staticmethod
    def _looks_like_missing_expression(
        snippet: str,
    ) -> bool:
        return bool(
            re.search(
                r"(?:=|\+|-|\*|/|%|==|!=|<=|>=|&&|\|\|)\s*$",
                snippet,
            )
        )

    @staticmethod
    def _result(
        category: SyntaxErrorCategory,
        confidence: ClassificationConfidence,
        reason: str,
        suggested_action: str,
        code: str | None,
    ) -> SyntaxErrorClassification:

        return SyntaxErrorClassification(
            category=category,
            confidence=confidence,
            reason=reason,
            suggested_action=suggested_action,
            diagnostic_code=code,
        )
