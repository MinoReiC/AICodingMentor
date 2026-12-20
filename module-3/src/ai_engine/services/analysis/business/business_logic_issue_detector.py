from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from ai_engine.schemas.code_analysis import (
    CodeLocation,
    SupportedLanguage,
)
from ai_engine.services.analysis.business.business_entity_detector import (
    BusinessEntityDetector,
)
from ai_engine.services.analysis.business.business_rule_detector import (
    BusinessRule,
    BusinessRuleDetector,
)
from ai_engine.services.analysis.business.business_workflow_analyzer import (
    BusinessWorkflow,
    BusinessWorkflowAnalyzer,
    WorkflowStep,
)


BusinessLogicIssueType = Literal[
    "missing_validation",
    "missing_authorization",
    "unhandled_data_write",
    "business_rule_not_enforced",
    "unsafe_operation_order",
]

BusinessLogicIssueSeverity = Literal[
    "error",
    "warning",
    "info",
]


@dataclass
class BusinessLogicIssue:
    issue_id: str
    issue_type: BusinessLogicIssueType
    title: str
    description: str
    severity: BusinessLogicIssueSeverity
    location: CodeLocation | None
    workflow_id: str | None = None
    related_entity: str | None = None
    related_rule_ids: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    confidence: float = 0.0
    recommendation: str = ""


@dataclass
class BusinessLogicIssueDetectionResult:
    language: SupportedLanguage
    issues: list[BusinessLogicIssue] = field(default_factory=list)
    entity_count: int = 0
    rule_count: int = 0
    workflow_count: int = 0
    analysis_limitations: list[str] = field(default_factory=list)

    @property
    def total_issues(self) -> int:
        return len(self.issues)

    @property
    def has_issues(self) -> bool:
        return bool(self.issues)

    @property
    def error_count(self) -> int:
        return sum(
            issue.severity == "error"
            for issue in self.issues
        )

    @property
    def warning_count(self) -> int:
        return sum(
            issue.severity == "warning"
            for issue in self.issues
        )

    @property
    def info_count(self) -> int:
        return sum(
            issue.severity == "info"
            for issue in self.issues
        )

    def get_issues_by_type(
        self,
        issue_type: BusinessLogicIssueType,
    ) -> list[BusinessLogicIssue]:
        return [
            issue
            for issue in self.issues
            if issue.issue_type == issue_type
        ]

    def get_issues_by_severity(
        self,
        severity: BusinessLogicIssueSeverity,
    ) -> list[BusinessLogicIssue]:
        return [
            issue
            for issue in self.issues
            if issue.severity == severity
        ]


