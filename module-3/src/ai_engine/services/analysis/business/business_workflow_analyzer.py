
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from ai_engine.schemas.code_analysis import CodeLocation
from ai_engine.services.analysis.logic.control_flow import (
    CFGEdgeType,
    CFGNode,
    CFGNodeType,
    ControlFlowGraph,
)
from ai_engine.services.analysis.logic.control_flow_analyzer import (
    ControlFlowAnalyzer,
)


WorkflowStepType = Literal[
    "start",
    "end",
    "validation",
    "authentication",
    "authorization",
    "calculation",
    "data_creation",
    "data_update",
    "data_deletion",
    "data_retrieval",
    "persistence",
    "notification",
    "decision",
    "iteration",
    "exception_handling",
    "return",
    "business_action",
    "control",
]


@dataclass
class WorkflowStep:
    step_id: str
    step_type: WorkflowStepType
    description: str
    location: CodeLocation | None = None
    original_node_type: str | None = None
    is_business_step: bool = False


@dataclass
class WorkflowTransition:
    source_step_id: str
    target_step_id: str
    transition_type: str
    label: str | None = None


@dataclass
class BusinessWorkflow:
    workflow_id: str
    function_name: str | None
    steps: list[WorkflowStep] = field(default_factory=list)
    transitions: list[WorkflowTransition] = field(default_factory=list)

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def transition_count(self) -> int:
        return len(self.transitions)

    @property
    def business_steps(self) -> list[WorkflowStep]:
        return [
            step for step in self.steps
            if step.is_business_step
        ]

    @property
    def decision_steps(self) -> list[WorkflowStep]:
        return [
            step for step in self.steps
            if step.step_type == "decision"
        ]

    @property
    def has_branches(self) -> bool:
        return any(
            transition.transition_type in {
                CFGEdgeType.TRUE.value,
                CFGEdgeType.FALSE.value,
                CFGEdgeType.CASE.value,
                CFGEdgeType.DEFAULT.value,
            }
            for transition in self.transitions
        )

    @property
    def has_loops(self) -> bool:
        return any(
            transition.transition_type == CFGEdgeType.LOOP_BACK.value
            for transition in self.transitions
        )

    def get_step(self, step_id: str) -> WorkflowStep | None:
        return next(
            (step for step in self.steps if step.step_id == step_id),
            None,
        )


@dataclass
class BusinessWorkflowAnalysisResult:
    language: str | None = None
    workflows: list[BusinessWorkflow] = field(default_factory=list)
    analysis_limitations: list[str] = field(default_factory=list)

    @property
    def workflow_count(self) -> int:
        return len(self.workflows)

    @property
    def total_step_count(self) -> int:
        return sum(workflow.step_count for workflow in self.workflows)

    @property
    def total_business_step_count(self) -> int:
        return sum(
            len(workflow.business_steps)
            for workflow in self.workflows
        )

    @property
    def total_transition_count(self) -> int:
        return sum(
            workflow.transition_count
            for workflow in self.workflows
        )

    @property
    def has_workflows(self) -> bool:
        return bool(self.workflows)


