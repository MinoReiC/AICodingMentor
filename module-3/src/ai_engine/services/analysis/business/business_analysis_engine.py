from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .business_entity_detector import (
    BusinessEntityDetectionResult,
    BusinessEntityDetector,
)
from .business_logic_issue_detector import (
    BusinessLogicIssueDetectionResult,
    BusinessLogicIssueDetector,
)
from .business_rule_detector import (
    BusinessRuleDetectionResult,
    BusinessRuleDetector,
)
from .business_workflow_analyzer import (
    BusinessWorkflowAnalysisResult,
    BusinessWorkflowAnalyzer,
)


SupportedBusinessLanguage = Literal[
    "python",
    "java",
    "cpp",
    "javascript",
]


@dataclass
class BusinessAnalysisResult:
    """Combined result from all business analysis components."""

    language: SupportedBusinessLanguage
    entity_detection: BusinessEntityDetectionResult
    rule_detection: BusinessRuleDetectionResult
    workflow_analysis: BusinessWorkflowAnalysisResult
    logic_issue_detection: BusinessLogicIssueDetectionResult

    @property
    def results(self) -> tuple:
        """Return all individual analysis results."""
        return (
            self.entity_detection,
            self.rule_detection,
            self.workflow_analysis,
            self.logic_issue_detection,
        )

    @property
    def total_entities(self) -> int:
        return self.entity_detection.total_entities

    @property
    def total_rules(self) -> int:
        return self.rule_detection.total_rules

    @property
    def total_workflows(self) -> int:
        return self.workflow_analysis.workflow_count

    @property
    def total_issues(self) -> int:
        return self.logic_issue_detection.total_issues

    @property
    def total_findings(self) -> int:
        return (
            self.total_entities
            + self.total_rules
            + self.total_workflows
            + self.total_issues
        )

    @property
    def has_findings(self) -> bool:
        return self.total_findings > 0

    @property
    def analysis_limitations(self) -> list[str]:
        """Combine limitations from all analysis components."""
        limitations: list[str] = []

        for result in self.results:
            for limitation in result.analysis_limitations:
                if limitation not in limitations:
                    limitations.append(limitation)

        return limitations


class BusinessAnalysisEngine:
    """Coordinate all business analysis components."""

    SUPPORTED_LANGUAGES = (
        "python",
        "java",
        "cpp",
        "javascript",
    )

    def __init__(self, language: str) -> None:
        if language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}. "
                f"Supported languages: {', '.join(self.SUPPORTED_LANGUAGES)}"
            )

        self.language: SupportedBusinessLanguage = language

        self.entity_detector = BusinessEntityDetector(language)
        self.rule_detector = BusinessRuleDetector()
        self.workflow_analyzer = BusinessWorkflowAnalyzer()

        self.logic_issue_detector = BusinessLogicIssueDetector(
            entity_detector=self.entity_detector,
            rule_detector=self.rule_detector,
            workflow_analyzer=self.workflow_analyzer,
        )

    def analyze(
        self,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> BusinessAnalysisResult:
        """Run all business analyses on the source code."""

        entity_detection = self.entity_detector.analyze(
            code,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        rule_detection = self.rule_detector.analyze(
            code,
            self.language,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        workflow_analysis = self.workflow_analyzer.analyze(
            code,
            self.language,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        logic_issue_detection = self.logic_issue_detector.analyze(
            code,
            self.language,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        return BusinessAnalysisResult(
            language=self.language,
            entity_detection=entity_detection,
            rule_detection=rule_detection,
            workflow_analysis=workflow_analysis,
            logic_issue_detection=logic_issue_detection,
        )