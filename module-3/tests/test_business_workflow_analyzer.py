
import pytest

from ai_engine.services.analysis.business.business_workflow_analyzer import (
    BusinessWorkflowAnalyzer,
)


@pytest.fixture
def analyzer():
    return BusinessWorkflowAnalyzer()


@pytest.mark.parametrize(
    ("language", "source", "expected_function"),
    [
        (
            "python",
            """
def process_order(order):
    validate_order(order)
    save_order(order)
""",
            "process_order",
        ),
        (
            "java",
            """
class OrderService {
    void processOrder(Order order) {
        validateOrder(order);
        saveOrder(order);
    }
}
""",
            "processOrder",
        ),
        (
            "cpp",
            """
void processOrder() {
    validateOrder();
    saveOrder();
}
""",
            "processOrder",
        ),
        (
            "javascript",
            """
function processOrder(order) {
    validateOrder(order);
    saveOrder(order);
}
""",
            "processOrder",
        ),
    ],
)
def test_detect_workflow_in_all_languages(
    analyzer,
    language,
    source,
    expected_function,
):
    result = analyzer.analyze(source, language)

    assert result.workflow_count == 1
    assert result.workflows[0].function_name == expected_function


def test_detect_validation_step(analyzer):
    source = """
def register_user(user):
    validate_user(user)
    return True
"""

    result = analyzer.analyze(source, "python")
    workflow = result.workflows[0]

    assert any(
        step.step_type == "validation"
        for step in workflow.steps
    )


def test_detect_authentication_step(analyzer):
    source = """
def login(username, password):
    authenticate(username, password)
    return True
"""

    result = analyzer.analyze(source, "python")

    assert any(
        step.step_type == "authentication"
        for step in result.workflows[0].steps
    )


def test_detect_authorization_step(analyzer):
    source = """
def access_resource(user):
    check_permission(user)
    return True
"""

    result = analyzer.analyze(source, "python")

    assert any(
        step.step_type == "authorization"
        for step in result.workflows[0].steps
    )


def test_detect_calculation_step(analyzer):
    source = """
def calculate_order(price, quantity):
    total = calculate_total(price, quantity)
    return total
"""

    result = analyzer.analyze(source, "python")

    assert any(
        step.step_type == "calculation"
        for step in result.workflows[0].steps
    )


def test_detect_persistence_step(analyzer):
    source = """
def save_user(user):
    repository.save(user)
"""

    result = analyzer.analyze(source, "python")

    assert any(
        step.step_type == "persistence"
        for step in result.workflows[0].steps
    )


def test_detect_notification_step(analyzer):
    source = """
def notify_user(user):
    send_email(user.email)
"""

    result = analyzer.analyze(source, "python")

    assert any(
        step.step_type == "notification"
        for step in result.workflows[0].steps
    )


def test_detect_decision_and_branches(analyzer):
    source = """
def process_payment(amount):
    if amount > 0:
        save_payment(amount)
    else:
        return False

    return True
"""

    result = analyzer.analyze(source, "python")
    workflow = result.workflows[0]

    assert len(workflow.decision_steps) >= 1
    assert workflow.has_branches

    transition_types = {
        transition.transition_type
        for transition in workflow.transitions
    }

    assert "true" in transition_types
    assert "false" in transition_types


def test_detect_loop(analyzer):
    source = """
def process_items(items):
    for item in items:
        validate_item(item)
"""

    result = analyzer.analyze(source, "python")
    workflow = result.workflows[0]

    assert workflow.has_loops

    assert any(
        step.step_type == "iteration"
        for step in workflow.steps
    )


def test_detect_exception_handling(analyzer):
    source = """
def process_order(order):
    try:
        save_order(order)
    except Exception:
        log_error()
"""

    result = analyzer.analyze(source, "python")
    workflow = result.workflows[0]

    assert any(
        step.step_type == "exception_handling"
        for step in workflow.steps
    )


def test_detect_multiple_workflows(analyzer):
    source = """
def create_user():
    save_user()

def delete_user():
    delete_user_record()
"""

    result = analyzer.analyze(source, "python")

    assert result.workflow_count == 2
    assert {
        workflow.function_name
        for workflow in result.workflows
    } == {
        "create_user",
        "delete_user",
    }


def test_workflow_transitions_reference_existing_steps(analyzer):
    source = """
def process_order(order):
    validate_order(order)
    save_order(order)
    return True
"""

    result = analyzer.analyze(source, "python")
    workflow = result.workflows[0]

    step_ids = {
        step.step_id
        for step in workflow.steps
    }

    assert workflow.transition_count > 0

    for transition in workflow.transitions:
        assert transition.source_step_id in step_ids
        assert transition.target_step_id in step_ids


def test_line_offset_and_relative_path(analyzer):
    result = analyzer.analyze(
        """
def process_order(order):
    validate_order(order)
""",
        "python",
        relative_path="services/orders.py",
        line_offset=10,
    )

    workflow = result.workflows[0]

    validation = next(
        step
        for step in workflow.steps
        if step.step_type == "validation"
    )

    assert validation.location.relative_path == "services/orders.py"
    assert validation.location.start_line >= 10


def test_empty_source(analyzer):
    result = analyzer.analyze("", "python")

    assert result.workflow_count == 0
    assert result.total_step_count == 0


def test_unsupported_language(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze(
            "def process(): pass",
            "ruby",
        )


def test_invalid_line_offset(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze(
            "def process(): pass",
            "python",
            line_offset=0,
        )