class BusinessLogicIssueDetector:
    """
    Detect potential business logic issues.

    This analyzer combines:
    - BusinessEntityDetector
    - BusinessRuleDetector
    - BusinessWorkflowAnalyzer

    Detection is heuristic. A missing validation, authorization,
    or exception handler in the analyzed workflow does not prove
    that the application is incorrect. Checks may exist in another
    function, middleware, framework, or external service.
    """

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    MUTATING_STEP_TYPES = {
        "data_creation",
        "data_update",
        "data_deletion",
        "persistence",
    }

    GUARD_STEP_TYPES = {
        "validation",
        "decision",
    }

    def __init__(
        self,
        entity_detector: BusinessEntityDetector | None = None,
        rule_detector: BusinessRuleDetector | None = None,
        workflow_analyzer: BusinessWorkflowAnalyzer | None = None,
    ) -> None:
        self._entity_detector = entity_detector
        self._rule_detector = rule_detector or BusinessRuleDetector()
        self._workflow_analyzer = (
            workflow_analyzer or BusinessWorkflowAnalyzer()
        )

    def analyze(
        self,
        source: str,
        language: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> BusinessLogicIssueDetectionResult:
        normalized_language = language.strip().lower()

        if normalized_language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        if line_offset < 1:
            raise ValueError("line_offset must be >= 1")

        result = BusinessLogicIssueDetectionResult(
            language=normalized_language,
        )

        if not source or not source.strip():
            result.analysis_limitations.append(
                "Empty source code."
            )
            return result

        entity_detector = (
            self._entity_detector
            or BusinessEntityDetector(normalized_language)
        )

        entity_result = entity_detector.analyze(
            code=source,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        rule_result = self._rule_detector.analyze(
            code=source,
            language=normalized_language,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        workflow_result = self._workflow_analyzer.analyze(
            source=source,
            language=normalized_language,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        result.entity_count = entity_result.total_entities
        result.rule_count = rule_result.total_rules
        result.workflow_count = workflow_result.workflow_count

        self._extend_limitations(
            result,
            "Entity analysis",
            entity_result.analysis_limitations,
        )
        self._extend_limitations(
            result,
            "Rule analysis",
            rule_result.analysis_limitations,
        )
        self._extend_limitations(
            result,
            "Workflow analysis",
            workflow_result.analysis_limitations,
        )

        entities = entity_result.entities
        rules = rule_result.rules

        for workflow in workflow_result.workflows:
            self._analyze_workflow(
                workflow=workflow,
                rules=rules,
                entities=entities,
                result=result,
            )

        result.analysis_limitations.append(
            "Business logic issue detection uses static heuristics. "
            "Checks implemented outside the analyzed function, "
            "such as middleware or external services, may not be visible."
        )

        return result

    # =========================================================
    # WORKFLOW ANALYSIS
    # =========================================================

    def _analyze_workflow(
        self,
        workflow: BusinessWorkflow,
        rules: list[BusinessRule],
        entities: list,
        result: BusinessLogicIssueDetectionResult,
    ) -> None:
        steps = workflow.steps

        if not steps:
            return

        mutations = [
            (index, step)
            for index, step in enumerate(steps)
            if step.step_type in self.MUTATING_STEP_TYPES
        ]

        if not mutations:
            return

        first_mutation_index, first_mutation = mutations[0]

        preceding_steps = steps[:first_mutation_index]

        has_validation = any(
            step.step_type == "validation"
            for step in preceding_steps
        )

        has_guard = any(
            step.step_type in self.GUARD_STEP_TYPES
            for step in preceding_steps
        )

        has_authorization = any(
            step.step_type == "authorization"
            for step in preceding_steps
        )

        related_entity = self._find_related_entity(
            workflow,
            entities,
        )

        if not has_guard:
            result.issues.append(
                self._create_issue(
                    issue_type="missing_validation",
                    title="Potential missing business validation",
                    description=(
                        "A data-changing operation was found before "
                        "any visible validation or decision step "
                        "in this workflow."
                    ),
                    severity="warning",
                    location=first_mutation.location,
                    workflow_id=workflow.workflow_id,
                    related_entity=related_entity,
                    evidence=[
                        f"Operation: {first_mutation.description}",
                        "No preceding validation or decision step "
                        "was identified in this workflow.",
                    ],
                    confidence=0.62,
                    recommendation=(
                        "Review whether required business conditions "
                        "are checked before this operation. Add explicit "
                        "validation when appropriate."
                    ),
                )
            )

        if not has_authorization:
            result.issues.append(
                self._create_issue(
                    issue_type="missing_authorization",
                    title="Potential missing authorization check",
                    description=(
                        "A data-changing operation was found without "
                        "a preceding explicit authorization step "
                        "in the analyzed workflow."
                    ),
                    severity="warning",
                    location=first_mutation.location,
                    workflow_id=workflow.workflow_id,
                    related_entity=related_entity,
                    evidence=[
                        f"Operation: {first_mutation.description}",
                        "No preceding authorization step was identified.",
                    ],
                    confidence=0.55,
                    recommendation=(
                        "Verify that the current user or service is "
                        "authorized to perform this operation. "
                        "Authorization may also be enforced outside "
                        "this function."
                    ),
                )
            )

        has_exception_handling = any(
            step.step_type == "exception_handling"
            for step in steps
        )

        if not has_exception_handling:
            write_step = next(
                (
                    step
                    for _, step in mutations
                    if step.step_type in {
                        "data_creation",
                        "data_update",
                        "data_deletion",
                        "persistence",
                    }
                ),
                first_mutation,
            )

            result.issues.append(
                self._create_issue(
                    issue_type="unhandled_data_write",
                    title="Potential unhandled data write failure",
                    description=(
                        "A data-changing or persistence operation "
                        "was found, but no explicit exception-handling "
                        "step was identified in this workflow."
                    ),
                    severity="warning",
                    location=write_step.location,
                    workflow_id=workflow.workflow_id,
                    related_entity=related_entity,
                    evidence=[
                        f"Operation: {write_step.description}",
                        "No exception-handling step was identified "
                        "in the analyzed workflow.",
                    ],
                    confidence=0.58,
                    recommendation=(
                        "Review failure handling for this operation. "
                        "Consider handling expected errors and "
                        "preserving data consistency."
                    ),
                )
            )

        self._detect_unsafe_operation_order(
            workflow=workflow,
            mutations=mutations,
            result=result,
            related_entity=related_entity,
        )

        self._detect_unenforced_rules(
            workflow=workflow,
            rules=rules,
            mutations=mutations,
            result=result,
            related_entity=related_entity,
        )

    # =========================================================
    # ISSUE DETECTORS
    # =========================================================

    def _detect_unsafe_operation_order(
        self,
        workflow: BusinessWorkflow,
        mutations: list[tuple[int, WorkflowStep]],
        result: BusinessLogicIssueDetectionResult,
        related_entity: str | None,
    ) -> None:
        steps = workflow.steps

        decision_indices = [
            index
            for index, step in enumerate(steps)
            if step.step_type in self.GUARD_STEP_TYPES
        ]

        if not decision_indices:
            return

        first_decision_index = min(decision_indices)

        mutations_before_decision = [
            step
            for index, step in mutations
            if index < first_decision_index
        ]

        if not mutations_before_decision:
            return

        mutation = mutations_before_decision[0]
        decision = steps[first_decision_index]

        result.issues.append(
            self._create_issue(
                issue_type="unsafe_operation_order",
                title="Potential unsafe business operation order",
                description=(
                    "A data-changing operation appears before a "
                    "validation or decision step in the workflow."
                ),
                severity="warning",
                location=mutation.location,
                workflow_id=workflow.workflow_id,
                related_entity=related_entity,
                evidence=[
                    f"Operation before check: {mutation.description}",
                    f"Later decision: {decision.description}",
                ],
                confidence=0.68,
                recommendation=(
                    "Review the execution order. If the later condition "
                    "is a required business constraint, evaluate it "
                    "before performing the data-changing operation."
                ),
            )
        )

    def _detect_unenforced_rules(
        self,
        workflow: BusinessWorkflow,
        rules: list[BusinessRule],
        mutations: list[tuple[int, WorkflowStep]],
        result: BusinessLogicIssueDetectionResult,
        related_entity: str | None,
    ) -> None:
        if not mutations:
            return

        mutation_lines = [
            step.location.start_line
            for _, step in mutations
            if step.location is not None
        ]

        if not mutation_lines:
            return

        first_mutation_line = min(mutation_lines)

        for rule in rules:
            rule_line = rule.location.start_line

            # A rule appearing after a mutation may indicate that
            # the condition is evaluated too late.
            if rule_line <= first_mutation_line:
                continue

            if not self._rule_belongs_to_workflow(
                rule,
                workflow,
            ):
                continue

            result.issues.append(
                self._create_issue(
                    issue_type="business_rule_not_enforced",
                    title="Potential business rule checked too late",
                    description=(
                        "A detected business rule appears after "
                        "a data-changing operation in the same workflow."
                    ),
                    severity="warning",
                    location=rule.location,
                    workflow_id=workflow.workflow_id,
                    related_entity=related_entity,
                    related_rule_ids=[rule.rule_id],
                    evidence=[
                        f"Detected rule: {rule.expression}",
                        (
                            "A data-changing operation appears at "
                            f"line {first_mutation_line}, before the rule."
                        ),
                    ],
                    confidence=0.65,
                    recommendation=(
                        "Verify that this business rule is evaluated "
                        "before any operation that depends on it."
                    ),
                )
            )

    # =========================================================
    # HELPERS
    # =========================================================

    @staticmethod
    def _create_issue(
        issue_type: BusinessLogicIssueType,
        title: str,
        description: str,
        severity: BusinessLogicIssueSeverity,
        location: CodeLocation | None,
        workflow_id: str | None,
        related_entity: str | None,
        evidence: list[str],
        confidence: float,
        recommendation: str,
        related_rule_ids: list[str] | None = None,
    ) -> BusinessLogicIssue:
        issue_number = (
            len(evidence)
            + (location.start_line if location else 0)
        )

        return BusinessLogicIssue(
            issue_id=(
                f"{issue_type}:"
                f"{workflow_id or 'unknown'}:"
                f"{issue_number}"
            ),
            issue_type=issue_type,
            title=title,
            description=description,
            severity=severity,
            location=location,
            workflow_id=workflow_id,
            related_entity=related_entity,
            related_rule_ids=related_rule_ids or [],
            evidence=evidence,
            confidence=max(0.0, min(1.0, confidence)),
            recommendation=recommendation,
        )

    @staticmethod
    def _find_related_entity(
        workflow: BusinessWorkflow,
        entities: list,
    ) -> str | None:
        if not entities:
            return None

        workflow_text = " ".join(
            [
                workflow.function_name or "",
                *[
                    step.description
                    for step in workflow.steps
                ],
            ]
        ).lower()

        for entity in entities:
            entity_name = entity.name.lower()

            if entity_name in workflow_text:
                return entity.name

        return None

    @staticmethod
    def _rule_belongs_to_workflow(
        rule: BusinessRule,
        workflow: BusinessWorkflow,
    ) -> bool:
        lines = [
            step.location.start_line
            for step in workflow.steps
            if step.location is not None
        ]

        if not lines:
            return False

        return min(lines) <= rule.location.start_line <= max(lines)

    @staticmethod
    def _extend_limitations(
        result: BusinessLogicIssueDetectionResult,
        prefix: str,
        limitations: list[str],
    ) -> None:
        for limitation in limitations:
            message = f"{prefix}: {limitation}"

            if message not in result.analysis_limitations:
                result.analysis_limitations.append(message)