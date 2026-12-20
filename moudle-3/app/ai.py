"""Local Ollama adapter for structured debugging guidance."""

import asyncio
import logging
import os
import re
from ipaddress import ip_address
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5-coder:3b"
DEFAULT_TIMEOUT_SECONDS = 22
MAX_ATTEMPTS = 3
logger = logging.getLogger(__name__)


class AIServiceError(RuntimeError):
    status_code = 502
    error_code = "AI_ENGINE_UNAVAILABLE"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
    ) -> None:
        self.status_code = status_code or type(self).status_code
        self.error_code = error_code or type(self).error_code
        super().__init__(message)


class AIRequestTimeout(AIServiceError):
    status_code = 504
    error_code = "LLM_TIMEOUT"


class HintDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[str]
    reference_ids: list[str] = Field(default_factory=list)


class FixDraft(HintDraft):
    suggested_code: str | None


def _read_config() -> tuple[str, str, float]:
    config = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    base_url = (config.get("OLLAMA_BASE_URL") or "").strip() or DEFAULT_BASE_URL
    model = (config.get("OLLAMA_MODEL") or "").strip() or DEFAULT_MODEL
    try:
        timeout = float(config.get("AI_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        timeout = 0

    if not _is_local_ollama_url(base_url):
        raise AIServiceError("OLLAMA_BASE_URL phải trỏ đến Ollama trên máy này.")
    if not model or any(char.isspace() for char in model):
        raise AIServiceError("OLLAMA_MODEL không hợp lệ.")
    if not 0 < timeout <= DEFAULT_TIMEOUT_SECONDS:
        raise AIServiceError(f"AI_TIMEOUT_SECONDS phải lớn hơn 0 và tối đa {DEFAULT_TIMEOUT_SECONDS}.")
    return base_url.rstrip("/"), model, timeout


def configured_timeout() -> float:
    return _read_config()[2]


def configured_ollama() -> tuple[str, str]:
    base_url, model, _ = _read_config()
    return base_url, model


def _is_loopback_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "http"
            or not parsed.hostname
            or parsed.port is None
            or parsed.path not in ("", "/")
        ):
            return False
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            return False
        if parsed.hostname.lower() == "localhost":
            return True
        return ip_address(parsed.hostname).is_loopback
    except ValueError:
        return False


def _is_local_ollama_url(value: str) -> bool:
    if _is_loopback_url(value):
        return True
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "http"
            or not parsed.hostname
            or parsed.port is None
            or parsed.path not in ("", "/")
        ):
            return False
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            return False
        return parsed.hostname.lower() == "host.docker.internal"
    except ValueError:
        return False


