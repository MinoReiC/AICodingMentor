
from types import SimpleNamespace

from ai_engine.services.analysis.analyzers.syntax_error_classifier import (
    SyntaxErrorCategory,
    ClassificationConfidence,
    SyntaxErrorClassifier,
)


def make_diagnostic(code, message):
    return SimpleNamespace(
        code=code,
        message=message,
    )


def test_classify_missing_closing_parenthesis():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-missing-node",
        "Missing syntax element: )",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.MISSING_DELIMITER
    assert result.confidence == ClassificationConfidence.HIGH


def test_classify_missing_expression():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-missing-node",
        "Missing syntax element: identifier",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.MISSING_EXPRESSION
    assert result.confidence == ClassificationConfidence.MEDIUM


def test_classify_missing_semicolon():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-missing-node",
        "Missing syntax element: ;",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.MISSING_DELIMITER


def test_classify_unexpected_closing_delimiter():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-error",
        "Invalid syntax near: '}'",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.UNEXPECTED_TOKEN


def test_classify_invalid_declaration():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-error",
        "Invalid syntax near: 'def'",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.INVALID_DECLARATION
    assert result.confidence == ClassificationConfidence.LOW


def test_classify_invalid_statement():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-error",
        "Invalid syntax near: 'if'",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.INVALID_STATEMENT


def test_classify_unknown_error():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-error",
        "Invalid syntax near: '???'",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.UNKNOWN_SYNTAX_ERROR
    assert result.confidence == ClassificationConfidence.LOW


def test_classify_unknown_diagnostic_code():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "some-other-error",
        "Some unrelated diagnostic",
    )

    result = classifier.classify(diagnostic)

    assert result.category == SyntaxErrorCategory.UNKNOWN_SYNTAX_ERROR


def test_classify_many():
    classifier = SyntaxErrorClassifier()

    diagnostics = [
        make_diagnostic(
            "syntax-missing-node",
            "Missing syntax element: )",
        ),
        make_diagnostic(
            "syntax-error",
            "Invalid syntax near: '}'",
        ),
    ]

    results = classifier.classify_many(diagnostics)

    assert len(results) == 2
    assert results[0].category == SyntaxErrorCategory.MISSING_DELIMITER
    assert results[1].category == SyntaxErrorCategory.UNEXPECTED_TOKEN


def test_classification_has_reason_and_suggestion():
    classifier = SyntaxErrorClassifier()

    diagnostic = make_diagnostic(
        "syntax-missing-node",
        "Missing syntax element: )",
    )

    result = classifier.classify(diagnostic)

    assert result.reason
    assert result.suggested_action
