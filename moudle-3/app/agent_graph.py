"""LangGraph 3-node multi-agent orchestration for Module 3.

Implements Analyzer -> Mentor -> Validator with a conditional retry loop
strictly back to Mentor (preserving Analyzer analysis without re-running it)
and ZERO server-side code execution (V2 Future Work only).
"""

from __future__ import annotations

import inspect
import logging
import re
import time
from typing import Any, Awaitable, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from app.prompts import build_mentor_graph_addendum

logger = logging.getLogger(__name__)


class MentorState(TypedDict, total=False):
    request_id: str
    input_data: str
    analyzer_input_data: str
    analyzer_instructions: str
    base_instructions: str
    level: str
    allow_code: bool
    step_count: int
    available_reference_ids: list[str]
    deterministic_summary: str
    deterministic_category: str
    has_conversation_history: bool
    use_llm_analyzer: bool
    has_runtime_state: bool
    analysis_mode: str
    language: str
    user_hypothesis: str | None
    recurring_mistakes: list[str]
    internal_root_cause: str
    error_category: str
    analyzer_mode: str
    draft: Any
    violations: list[str]
    retry_count: int
    max_retries: int
    started_at: float
    timeout_seconds: float
    num_predict: int
    node_history: list[str]
    correction_message: str | None
    terminal_error: Exception | None


def _valid_category(candidate: str | None, fallback: str) -> str:
    allowed = {
        "SYNTAX",
        "COMPILATION",
        "RUNTIME",
        "LOGIC",
        "INTEGRATION",
        "QUALITY",
        "BUSINESS_RULE",
        "UNKNOWN",
    }
    normalized = (candidate or "").strip().upper()
    return normalized if normalized in allowed else fallback


