import json
from dataclasses import dataclass, field
from typing import Any
import asyncio

from ai_engine.core.config import get_settings
from ai_engine.schemas.debug_case import DebugCase
from ai_engine.schemas.analysis_response import (
    Finding,
    TargetRange,
)
from ai_engine.services.guardrails.output_validator import OutputValidator
from ai_engine.services.llm.client import (
    OllamaClient,
    OllamaClientError,
)
from ai_engine.services.llm.prompts import build_debug_messages


@dataclass(frozen=True)
class GeneratedAnalysis:
    answer: str
    confidence: float | None = None
    suggested_code: str | None = None
    findings: list[Finding] = field(default_factory=list)
    target_range: TargetRange | None = None
    required_context: list[str] = field(default_factory=list)
    analysis_limitations: list[str] = field(default_factory=list)
    retries: int = 0


class LLMOutputValidationError(Exception):
    """Raised when generated output fails validation."""


class LLMGenerator:
    """Generate and validate structured debugging explanations."""

    OUTPUT_TOKENS_BY_LEVEL = {
        "Level 1": 128,
        "Level 2": 320,
        "Level 3": 384,
    }

    def __init__(self, client: OllamaClient | None = None):
        self.client = client or OllamaClient()

    @staticmethod
    def _response_schema() -> dict[str, Any]:
        """Constrain only fields consumed by the interactive client."""
        return {
            "type": "object",
            "properties": {
                "answer": {"type": "string"},
                "suggested_code": {
                    "type": ["string", "null"],
                },
                "confidence": {"type": ["number", "null"]},
            },
            "required": [
                "answer",
                "suggested_code",
                "confidence",
            ],
        }

    @staticmethod
    def _parse_response(content: str) -> GeneratedAnalysis:
        """Parse and validate the JSON returned by Ollama."""

        try:
            data = json.loads(content)

            if not isinstance(data, dict):
                raise ValueError("The JSON response must be an object.")

            answer = data.get("answer")

            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("'answer' must be a non-empty string.")

            raw_findings = data.get("findings", [])
            if not isinstance(raw_findings, list):
                raise ValueError("'findings' must be a list.")

            def normalize_confidence(value: Any) -> Any:
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and 1 < value <= 100
                ):
                    return value / 100
                return value

            findings = [
                Finding.model_validate(
                    {
                        **item,
                        "confidence": normalize_confidence(
                            item.get("confidence")
                        ),
                    }
                )
                for item in raw_findings
            ]

            raw_target_range = data.get("target_range")
            target_range = (
                TargetRange.model_validate(raw_target_range)
                if raw_target_range is not None
                else None
            )

            confidence = normalize_confidence(data.get("confidence"))
            if confidence is not None:
                if not isinstance(confidence, (int, float)):
                    raise ValueError("'confidence' must be a number or null.")

                if not 0 <= confidence <= 1:
                    raise ValueError("'confidence' must be between 0 and 1.")

            suggested_code = data.get("suggested_code")
            if suggested_code is not None and not isinstance(
                suggested_code, str
            ):
                raise ValueError("'suggested_code' must be a string or null.")

            required_context = data.get("required_context", [])
            analysis_limitations = data.get("analysis_limitations", [])

            if not isinstance(required_context, list) or not all(
                isinstance(item, str) for item in required_context
            ):
                raise ValueError("'required_context' must be a list of strings.")

            if not isinstance(analysis_limitations, list) or not all(
                isinstance(item, str) for item in analysis_limitations
            ):
                raise ValueError(
                    "'analysis_limitations' must be a list of strings."
                )

            return GeneratedAnalysis(
                answer=answer.strip(),
                confidence=confidence,
                suggested_code=suggested_code,
                findings=findings,
                target_range=target_range,
                required_context=required_context,
                analysis_limitations=analysis_limitations,
            )

        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            raise OllamaClientError(
                f"Invalid structured JSON from Ollama: {exc}"
            ) from exc

    MAX_RETRIES = 1
    DEADLINE_SECONDS = get_settings().analysis_timeout_seconds

    async def generate(
        self,
        debug_case: DebugCase,
        retrieved_context: str | None = None,
    ) -> GeneratedAnalysis:
        messages = build_debug_messages(
            debug_case=debug_case,
            retrieved_context=retrieved_context,
        )

        retries = 0
        last_error = None

        try:
            async with asyncio.timeout(self.DEADLINE_SECONDS):
                while True:
                    try:
                        content = await self.client.generate(
                            messages,
                            response_format=self._response_schema(),
                            model=(
                                get_settings().ollama_fast_model
                                if debug_case.hint_level == "Level 1"
                                else get_settings().ollama_model
                            ),
                            num_predict=self.OUTPUT_TOKENS_BY_LEVEL[
                                debug_case.hint_level
                            ],
                        )

                        result = self._parse_response(content)

                        # Level 1 and Level 2 must not return suggested fix code.
                        suggested_code = result.suggested_code
                        if debug_case.hint_level in ("Level 1", "Level 2"):
                            suggested_code = None

                        validation = OutputValidator.validate(
                            answer=result.answer,
                            hint_level=debug_case.hint_level,
                            original_code=debug_case.code_context.content,
                            suggested_code=suggested_code,
                        )

                        if not validation.is_valid:
                            issue_details = "\n".join(
                                f"- {issue.code}: {issue.message}"
                                for issue in validation.issues
                            )

                            raise LLMOutputValidationError(
                                "Generated answer failed validation:\n"
                                f"{issue_details}"
                            )

                        answer = result.answer
                        suggested_code = result.suggested_code
                        if debug_case.hint_level in ("Level 1", "Level 2"):
                            suggested_code = None
                        if (
                            debug_case.hint_level == "Level 3"
                            and (result.confidence is None or result.confidence < 0.7)
                        ):
                            suggested_code = None
                            if "chưa đủ căn cứ" not in answer.casefold():
                                answer = (
                                    f"{answer}\n\n"
                                    "Chưa đủ căn cứ để xác nhận phương án sửa "
                                    "hoàn toàn chính xác; hãy kiểm tra lại với "
                                    "ngữ cảnh đầy đủ trước khi áp dụng."
                                )

                        return GeneratedAnalysis(
                            answer=answer,
                            confidence=result.confidence,
                            suggested_code=suggested_code,
                            findings=result.findings,
                            target_range=result.target_range,
                            required_context=result.required_context,
                            analysis_limitations=result.analysis_limitations,
                            retries=retries,
                        )

                    except LLMOutputValidationError as exc:
                        last_error = exc

                    except OllamaClientError as exc:
                        # Retry malformed/empty structured responses only.
                        # Connection and timeout errors are handled separately.
                        if type(exc) is not OllamaClientError:
                            raise
                        last_error = exc

                    if retries >= self.MAX_RETRIES:
                        if isinstance(last_error, LLMOutputValidationError):
                            raise last_error

                        raise OllamaClientError(
                            "Ollama failed to return valid structured output "
                            f"after {retries} retries: {last_error}"
                        ) from last_error

                    retries += 1

                    # Give the model feedback so it can correct its output.
                    messages = [message.copy() for message in messages]
                    messages[-1]["content"] += (
                        "\n\nIMPORTANT: Your previous response was rejected. "
                        "Please regenerate the complete JSON response and "
                        "correct these issues:\n"
                        f"{last_error}\n"
                        "Follow the required JSON schema and all Hint Level "
                        "and Guardrail rules."
                    )

        except TimeoutError as exc:
            raise OllamaTimeoutError(
                "AI generation exceeded the internal deadline of "
                f"{self.DEADLINE_SECONDS:g} seconds."
            ) from exc