class BusinessWorkflowAnalyzer:
    """Derive business workflow models from control-flow graphs."""

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    # More specific patterns must appear before generic patterns.
    BUSINESS_PATTERNS: tuple[
        tuple[WorkflowStepType, tuple[str, ...]],
        ...
    ] = (
        (
            "authentication",
            (
                r"\bauthenticate\b",
                r"\blogin\b",
                r"\bsign_in\b",
                r"\bverify_credentials\b",
                r"\bcheck_password\b",
                r"\bvalidate_token\b",
            ),
        ),
        (
            "authorization",
            (
                r"\bauthorize\b",
                r"\bpermission\b",
                r"\bhas_permission\b",
                r"\bcheck_access\b",
                r"\baccess_control\b",
                r"\bis_admin\b",
            ),
        ),
        (
            "validation",
            (
                r"\bvalidate\b",
                r"\bvalidation\b",
                r"\bverify\b",
                r"\bis_valid\b",
                r"\bcheck_required\b",
                r"\bassert\b",
            ),
        ),
        (
            "calculation",
            (
                r"\bcalculate\b",
                r"\bcompute\b",
                r"\bsum\b",
                r"\btotal\b",
                r"\bsubtotal\b",
                r"\bdiscount\b",
                r"\btax\b",
                r"\bfee\b",
                r"\bprice\b",
            ),
        ),
        (
            "data_creation",
            (
                r"\bcreate\b",
                r"\bregister\b",
                r"\binsert\b",
                r"\badd\b",
                r"\bnew\b",
                r"\bplace_order\b",
            ),
        ),
        (
            "data_update",
            (
                r"\bupdate\b",
                r"\bmodify\b",
                r"\bchange\b",
                r"\bset_status\b",
                r"\bmark_as\b",
            ),
        ),
        (
            "data_deletion",
            (
                r"\bdelete\b",
                r"\bremove\b",
                r"\bcancel\b",
                r"\bdestroy\b",
            ),
        ),
        (
            "data_retrieval",
            (
                r"\bfind\b",
                r"\bget\b",
                r"\bfetch\b",
                r"\bload\b",
                r"\bquery\b",
                r"\bsearch\b",
                r"\bselect\b",
                r"\bfind_by\b",
            ),
        ),
        (
            "persistence",
            (
                r"\bsave\b",
                r"\bpersist\b",
                r"\bcommit\b",
                r"\bflush\b",
                r"\bwrite\b",
                r"\bstore\b",
            ),
        ),
        (
            "notification",
            (
                r"\bnotify\b",
                r"\bsend_email\b",
                r"\bsend_mail\b",
                r"\bsend_message\b",
                r"\bsend_notification\b",
                r"\bpublish_event\b",
            ),
        ),
    )

    def __init__(
        self,
        control_flow_analyzer: ControlFlowAnalyzer | None = None,
    ) -> None:
        self.control_flow_analyzer = (
            control_flow_analyzer or ControlFlowAnalyzer()
        )

    # =========================================================
    # PUBLIC API
    # =========================================================

    def analyze(
        self,
        source: str,
        language: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> BusinessWorkflowAnalysisResult:

        normalized_language = language.strip().lower()

        if normalized_language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        if line_offset < 1:
            raise ValueError(
                "line_offset must be greater than or equal to 1"
            )

        result = BusinessWorkflowAnalysisResult(
            language=normalized_language,
        )

        if not source or not source.strip():
            return result

        cfg_result = self.control_flow_analyzer.analyze(
            source=source,
            language=normalized_language,
            relative_path=relative_path,
            line_offset=line_offset,
        )

        for index, graph in enumerate(cfg_result.graphs, start=1):
            result.workflows.append(
                self._build_workflow(
                    graph=graph,
                    workflow_index=index,
                )
            )

        if cfg_result.unreachable_nodes:
            result.analysis_limitations.append(
                "Unreachable statements are reported by the "
                "control-flow analyzer but are not included "
                "as executable workflow steps."
            )

        if not cfg_result.graphs:
            result.analysis_limitations.append(
                "No function or method was found. "
                "Workflow analysis currently operates per function."
            )

        return result

    # =========================================================
    # WORKFLOW BUILDER
    # =========================================================

    def _build_workflow(
        self,
        graph: ControlFlowGraph,
        workflow_index: int,
    ) -> BusinessWorkflow:

        workflow = BusinessWorkflow(
            workflow_id=f"workflow_{workflow_index}",
            function_name=graph.function_name,
        )

        node_to_step: dict[str, WorkflowStep] = {}

        for node in graph.nodes:
            step = self._convert_node(node)

            if step is None:
                continue

            node_to_step[node.node_id] = step
            workflow.steps.append(step)

        for edge in graph.edges:
            source_step = node_to_step.get(edge.source_id)
            target_step = node_to_step.get(edge.target_id)

            if source_step is None or target_step is None:
                continue

            workflow.transitions.append(
                WorkflowTransition(
                    source_step_id=source_step.step_id,
                    target_step_id=target_step.step_id,
                    transition_type=edge.edge_type.value,
                    label=edge.label,
                )
            )

        return workflow

    # =========================================================
    # NODE CONVERSION
    # =========================================================

    def _convert_node(
        self,
        node: CFGNode,
    ) -> WorkflowStep | None:

        node_type = node.node_type
        text = (node.text or "").strip()

        if node_type == CFGNodeType.ENTRY:
            step_type: WorkflowStepType = "start"
            description = "Start workflow"
            is_business = False

        elif node_type == CFGNodeType.EXIT:
            step_type = "end"
            description = "End workflow"
            is_business = False

        elif node_type == CFGNodeType.CONDITION:
            step_type = "decision"
            description = text or "Evaluate business condition"
            is_business = True

        elif node_type in {
            CFGNodeType.RETURN,
        }:
            step_type = "return"
            description = text or "Return from function"
            is_business = False

        elif node_type in {
            CFGNodeType.THROW,
            CFGNodeType.CATCH,
            CFGNodeType.FINALLY,
            CFGNodeType.TRY,
        }:
            step_type = "exception_handling"
            description = text or node_type.value
            is_business = False

        elif node_type in {
            CFGNodeType.SWITCH,
            CFGNodeType.CASE,
            CFGNodeType.DEFAULT,
        }:
            step_type = "decision"
            description = text or node_type.value
            is_business = True

        elif node_type in {
            CFGNodeType.BREAK,
            CFGNodeType.CONTINUE,
        }:
            step_type = "control"
            description = text or node_type.value
            is_business = False

        elif node_type == CFGNodeType.STATEMENT:
            step_type, is_business = self._classify_statement(text)

            if not text or text in {
                "LOOP_EXIT",
                "SWITCH_EXIT",
                "MATCH_EXIT",
                "TRY_EXIT",
                "DO_BODY",
            }:
                if text == "LOOP_EXIT":
                    step_type = "iteration"
                else:
                    step_type = "control"

                is_business = False

            description = text or "Execute statement"

        else:
            return None

        return WorkflowStep(
            step_id=node.node_id,
            step_type=step_type,
            description=description,
            location=node.location,
            original_node_type=node_type.value,
            is_business_step=is_business,
        )

    # =========================================================
    # BUSINESS ACTION CLASSIFICATION
    # =========================================================

    def _classify_statement(
        self,
        text: str,
    ) -> tuple[WorkflowStepType, bool]:

        normalized = self._normalize_text(text)

        if not normalized:
            return "control", False

        for step_type, patterns in self.BUSINESS_PATTERNS:
            for pattern in patterns:
                # Treat underscore as a separator between identifier words.
                # Example: validate_user must match validate.
                parts = pattern.split(r"\b")

                if len(parts) == 3:
                    compatible_pattern = (
                        r"(?<![a-z0-9])"
                        + parts[1]
                        + r"(?![a-z0-9])"
                    )
                else:
                    compatible_pattern = pattern

                if re.search(compatible_pattern, normalized):
                    return step_type, True

        return "business_action", False

    @staticmethod
    def _normalize_text(text: str) -> str:
        """Normalize identifiers for keyword matching."""

        text = re.sub(
            r"([a-z0-9])([A-Z])",
            r"\1_\2",
            text,
        )

        text = re.sub(
            r"([A-Z])([A-Z][a-z])",
            r"\1_\2",
            text,
        )

        return text.lower()
