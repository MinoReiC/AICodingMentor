
import pytest

from ai_engine.services.analysis.business.business_rule_detector import (
    BusinessRuleDetector,
)


@pytest.fixture
def detector():
    return BusinessRuleDetector()


@pytest.mark.parametrize(
    "language,code,expected_type",
    [
        (
            "python",
            """
if age >= 18:
    print("allowed")
""",
            "age_restriction",
        ),
        (
            "java",
            """
class Order {
    void check(double total) {
        if (total >= 100) {
            System.out.println("valid");
        }
    }
}
""",
            "minimum_value",
        ),
        (
            "cpp",
            """
int main() {
    int quantity = 10;
    if (quantity > 0) {
        return 1;
    }
}
""",
            "positive_quantity",
        ),
        (
            "javascript",
            """
if (account.balance >= amount) {
    processPayment();
}
""",
            "sufficient_balance",
        ),
    ],
)
def test_detect_business_rules(
    detector,
    language,
    code,
    expected_type,
):
    result = detector.analyze(code, language)

    assert result.total_rules >= 1
    assert any(
        rule.rule_type == expected_type
        for rule in result.rules
    )


def test_detect_status_constraint(detector):
    result = detector.analyze(
        """
if order.status == "PAID":
    process_order()
""",
        "python",
    )

    assert any(
        rule.rule_type == "status_constraint"
        for rule in result.rules
    )


def test_detect_maximum_value(detector):
    result = detector.analyze(
        """
if price <= maximum_price:
    approve()
""",
        "python",
    )

    assert any(
        rule.rule_type == "maximum_value"
        for rule in result.rules
    )


def test_detect_date_constraint(detector):
    result = detector.analyze(
        """
if current_date <= deadline:
    process()
""",
        "python",
    )

    assert any(
        rule.rule_type == "date_constraint"
        for rule in result.rules
    )


def test_detect_existence_requirement(detector):
    result = detector.analyze(
        """
if user is not None:
    continue_process()
""",
        "python",
    )

    assert any(
        rule.rule_type == "existence_requirement"
        for rule in result.rules
    )


def test_ignore_technical_loop_condition(detector):
    result = detector.analyze(
        """
for i in range(len(items)):
    print(items[i])
""",
        "python",
    )

    assert result.total_rules == 0


def test_ignore_unrelated_condition(detector):
    result = detector.analyze(
        """
if x > y:
    print("hello")
""",
        "python",
    )

    assert result.total_rules == 0


def test_rule_contains_evidence(detector):
    result = detector.analyze(
        """
if age >= 18:
    register()
""",
        "python",
    )

    assert result.total_rules >= 1

    rule = result.rules[0]

    assert rule.evidence
    assert rule.confidence > 0
    assert rule.expression
    assert rule.location.start_line >= 1


def test_relative_path_and_line_offset(detector):
    result = detector.analyze(
        """
if age >= 18:
    register()
""",
        "python",
        relative_path="src/main.py",
        line_offset=10,
    )

    assert result.total_rules >= 1

    rule = result.rules[0]

    assert rule.location.relative_path == "src/main.py"
    assert rule.location.start_line >= 10


def test_empty_source(detector):
    result = detector.analyze("", "python")

    assert result.total_rules == 0
    assert result.analysis_limitations


def test_unsupported_language(detector):
    with pytest.raises(ValueError):
        detector.analyze(
            "if True: pass",
            "ruby",
        )


def test_invalid_line_offset(detector):
    with pytest.raises(ValueError):
        detector.analyze(
            "if age >= 18: pass",
            "python",
            line_offset=0,
        )
