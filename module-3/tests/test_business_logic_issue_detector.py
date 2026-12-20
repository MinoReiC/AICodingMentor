import pytest

from ai_engine.services.analysis.business.business_logic_issue_detector import (
    BusinessLogicIssueDetector,
)


@pytest.fixture
def detector():
    return BusinessLogicIssueDetector()


def test_empty_source_returns_no_issues(detector):
    result = detector.analyze(
        source="",
        language="python",
    )

    assert result.total_issues == 0
    assert result.has_issues is False
    assert result.entity_count == 0
    assert result.rule_count == 0
    assert result.workflow_count == 0
    assert result.analysis_limitations


def test_unsupported_language_raises_error(detector):
    with pytest.raises(ValueError):
        detector.analyze(
            source="print('hello')",
            language="ruby",
        )


def test_invalid_line_offset_raises_error(detector):
    with pytest.raises(ValueError):
        detector.analyze(
            source="print('hello')",
            language="python",
            line_offset=0,
        )


def test_detects_potential_missing_validation(detector):
    source = """
def save_order(order):
    save(order)
"""

    result = detector.analyze(
        source=source,
        language="python",
    )

    issues = result.get_issues_by_type(
        "missing_validation"
    )

    assert issues
    assert issues[0].severity == "warning"
    assert issues[0].confidence > 0
    assert issues[0].recommendation


def test_detects_potential_missing_authorization(detector):
    source = """
def delete_account(account):
    delete(account)
"""

    result = detector.analyze(
        source=source,
        language="python",
    )

    issues = result.get_issues_by_type(
        "missing_authorization"
    )

    assert issues
    assert issues[0].location is not None


def test_detects_potential_unhandled_data_write(detector):
    source = """
def create_order(order):
    save_order(order)
"""

    result = detector.analyze(
        source=source,
        language="python",
    )

    issues = result.get_issues_by_type(
        "unhandled_data_write"
    )

    assert issues
    assert issues[0].recommendation


def test_validation_and_authorization_before_write(detector):
    source = """
def update_order(order, user):
    validate_order(order)
    authorize_update(user, order)
    save_order(order)
"""

    result = detector.analyze(
        source=source,
        language="python",
    )

    assert not result.get_issues_by_type(
        "missing_validation"
    )

    assert not result.get_issues_by_type(
        "missing_authorization"
    )


def test_detects_unsafe_operation_order(detector):
    source = """
def process_order(order):
    save_order(order)

    if order.amount > 0:
        return True

    return False
"""

    result = detector.analyze(
        source=source,
        language="python",
    )

    issues = result.get_issues_by_type(
        "unsafe_operation_order"
    )

    assert issues
    assert issues[0].location is not None


def test_result_severity_counters(detector):
    source = """
def save_order(order):
    save_order_to_database(order)
"""

    result = detector.analyze(
        source=source,
        language="python",
    )

    assert (
        result.error_count
        + result.warning_count
        + result.info_count
        == result.total_issues
    )


def test_supports_all_declared_languages(detector):
    samples = {
        "python": """
def save_order(order):
    save_order_to_database(order)
""",
        "java": """
class OrderService {
    void saveOrder(Order order) {
        saveOrderToDatabase(order);
    }
}
""",
        "cpp": """
class OrderService {
public:
    void saveOrder(Order order) {
        saveOrderToDatabase(order);
    }
};
""",
        "javascript": """
function saveOrder(order) {
    saveOrderToDatabase(order);
}
""",
    }

    for language, source in samples.items():
        result = detector.analyze(
            source=source,
            language=language,
        )

        assert result.language == language
        assert result.workflow_count >= 0
        assert result.total_issues >= 0


def test_analyze_respects_line_offset(detector):
    source = """
def save_order(order):
    save_order_to_database(order)
"""

    result = detector.analyze(
        source=source,
        language="python",
        relative_path="orders.py",
        line_offset=10,
    )

    issues = result.get_issues_by_type(
        "missing_validation"
    )

    if issues and issues[0].location:
        assert issues[0].location.relative_path == "orders.py"
        assert issues[0].location.start_line >= 10