async def request_guidance(
    input_data: str,
    instructions: str,
    *,
    step_count: int,
    allow_code: bool,
    output_validator: Callable[[HintDraft], list[str]] | None = None,
    timeout_seconds: float | None = None,
    num_predict: int = 900,
    available_reference_ids: list[str] | None = None,
) -> HintDraft:
    base_url, model, timeout = _read_config()
    if timeout_seconds is not None:
        timeout = min(timeout, timeout_seconds)
    if timeout <= 0:
        raise AIRequestTimeout("Ngân sách thời gian xử lý AI đã hết.")
    draft_schema = FixDraft if allow_code else HintDraft
    response_schema = draft_schema.model_json_schema()
    response_schema["properties"]["steps"].update(minItems=step_count, maxItems=step_count)
    required_fields = list(response_schema.get("required") or [])
    if "reference_ids" not in required_fields:
        required_fields.append("reference_ids")
    response_schema["required"] = required_fields
    if available_reference_ids is not None:
        ref_prop = response_schema["properties"]["reference_ids"]
        if available_reference_ids:
            ref_prop["items"] = {"type": "string", "enum": available_reference_ids}
            ref_prop["description"] = "List of matching reference IDs (e.g. REF-1) from retrieved chunks."
        else:
            ref_prop["maxItems"] = 0
    base_instructions = instructions
    base_messages = [
        {"role": "system", "content": base_instructions},
        {"role": "user", "content": input_data},
    ]
    payload = {
        "model": model,
        "messages": list(base_messages),
        "format": response_schema,
        "stream": False,
        "keep_alive": "15m",
        "options": {"temperature": 0.1, "num_predict": num_predict},
    }

    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout) as client:
                for attempt in range(MAX_ATTEMPTS):
                    payload["options"]["temperature"] = 0.1 if attempt == 0 else (0.25 + 0.15 * attempt)
                    try:
                        response = await client.post(f"{base_url}/api/chat", json=payload)
                        response.raise_for_status()
                        data = response.json()
                        content = data.get("message", {}).get("content")
                        if not isinstance(content, str) or not content.strip():
                            raise ValueError("Ollama returned empty content")
                        draft = draft_schema.model_validate_json(content)
                        if len(draft.steps) != step_count or not all(step.strip() for step in draft.steps):
                            raise ValueError("Ollama returned an incomplete set of steps")
                        violations = output_validator(draft) if output_validator else []
                        if violations:
                            logger.warning(
                                "ollama_output_guard_rejected attempt=%s violations=%s",
                                attempt + 1,
                                "|".join(violations),
                            )
                            if attempt == MAX_ATTEMPTS - 1:
                                raise AIServiceError(
                                    "Ollama tiếp tục vi phạm quy tắc nội dung sau hai lần tạo lại.",
                                    error_code="GUARDRAIL_VIOLATION",
                                )
                            if allow_code:
                                retry_note = (
                                    "\n\nYÊU CẦU TẠO LẠI: Phản hồi trước vi phạm các quy tắc sau. "
                                    "Viết lại toàn bộ JSON, giữ đúng schema và loại bỏ mọi vi phạm. "
                                    "Ở Level 3, đặt toàn bộ mã nguồn đã sửa trong suggested_code dưới dạng code thuần túy hợp lệ cú pháp "
                                    "(không bọc ``` và không thêm số dòng):\n- "
                                )
                                user_correction = (
                                    "Phản hồi trên vi phạm quy tắc: "
                                    + "; ".join(violations)
                                    + ". Hãy sửa lại JSON, đặc biệt suggested_code phải là code thuần túy hợp lệ cú pháp và không có ``` hay số dòng."
                                )
                            else:
                                retry_note = (
                                    "\n\nYÊU CẦU TẠO LẠI: Phản hồi trước vi phạm các quy tắc sau. "
                                    "Viết lại toàn bộ JSON, giữ đúng schema và loại bỏ mọi vi phạm. "
                                    "TUYỆT ĐỐI KHÔNG dùng ``` hay ~~~ hay code block dưới mọi hình thức. "
                                    "Ở Level 1, bỏ biểu thức/đoạn code và không nêu nguyên nhân cụ thể. "
                                    "Ở Level 2, chỉ giữ tối đa một biểu thức ngắn chép nguyên văn từ source hoặc bỏ toàn bộ dấu backtick (`); bỏ mọi biểu thức mới. "
                                    "Hãy diễn đạt hoàn toàn bằng văn xuôi tiếng Việt:\n- "
                                )
                                bad_ticks = re.findall(r"`[^`\r\n]+`", " ".join(draft.steps))
                                bad_hint = (
                                    f" Cụ thể, hãy xóa bỏ hoàn toàn các cụm trong dấu backtick này và viết thành chữ thường: {', '.join(dict.fromkeys(bad_ticks))}."
                                    if bad_ticks
                                    else ""
                                )
                                user_correction = (
                                    "Phản hồi JSON vừa rồi vi phạm: "
                                    + "; ".join(violations)
                                    + "."
                                    + bad_hint
                                    + " Hãy viết lại toàn bộ JSON CHỈ BẰNG VĂN XUÔI TIẾNG VIỆT, không chứa bất kỳ dấu backtick (`) hay code nào."
                                )
                            payload["messages"] = [
                                {"role": "system", "content": base_instructions + retry_note + "\n- ".join(violations)},
                                {"role": "user", "content": input_data},
                                {"role": "assistant", "content": content},
                                {"role": "user", "content": user_correction},
                            ]
                            continue
                        return draft
                    except httpx.HTTPStatusError as error:
                        if error.response.status_code == 404:
                            raise AIServiceError(
                                f"Không tìm thấy model Ollama '{model}'. Hãy tải model này bằng lệnh ollama pull."
                            ) from None
                        if error.response.status_code not in (408, 429, 500, 502, 503, 504):
                            raise AIServiceError("Ollama từ chối yêu cầu chẩn đoán.") from None
                        if attempt == MAX_ATTEMPTS - 1:
                            raise AIServiceError("Ollama đang bận hoặc không thể xử lý yêu cầu.") from None
                    except (ValueError, ValidationError):
                        if attempt == MAX_ATTEMPTS - 1:
                            raise AIServiceError("Ollama trả về nội dung không đúng cấu trúc yêu cầu.") from None

                    await asyncio.sleep(0.2 * (attempt + 1))
    except (TimeoutError, httpx.TimeoutException):
        raise AIRequestTimeout("Ollama vượt quá ngân sách thời gian xử lý.") from None
    except AIServiceError:
        raise
    except httpx.HTTPError:
        raise AIServiceError("Không thể kết nối tới Ollama cục bộ.") from None

    raise AIServiceError("Ollama không trả về hướng dẫn hợp lệ.")