async def run_mentor_agent_graph(
    initial_state: MentorState,
    *,
    analyze_fn: Callable[..., Awaitable[tuple[str, str]]] | None,
    mentor_fn: Callable[..., Awaitable[Any]],
    validate_fn: Callable[[Any], list[str]],
    raise_guardrail_error: Callable[[list[str]], Exception],
    raise_timeout_error: Callable[[float], Exception],
) -> MentorState:
    """Compile and execute the 3-node Analyzer -> Mentor -> Validator LangGraph pipeline."""

    async def analyzer_node(state: MentorState) -> dict[str, Any]:
        history = list(state.get("node_history") or [])
        history.append("analyzer")
        fallback_notes = state.get("deterministic_summary") or ""
        fallback_category = _valid_category(state.get("deterministic_category"), "UNKNOWN")

        if state.get("has_conversation_history") and state.get("level") == "Level 3" and not state.get("use_llm_analyzer"):
            return {
                "internal_root_cause": fallback_notes,
                "error_category": fallback_category,
                "analyzer_mode": "history_inherited",
                "node_history": history,
            }

        if not state.get("use_llm_analyzer") or analyze_fn is None:
            return {
                "internal_root_cause": fallback_notes,
                "error_category": fallback_category,
                "analyzer_mode": "deterministic",
                "node_history": history,
            }

        elapsed = time.monotonic() - float(state.get("started_at") or time.monotonic())
        total_budget = float(state.get("timeout_seconds") or 90.0)
        remaining = total_budget - elapsed
        if remaining <= 10.0:
            return {
                "internal_root_cause": fallback_notes,
                "error_category": fallback_category,
                "analyzer_mode": "deterministic",
                "node_history": history,
            }

        try:
            analyzer_budget = min(remaining * 0.40, 32.0)
            notes, llm_category = await analyze_fn(
                state.get("analyzer_input_data") or state.get("input_data") or "{}",
                state.get("analyzer_instructions") or "",
                timeout_seconds=analyzer_budget,
                num_predict=280,
            )
            merged_notes = notes.strip() if notes and notes.strip() else fallback_notes
            if fallback_notes and merged_notes and fallback_notes not in merged_notes:
                merged_notes = f"{fallback_notes}\n\n[Analyzer Deep Trace]\n{merged_notes}"
            return {
                "internal_root_cause": merged_notes or fallback_notes,
                "error_category": _valid_category(llm_category, fallback_category),
                "analyzer_mode": "llm_analyzer",
                "node_history": history,
            }
        except TimeoutError:
            raise raise_timeout_error(total_budget) from None
        except Exception as error:
            # Non-fatal fallback keeps unit tests and degraded providers resilient
            logger.info(
                "analyzer_node_fallback request_id=%s reason=%s",
                state.get("request_id"),
                type(error).__name__,
            )
            return {
                "internal_root_cause": fallback_notes,
                "error_category": fallback_category,
                "analyzer_mode": "deterministic_fallback",
                "node_history": history,
            }

    async def mentor_node(state: MentorState) -> dict[str, Any]:
        history = list(state.get("node_history") or [])
        history.append("mentor")

        elapsed = time.monotonic() - float(state.get("started_at") or time.monotonic())
        total_budget = float(state.get("timeout_seconds") or 90.0)
        remaining = total_budget - elapsed
        if remaining <= 0.1:
            raise raise_timeout_error(total_budget)

        # Keep the system prompt stable across retries so the provider can reuse its prompt prefix;
        # validator violations travel in correction_message as a trailing user message.
        addendum = build_mentor_graph_addendum(
            level=state.get("level") or "Level 2",
            analysis_mode=state.get("analysis_mode") or "STANDARD",
            internal_root_cause=state.get("internal_root_cause") or "",
            error_category=state.get("error_category") or "UNKNOWN",
            recurring_mistakes=list(state.get("recurring_mistakes") or []),
            user_hypothesis=state.get("user_hypothesis"),
            has_runtime_state=bool(state.get("has_runtime_state")),
        )
        full_instructions = "\n".join(
            line
            for line in [state.get("base_instructions") or "", *addendum]
            if line and line.strip()
        )
        num_predict = int(state.get("num_predict") or 500)
        if state.get("user_hypothesis"):
            num_predict += 120

        try:
            call_kwargs: dict[str, Any] = {
                "step_count": int(state.get("step_count") or 3),
                "allow_code": bool(state.get("allow_code")),
                "output_validator": validate_fn,
                "timeout_seconds": remaining,
                "num_predict": num_predict,
                "available_reference_ids": list(state.get("available_reference_ids") or []),
            }
            try:
                target_fn = getattr(mentor_fn, "side_effect", None)
                sig_fn = target_fn if callable(target_fn) else mentor_fn
                sig = inspect.signature(sig_fn)
                accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                if accepts_var_kw or "require_hypothesis_feedback" in sig.parameters:
                    call_kwargs["require_hypothesis_feedback"] = bool(
                        (state.get("user_hypothesis") or "").strip()
                    )
                if accepts_var_kw or "max_attempts" in sig.parameters:
                    call_kwargs["max_attempts"] = 1
                if accepts_var_kw or "defer_validation_retry" in sig.parameters:
                    call_kwargs["defer_validation_retry"] = True
                if accepts_var_kw or "retry_attempt" in sig.parameters:
                    call_kwargs["retry_attempt"] = int(state.get("retry_count") or 0)
                if (accepts_var_kw or "correction_message" in sig.parameters) and state.get("correction_message"):
                    call_kwargs["correction_message"] = state.get("correction_message")
            except (TypeError, ValueError):
                pass

            draft = await mentor_fn(
                state.get("input_data") or "{}",
                full_instructions,
                **call_kwargs,
            )
        except TimeoutError:
            raise raise_timeout_error(total_budget) from None
        except Exception as error:
            # Handle case where mock/direct validator raises guardrail or config AIServiceError
            if type(error).__name__ == "AIRequestTimeout":
                raise
            return {
                "draft": None,
                "violations": [str(error)],
                "terminal_error": error,
                "node_history": history,
            }

        return {
            "draft": draft,
            "terminal_error": None,
            "node_history": history,
        }

    async def validator_node(state: MentorState) -> dict[str, Any]:
        history = list(state.get("node_history") or [])
        history.append("validator")
        terminal_error = state.get("terminal_error")
        if terminal_error is not None:
            raise terminal_error

        draft = state.get("draft")
        violations = list(validate_fn(draft)) if draft is not None else ["AI không tạo được câu trả lời hợp lệ."]
        if draft is not None and (state.get("user_hypothesis") or "").strip():
            feedback = getattr(draft, "hypothesis_feedback", None)
            if feedback is None or not str(feedback).strip():
                violations.append("Chưa có nhận xét giả thuyết của học viên ở trường hypothesis_feedback.")
            elif (state.get("level") in {"Level 1", "Level 2"}) and "`" in str(feedback):
                violations.append("hypothesis_feedback ở Level 1–2 không được chứa dấu backtick (`).")

        next_retry = int(state.get("retry_count") or 0)
        correction_msg: str | None = None
        if violations:
            next_retry += 1
            joined_violations = "; ".join(violations)
            if draft is not None and state.get("level") != "Level 3":
                raw_text = " ".join(getattr(draft, "steps", []) or [])
                bad_ticks = re.findall(r"`[^`\r\n]+`", raw_text)
                bad_calls = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\([^)\r\n]*\)", raw_text)
                bad_slices = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\[[^\]\r\n]+\]", raw_text)
                forbidden = list(dict.fromkeys([*bad_ticks, *bad_calls, *bad_slices]))
                bad_hint = (
                    f" Cụ thể, hãy XÓA BỎ hoàn toàn các cụm sau và thay bằng danh từ/mô tả tiếng Việt không ngoặc/toán tử: {', '.join(forbidden[:8])}."
                    if forbidden
                    else ""
                )
                correction_msg = (
                    f"Phản hồi JSON vừa rồi vi phạm: {joined_violations}.{bad_hint} "
                    "Hãy viết lại toàn bộ JSON CHỈ BẰNG VĂN XUÔI TIẾNG VIỆT thuần túy, tuyệt đối KHÔNG dùng dấu backtick (`), cặp ngoặc hàm (), dấu ngoặc vuông [], hay biểu thức code."
                )
            else:
                correction_msg = (
                    f"Phản hồi JSON vừa rồi vi phạm: {joined_violations}. "
                    "Hãy viết lại toàn bộ JSON sửa hết mọi vi phạm trên."
                )
        return {
            "violations": violations,
            "retry_count": next_retry,
            "correction_message": correction_msg,
            "node_history": history,
        }

    def route_after_validation(state: MentorState) -> str:
        violations = state.get("violations") or []
        if not violations:
            return "end"
        max_retries = int(state.get("max_retries") if state.get("max_retries") is not None else 2)
        retry_count = int(state.get("retry_count") or 0)
        if retry_count <= max_retries:
            return "retry_mentor"
        raise raise_guardrail_error(violations)

    builder = StateGraph(MentorState)
    builder.add_node("analyzer", analyzer_node)
    builder.add_node("mentor", mentor_node)
    builder.add_node("validator", validator_node)
    builder.add_edge(START, "analyzer")
    builder.add_edge("analyzer", "mentor")
    builder.add_edge("mentor", "validator")
    builder.add_conditional_edges(
        "validator",
        route_after_validation,
        {
            "retry_mentor": "mentor",
            "end": END,
        },
    )
    graph = builder.compile()
    final_state = await graph.ainvoke(initial_state)
    return final_state
