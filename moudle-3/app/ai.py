"""LLM provider adapter (local Ollama + Cloud/GPU OpenAI-compatible) for structured debugging guidance."""

import asyncio
from dataclasses import dataclass
import logging
import os
import re
from ipaddress import ip_address
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5-coder:3b"
DEFAULT_TIMEOUT_SECONDS = 22
MAX_ATTEMPTS = 3
SUPPORTED_PROVIDERS = {"ollama", "openai_compatible"}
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


class BundleDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level1_steps: list[str]
    level2_steps: list[str]
    level3_steps: list[str]
    suggested_code: str | None
    reference_ids: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class LLMConfig:
    provider: Literal["ollama", "openai_compatible"]
    base_url: str
    model: str
    timeout: float
    api_key: str = ""
    allow_remote: bool = False


def _parse_bool(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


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


def _is_valid_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            return False
        _ = parsed.port
        return True
    except ValueError:
        return False


def _model_override_for_level(config: dict[str, str | None], level: str | None) -> str:
    if not level:
        return ""
    suffix = level.replace(" ", "").upper()  # "Level 1" -> "LEVEL1"
    return (config.get(f"LLM_MODEL_{suffix}") or "").strip()


def single_shot_bundle_enabled() -> bool:
    config = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    raw = config.get("ENABLE_SINGLE_SHOT_BUNDLE")
    if raw is None or not str(raw).strip():
        return True
    return _parse_bool(str(raw))


def _read_config(level: str | None = None) -> LLMConfig:
    config = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    raw_provider = (config.get("LLM_PROVIDER") or "ollama").strip().lower()
    provider_aliases = {"openai": "openai_compatible"}
    provider = provider_aliases.get(raw_provider, raw_provider)
    if provider not in SUPPORTED_PROVIDERS:
        raise AIServiceError(
            f"LLM_PROVIDER '{raw_provider}' không được hỗ trợ (dùng 'ollama' hoặc 'openai_compatible').",
            error_code="AI_CONFIGURATION_INVALID",
        )

    allow_remote = _parse_bool(config.get("ALLOW_REMOTE_OLLAMA") or config.get("LLM_ALLOW_REMOTE"))
    api_key = (config.get("LLM_API_KEY") or config.get("OPENAI_API_KEY") or "").strip()
    level_model = _model_override_for_level(config, level)

    try:
        timeout = float(config.get("AI_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        timeout = 0
    if not 0 < timeout <= DEFAULT_TIMEOUT_SECONDS:
        raise AIServiceError(
            f"AI_TIMEOUT_SECONDS phải lớn hơn 0 và tối đa {DEFAULT_TIMEOUT_SECONDS}.",
            error_code="AI_CONFIGURATION_INVALID",
        )

    if provider == "ollama":
        base_url = (config.get("OLLAMA_BASE_URL") or config.get("LLM_BASE_URL") or "").strip() or DEFAULT_BASE_URL
        model = level_model or (config.get("OLLAMA_MODEL") or config.get("LLM_MODEL") or "").strip() or DEFAULT_MODEL
        if not model or any(char.isspace() for char in model):
            raise AIServiceError("OLLAMA_MODEL không hợp lệ.", error_code="AI_CONFIGURATION_INVALID")
        if allow_remote:
            if not _is_valid_http_url(base_url):
                raise AIServiceError("OLLAMA_BASE_URL phải là URL http:// hoặc https:// hợp lệ.")
        elif not _is_local_ollama_url(base_url):
            raise AIServiceError(
                "OLLAMA_BASE_URL phải trỏ đến Ollama trên máy này "
                "(hoặc bật ALLOW_REMOTE_OLLAMA=true / LLM_PROVIDER=openai_compatible để dùng GPU Server/Cloud LLM)."
            )
        return LLMConfig(
            provider="ollama",
            base_url=base_url.rstrip("/"),
            model=model,
            timeout=timeout,
            api_key=api_key,
            allow_remote=allow_remote,
        )

    base_url = (
        config.get("LLM_BASE_URL")
        or config.get("OPENAI_BASE_URL")
        or config.get("OLLAMA_BASE_URL")
        or ""
    ).strip()
    model = level_model or (config.get("LLM_MODEL") or config.get("OLLAMA_MODEL") or "").strip() or DEFAULT_MODEL
    if not base_url or not _is_valid_http_url(base_url):
        raise AIServiceError(
            "LLM_BASE_URL phải là URL http:// hoặc https:// hợp lệ khi dùng LLM_PROVIDER=openai_compatible.",
            error_code="AI_CONFIGURATION_INVALID",
        )
    if not model or any(char.isspace() for char in model):
        raise AIServiceError("LLM_MODEL không hợp lệ.", error_code="AI_CONFIGURATION_INVALID")
    return LLMConfig(
        provider="openai_compatible",
        base_url=base_url.rstrip("/"),
        model=model,
        timeout=timeout,
        api_key=api_key,
        allow_remote=True,
    )


def configured_timeout() -> float:
    return _read_config().timeout


def configured_ollama() -> tuple[str, str]:
    cfg = _read_config()
    return cfg.base_url, cfg.model


def configured_llm(level: str | None = None) -> LLMConfig:
    return _read_config(level=level)


def _provider_label(cfg: LLMConfig) -> str:
    return "Ollama" if cfg.provider == "ollama" else "Cloud/GPU LLM Provider"


def _openai_chat_url(base_url: str) -> str:
    trimmed = base_url.rstrip("/")
    return trimmed if trimmed.endswith("/chat/completions") else f"{trimmed}/chat/completions"


def _openai_models_url(base_url: str) -> str:
    trimmed = base_url.rstrip("/")
    if trimmed.endswith("/chat/completions"):
        return trimmed[: -len("/chat/completions")] + "/models"
    return f"{trimmed}/models"


def _extract_json_content(raw_text: str) -> str:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _build_auth_headers(cfg: LLMConfig) -> dict[str, str]:
    if not cfg.api_key:
        return {}
    return {"Authorization": f"Bearer {cfg.api_key}"}


async def check_llm_health(cfg: LLMConfig | None = None) -> tuple[str, str, str]:
    """Probe the configured LLM endpoint and return (provider, model, llm_status)."""
    resolved = cfg or _read_config()
    headers = _build_auth_headers(resolved)
    req_kwargs = {"headers": headers} if headers else {}

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            if resolved.provider == "ollama":
                response = await client.get(f"{resolved.base_url}/api/tags", **req_kwargs)
                response.raise_for_status()
                body = response.json()
                model_tags = body.get("models", []) if isinstance(body, dict) else []
                ready = any(
                    item.get("name") == resolved.model or item.get("model") == resolved.model
                    for item in model_tags
                    if isinstance(item, dict)
                )
                return resolved.provider, resolved.model, ("up" if ready else "model_missing")

            models_url = _openai_models_url(resolved.base_url)
            response = await client.get(models_url, **req_kwargs)
            if response.status_code in (401, 403):
                return resolved.provider, resolved.model, "auth_error"
            response.raise_for_status()
            body = response.json()
            entries = body.get("data", []) if isinstance(body, dict) else []
            if not entries:
                return resolved.provider, resolved.model, "up"
            ready = any(
                isinstance(item, dict)
                and (
                    item.get("id") == resolved.model
                    or str(item.get("id", "")).endswith(f"/{resolved.model}")
                )
                for item in entries
            )
            return resolved.provider, resolved.model, ("up" if ready else "model_missing")
    except httpx.HTTPStatusError as error:
        if error.response.status_code in (401, 403):
            return resolved.provider, resolved.model, "auth_error"
        return resolved.provider, resolved.model, "unavailable"
    except (httpx.HTTPError, ValueError, TypeError):
        return resolved.provider, resolved.model, "unavailable"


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
    level: str | None = None,
) -> HintDraft:
    cfg = _read_config(level=level)
    timeout = cfg.timeout
    if timeout_seconds is not None:
        timeout = min(timeout, timeout_seconds)
    if timeout <= 0:
        raise AIRequestTimeout("Ngân sách thời gian xử lý AI đã hết.")

    draft_schema = FixDraft if allow_code else HintDraft
    response_schema = draft_schema.model_json_schema()
    response_schema["additionalProperties"] = False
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

    provider_name = _provider_label(cfg)
    base_instructions = instructions
    if cfg.provider == "openai_compatible":
        schema_keys = '"steps", "reference_ids"' + (', "suggested_code"' if allow_code else "")
        base_instructions = (
            f"{instructions}\n"
            f"BẮT BUỘC trả về JSON hợp lệ duy nhất khớp chính xác các khóa ({schema_keys}); "
            f"mảng steps có đúng {step_count} phần tử chuỗi không rỗng."
        )

    base_messages = [
        {"role": "system", "content": base_instructions},
        {"role": "user", "content": input_data},
    ]

    if cfg.provider == "ollama":
        endpoint = f"{cfg.base_url}/api/chat"
        payload: dict = {
            "model": cfg.model,
            "messages": list(base_messages),
            "format": response_schema,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.1, "num_predict": num_predict},
        }
    else:
        endpoint = _openai_chat_url(cfg.base_url)
        payload = {
            "model": cfg.model,
            "messages": list(base_messages),
            "temperature": 0.1,
            "max_tokens": num_predict,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "mentor_guidance",
                    "strict": True,
                    "schema": response_schema,
                },
            },
        }

    headers = _build_auth_headers(cfg)
    use_json_object_fallback = False

    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout) as client:
                for attempt in range(MAX_ATTEMPTS):
                    temp = 0.1 if attempt == 0 else (0.25 + 0.15 * attempt)
                    if cfg.provider == "ollama":
                        payload["options"]["temperature"] = temp
                    else:
                        payload["temperature"] = temp
                        if use_json_object_fallback:
                            payload["response_format"] = {"type": "json_object"}

                    try:
                        post_kwargs = {"json": payload}
                        if headers:
                            post_kwargs["headers"] = headers
                        response = await client.post(endpoint, **post_kwargs)

                        # Some OpenAI-compatible gateways support json_object but reject json_schema with HTTP 400/422.
                        if (
                            cfg.provider == "openai_compatible"
                            and response.status_code in (400, 422)
                            and not use_json_object_fallback
                        ):
                            use_json_object_fallback = True
                            payload["response_format"] = {"type": "json_object"}
                            retry_kwargs = {"json": payload}
                            if headers:
                                retry_kwargs["headers"] = headers
                            response = await client.post(endpoint, **retry_kwargs)

                        response.raise_for_status()
                        data = response.json()
                        if cfg.provider == "ollama":
                            content = data.get("message", {}).get("content")
                        else:
                            choices = data.get("choices") or []
                            content = (
                                choices[0].get("message", {}).get("content")
                                if choices and isinstance(choices[0], dict)
                                else None
                            )
                        if not isinstance(content, str) or not content.strip():
                            raise ValueError(f"{provider_name} returned empty content")

                        normalized_content = _extract_json_content(content)
                        draft = draft_schema.model_validate_json(normalized_content)
                        if len(draft.steps) != step_count or not all(step.strip() for step in draft.steps):
                            raise ValueError(f"{provider_name} returned an incomplete set of steps")

                        violations = output_validator(draft) if output_validator else []
                        if violations:
                            logger.warning(
                                "llm_output_guard_rejected provider=%s attempt=%s violations=%s",
                                cfg.provider,
                                attempt + 1,
                                "|".join(violations),
                            )
                            if attempt == MAX_ATTEMPTS - 1:
                                raise AIServiceError(
                                    f"{provider_name} tiếp tục vi phạm quy tắc nội dung sau hai lần tạo lại.",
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
                        status_code = error.response.status_code
                        if status_code in (401, 403):
                            raise AIServiceError(
                                f"Xác thực với {provider_name} thất bại (kiểm tra LLM_API_KEY).",
                                status_code=503,
                                error_code="AI_CONFIGURATION_INVALID",
                            ) from None
                        if status_code == 404:
                            hint = (
                                f"Không tìm thấy model '{cfg.model}' tại {provider_name}. Hãy kiểm tra tên model hoặc tải model."
                                if cfg.provider == "ollama"
                                else f"Không tìm thấy endpoint hoặc model '{cfg.model}' tại {provider_name}."
                            )
                            raise AIServiceError(hint) from None
                        if status_code not in (408, 429, 500, 502, 503, 504):
                            raise AIServiceError(f"{provider_name} từ chối yêu cầu chẩn đoán.") from None
                        if attempt == MAX_ATTEMPTS - 1:
                            raise AIServiceError(f"{provider_name} đang bận hoặc quá tải (HTTP {status_code}).") from None
                    except (ValueError, ValidationError):
                        if attempt == MAX_ATTEMPTS - 1:
                            raise AIServiceError(f"{provider_name} trả về nội dung không đúng cấu trúc yêu cầu.") from None

                    await asyncio.sleep(0.2 * (attempt + 1))
    except (TimeoutError, httpx.TimeoutException):
        raise AIRequestTimeout(f"{provider_name} vượt quá ngân sách thời gian xử lý.") from None
    except AIServiceError:
        raise
    except httpx.HTTPError:
        location = "Ollama cục bộ" if cfg.provider == "ollama" and not cfg.allow_remote else provider_name
        raise AIServiceError(f"Không thể kết nối tới {location}.") from None

    raise AIServiceError(f"{provider_name} không trả về hướng dẫn hợp lệ.")


async def request_bundle_guidance(
    input_data: str,
    instructions: str,
    *,
    output_validator: Callable[[BundleDraft], list[str]] | None = None,
    timeout_seconds: float | None = None,
    num_predict: int = 750,
    available_reference_ids: list[str] | None = None,
    max_attempts: int = 2,
) -> BundleDraft:
    """Single-Shot 3-in-1 call: generate Level 1, Level 2, Level 3 + suggested_code in one LLM call."""
    cfg = _read_config(level="Level 3")
    timeout = cfg.timeout
    if timeout_seconds is not None:
        timeout = min(timeout, timeout_seconds)
    if timeout <= 0:
        raise AIRequestTimeout("Ngân sách thời gian xử lý AI đã hết.")

    response_schema = BundleDraft.model_json_schema()
    response_schema["additionalProperties"] = False
    for key in ("level1_steps", "level2_steps", "level3_steps"):
        response_schema["properties"][key].update(minItems=2, maxItems=2)
    required_fields = [
        "level1_steps",
        "level2_steps",
        "level3_steps",
        "suggested_code",
        "reference_ids",
    ]
    response_schema["required"] = required_fields
    if available_reference_ids is not None:
        ref_prop = response_schema["properties"]["reference_ids"]
        if available_reference_ids:
            ref_prop["items"] = {"type": "string", "enum": available_reference_ids}
            ref_prop["description"] = "List of matching reference IDs (e.g. REF-1) from retrieved chunks."
        else:
            ref_prop["maxItems"] = 0

    provider_name = _provider_label(cfg)
    base_instructions = instructions
    if cfg.provider == "openai_compatible":
        base_instructions = (
            f"{instructions}\n"
            'BẮT BUỘC trả về JSON hợp lệ duy nhất khớp đúng các khóa ("level1_steps", "level2_steps", "level3_steps", "suggested_code", "reference_ids"); '
            "mỗi mảng *_steps có đúng 2 phần tử chuỗi tiếng Việt không rỗng."
        )

    base_messages = [
        {"role": "system", "content": base_instructions},
        {"role": "user", "content": input_data},
    ]

    if cfg.provider == "ollama":
        endpoint = f"{cfg.base_url}/api/chat"
        payload: dict = {
            "model": cfg.model,
            "messages": list(base_messages),
            "format": response_schema,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.1, "num_predict": num_predict},
        }
    else:
        endpoint = _openai_chat_url(cfg.base_url)
        payload = {
            "model": cfg.model,
            "messages": list(base_messages),
            "temperature": 0.1,
            "max_tokens": num_predict,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "mentor_guidance_bundle",
                    "strict": True,
                    "schema": response_schema,
                },
            },
        }

    headers = _build_auth_headers(cfg)
    use_json_object_fallback = False

    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout) as client:
                for attempt in range(max_attempts):
                    temp = 0.1 if attempt == 0 else 0.25
                    if cfg.provider == "ollama":
                        payload["options"]["temperature"] = temp
                    else:
                        payload["temperature"] = temp
                        if use_json_object_fallback:
                            payload["response_format"] = {"type": "json_object"}

                    try:
                        post_kwargs = {"json": payload}
                        if headers:
                            post_kwargs["headers"] = headers
                        response = await client.post(endpoint, **post_kwargs)
                        if (
                            cfg.provider == "openai_compatible"
                            and response.status_code in (400, 422)
                            and not use_json_object_fallback
                        ):
                            use_json_object_fallback = True
                            payload["response_format"] = {"type": "json_object"}
                            retry_kwargs = {"json": payload}
                            if headers:
                                retry_kwargs["headers"] = headers
                            response = await client.post(endpoint, **retry_kwargs)
                        response.raise_for_status()
                        data = response.json()
                        if cfg.provider == "ollama":
                            content = data.get("message", {}).get("content")
                        else:
                            choices = data.get("choices") or []
                            content = (
                                choices[0].get("message", {}).get("content")
                                if choices and isinstance(choices[0], dict)
                                else None
                            )
                        if not isinstance(content, str) or not content.strip():
                            raise ValueError(f"{provider_name} returned empty bundle content")

                        normalized_content = _extract_json_content(content)
                        bundle = BundleDraft.model_validate_json(normalized_content)
                        if (
                            len(bundle.level1_steps) != 2
                            or len(bundle.level2_steps) != 2
                            or len(bundle.level3_steps) != 2
                            or not all(s.strip() for s in bundle.level1_steps + bundle.level2_steps + bundle.level3_steps)
                        ):
                            raise ValueError(f"{provider_name} returned incomplete 3-level bundle")

                        violations = output_validator(bundle) if output_validator else []
                        if violations:
                            logger.warning(
                                "llm_bundle_guard_rejected provider=%s attempt=%s violations=%s",
                                cfg.provider,
                                attempt + 1,
                                "|".join(violations),
                            )
                            if attempt == max_attempts - 1:
                                raise AIServiceError(
                                    "Bundle 3 cấp độ chưa đạt guardrail sau khi thử lại.",
                                    error_code="GUARDRAIL_VIOLATION",
                                )
                            user_correction = (
                                "Phản hồi JSON 3 cấp độ vi phạm: "
                                + "; ".join(violations)
                                + ". Hãy viết lại toàn bộ JSON: level1_steps và level2_steps TUYỆT ĐỐI KHÔNG chứa backtick (`), ``` hay code; "
                                "mỗi cấp đúng 2 câu ngắn không lặp nội dung cấp khác; suggested_code là code thuần túy hợp lệ cú pháp."
                            )
                            payload["messages"] = [
                                {"role": "system", "content": base_instructions},
                                {"role": "user", "content": input_data},
                                {"role": "assistant", "content": content},
                                {"role": "user", "content": user_correction},
                            ]
                            continue
                        return bundle
                    except httpx.HTTPStatusError as error:
                        status_code = error.response.status_code
                        if status_code in (401, 403):
                            raise AIServiceError(
                                f"Xác thực với {provider_name} thất bại (kiểm tra LLM_API_KEY).",
                                status_code=503,
                                error_code="AI_CONFIGURATION_INVALID",
                            ) from None
                        if attempt == max_attempts - 1:
                            raise AIServiceError(f"{provider_name} trả HTTP {status_code} khi sinh bundle.") from None
                    except (ValueError, ValidationError):
                        if attempt == max_attempts - 1:
                            raise AIServiceError(f"{provider_name} trả JSON bundle không hợp lệ.") from None

                    await asyncio.sleep(0.15)
    except (TimeoutError, httpx.TimeoutException):
        raise AIRequestTimeout(f"{provider_name} vượt quá thời gian xử lý bundle.") from None
    except AIServiceError:
        raise
    except httpx.HTTPError:
        location = "Ollama cục bộ" if cfg.provider == "ollama" and not cfg.allow_remote else provider_name
        raise AIServiceError(f"Không thể kết nối tới {location}.") from None

    raise AIServiceError(f"{provider_name} không trả về bundle hợp lệ.")
