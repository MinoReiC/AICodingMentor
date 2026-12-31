"""LLM provider adapter (local Ollama + Cloud/GPU OpenAI-compatible) for structured debugging guidance."""

import asyncio
from dataclasses import dataclass
import difflib
import json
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
DEFAULT_TIMEOUT_SECONDS = 170
MAX_TIMEOUT_SECONDS = 180
DEFAULT_NUM_CTX = 8192
MIN_NUM_CTX = 2048
MAX_NUM_CTX = 32768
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
    hypothesis_feedback: str | None = None


class FixDraft(HintDraft):
    suggested_code: str | None


class _StepRewriteDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: str


_STEP_TITLES_BY_COUNT: dict[int, tuple[str, ...]] = {
    2: ("Dấu hiệu cần quan sát", "Câu hỏi gợi mở"),
    3: ("Dấu hiệu", "Nguyên nhân", "Cách xác nhận"),
    4: ("Dấu hiệu", "Nguyên nhân", "Hướng sửa", "Kiểm chứng"),
}
_STEP_ROLE_INSTRUCTIONS = {
    "Dấu hiệu": "Nêu rõ vị trí lỗi (tên hàm, số dòng nếu có) và biểu hiện bất thường quan sát được.",
    "Dấu hiệu cần quan sát": "Nêu rõ vùng mã cần quan sát và biểu hiện bất thường, không tiết lộ đáp án.",
    "Nguyên nhân": "Giải thích vì sao lỗi xảy ra dựa trên luồng thực thi của mã.",
    "Cách xác nhận": "Mô tả cách chạy thử hoặc kiểm tra để người học tự xác nhận nguyên nhân.",
    "Hướng sửa": (
        "Chỉ mô tả thay đổi mã tối thiểu cần làm; nếu có mã gốc và mã đã sửa, chỉ nêu đúng khác biệt "
        "giữa hai mã, không tự đề xuất cách sửa khác và không viết lại mã."
    ),
    "Kiểm chứng": "Mô tả cách chạy lại chương trình và các ca kiểm thử biên phù hợp với lỗi đã nêu.",
    "Câu hỏi gợi mở": (
        "Đặt câu hỏi gợi mở giúp người học tự quan sát vị trí hoặc điều kiện bất thường, "
        "không tiết lộ đáp án hay mã sửa."
    ),
}
_STEP_REPAIR_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"Bước\s*\d+\s*[:.)\-–—]\s*"
    r"|(?:Bước\s*\d+\s*)?(?:Dấu hiệu cần quan sát|Dấu hiệu|Câu hỏi gợi mở|Nguyên nhân|Cách xác nhận|Hướng sửa|Kiểm chứng)\s*[:：\-–—]\s*"
    r")",
    re.IGNORECASE,
)
_CODE_LIKE_STEP_RE = re.compile(
    r"\n|^\s*(?:def|class|for|while|if|elif|else|return|import|from|const|let|var|function)\b"
    r"|[;{}]|(?:\+=|-=|\*=|//)"
)


class AnalysisDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_cause_notes: str = Field(min_length=1)
    error_category: Literal[
        "SYNTAX",
        "COMPILATION",
        "RUNTIME",
        "LOGIC",
        "INTEGRATION",
        "QUALITY",
        "BUSINESS_RULE",
        "UNKNOWN",
    ] = "UNKNOWN"
    dry_run_trace: str = ""


@dataclass(frozen=True)
class LLMConfig:
    provider: Literal["ollama", "openai_compatible"]
    base_url: str
    model: str
    timeout: float
    api_key: str = ""
    allow_remote: bool = False
    num_ctx: int = DEFAULT_NUM_CTX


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


def _read_config() -> LLMConfig:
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

    try:
        timeout = float(config.get("AI_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        timeout = 0
    if not 0 < timeout <= MAX_TIMEOUT_SECONDS:
        raise AIServiceError(
            f"AI_TIMEOUT_SECONDS phải lớn hơn 0 và tối đa {MAX_TIMEOUT_SECONDS}.",
            error_code="AI_CONFIGURATION_INVALID",
        )

    raw_num_ctx = str(config.get("OLLAMA_NUM_CTX") or "").strip()
    num_ctx = DEFAULT_NUM_CTX
    if raw_num_ctx:
        try:
            num_ctx = int(raw_num_ctx)
        except ValueError:
            num_ctx = 0
        if not MIN_NUM_CTX <= num_ctx <= MAX_NUM_CTX:
            raise AIServiceError(
                f"OLLAMA_NUM_CTX phải nằm trong khoảng {MIN_NUM_CTX}–{MAX_NUM_CTX}.",
                error_code="AI_CONFIGURATION_INVALID",
            )

    if provider == "ollama":
        base_url = (config.get("OLLAMA_BASE_URL") or config.get("LLM_BASE_URL") or "").strip() or DEFAULT_BASE_URL
        model = (config.get("OLLAMA_MODEL") or config.get("LLM_MODEL") or "").strip() or DEFAULT_MODEL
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
            num_ctx=num_ctx,
        )

    base_url = (
        config.get("LLM_BASE_URL")
        or config.get("OPENAI_BASE_URL")
        or config.get("OLLAMA_BASE_URL")
        or ""
    ).strip()
    model = (config.get("LLM_MODEL") or config.get("OLLAMA_MODEL") or "").strip() or DEFAULT_MODEL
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
        num_ctx=num_ctx,
    )


def configured_timeout() -> float:
    return _read_config().timeout


def configured_ollama() -> tuple[str, str]:
    cfg = _read_config()
    return cfg.base_url, cfg.model


def configured_llm() -> LLMConfig:
    return _read_config()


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


def _step_text_violation_indices(
    violations: list[str],
    *,
    step_count: int,
) -> list[int] | None:
    if not violations:
        return None
    indices: set[int] = set()
    for violation in violations:
        match = re.match(r"^\s*Bước\s+(\d+)\b", violation)
        if not match:
            return None
        index = int(match.group(1)) - 1
        if not 0 <= index < step_count:
            return None
        indices.add(index)
    return sorted(indices)


def _extract_repair_source(input_data: str) -> tuple[str | None, int | None]:
    try:
        payload = json.loads(input_data)
    except (TypeError, ValueError):
        return None, None
    if not isinstance(payload, dict):
        return None, None
    context = payload.get("request_context_untrusted")
    if not isinstance(context, dict):
        return None, None
    raw_offset = context.get("line_offset")
    line_offset = raw_offset if isinstance(raw_offset, int) and raw_offset > 0 else None
    snippet = context.get("code_snippet")
    if isinstance(snippet, str) and snippet.strip():
        return snippet.strip()[:1800], line_offset
    context_pack = context.get("context_pack")
    if isinstance(context_pack, dict):
        windows = context_pack.get("focus_windows") or []
        chunks = [
            str(window.get("code") or "")
            for window in windows
            if isinstance(window, dict) and str(window.get("code") or "").strip()
        ]
        if chunks:
            return "\n".join(chunks).strip()[:1800], line_offset
    return None, line_offset


def _deterministic_fix_step(
    source_code: str | None,
    fixed_code: str | None,
    line_offset: int | None,
) -> str | None:
    if not source_code or not fixed_code:
        return None
    source_lines = [line.rstrip() for line in source_code.splitlines()]
    fixed_lines = [line.rstrip() for line in fixed_code.splitlines()]
    matcher = difflib.SequenceMatcher(
        a=[line.strip() for line in source_lines],
        b=[line.strip() for line in fixed_lines],
        autojunk=False,
    )
    changes = [opcode for opcode in matcher.get_opcodes() if opcode[0] != "equal"]
    if not changes:
        return None
    base_line = line_offset or 1
    if len(changes) == 1:
        tag, i1, i2, j1, j2 = changes[0]
        if tag == "replace" and i2 - i1 == 1 and j2 - j1 == 1:
            old = source_lines[i1].strip()
            new = fixed_lines[j1].strip()
            if old != new and old and new:
                return f"Thay đổi dòng {base_line + i1} từ {old} thành {new} để khắc phục lỗi đã nêu."
        if tag == "replace" and i1 < i2:
            labels = ", ".join(str(base_line + index) for index in range(i1, i2))
            return f"Thay đổi nội dung các dòng {labels} theo bản mã đã sửa để khắc phục lỗi đã nêu."
        if tag == "insert":
            inserted = " ".join(line.strip() for line in fixed_lines[j1:j2] if line.strip())
            if inserted:
                return f"Bổ sung nội dung {inserted} vào dòng {base_line + i1} để khắc phục lỗi đã nêu."
        if tag == "delete" and i1 < i2:
            labels = ", ".join(str(base_line + index) for index in range(i1, i2))
            return f"Loại bỏ nội dung tại dòng {labels} theo bản mã đã sửa để khắc phục lỗi đã nêu."
    line_numbers: set[int] = set()
    for tag, i1, i2, _, _ in changes:
        if i2 > i1:
            line_numbers.update(base_line + index for index in range(i1, i2))
        elif tag == "insert":
            line_numbers.add(base_line + i1)
    if line_numbers:
        labels = ", ".join(str(number) for number in sorted(line_numbers)[:5])
        return f"Thay đổi nội dung tại các dòng {labels} theo bản mã đã sửa để khắc phục lỗi đã nêu."
    return None


def _clean_repaired_step(text: str) -> str:
    cleaned = text.strip().strip('"').strip()
    for _ in range(2):
        updated = _STEP_REPAIR_PREFIX_RE.sub("", cleaned, count=1).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned.replace("`", "").replace("~~~", "").strip()


def _repair_step_violation_flags(violations: list[str]) -> tuple[bool, bool, bool]:
    joined = " ".join(violations).casefold()
    needs_translation = "tiếng việt" in joined and any(
        token in joined for token in ("không phải", "chưa phải", "tiếng anh")
    )
    needs_expand = "quá ngắn" in joined or "hoặc rỗng" in joined
    needs_clean = "tên khóa" in joined or "chép lại" in joined
    return needs_translation, needs_expand, needs_clean


async def _rewrite_step_in_vietnamese(
    client: httpx.AsyncClient,
    *,
    endpoint: str,
    headers: dict[str, str],
    cfg: LLMConfig,
    title: str,
    current: str,
    violations: list[str],
    other_steps: list[str],
    source_code: str | None = None,
    fixed_code: str | None = None,
) -> str | None:
    needs_translation, needs_expand, needs_clean = _repair_step_violation_flags(violations)
    current_text = (current or "").strip()
    code_like_current = bool(current_text) and bool(_CODE_LIKE_STEP_RE.search(current_text))
    if code_like_current:
        needs_translation = False
        needs_clean = True
    if needs_translation and not needs_expand and current_text:
        system_prompt = (
            "Bạn dịch một bước hướng dẫn gỡ lỗi sang tiếng Việt có dấu. Giữ nguyên mọi chi tiết kỹ thuật, tên hàm và ý nghĩa; "
            "viết thành 1 câu tiếng Việt hoàn chỉnh, không thêm tiêu đề hay đánh số, không dùng backtick hay khối code. "
            "Chỉ trả JSON {\"step\": \"...\"}."
        )
        user_prompt = f"Viết lại bước '{title}' sau thành tiếng Việt có dấu: {current_text}"
    else:
        role_instruction = _STEP_ROLE_INSTRUCTIONS.get(title, "Viết đúng vai trò của bước.")
        reasons: list[str] = []
        if needs_expand:
            reasons.append("bước này quá ngắn hoặc chỉ có tiêu đề, hãy viết câu đầy đủ theo vai trò")
        if needs_translation:
            reasons.append("bước này chưa phải tiếng Việt có dấu, hãy dịch và viết lại bằng tiếng Việt")
        if needs_clean or not reasons:
            reasons.append("nội dung hiện tại chưa hợp lệ hoặc lặp lại hướng dẫn, hãy viết lại nội dung đúng vai trò")
        display_current = "(nội dung hiện tại không hợp lệ, hãy viết lại từ đầu)" if needs_clean else (current_text or "(trống)")
        parts = [
            f"Vai trò bước: {title}",
            f"Nội dung hiện tại: {display_current}",
            f"Yêu cầu vai trò: {role_instruction}",
            "Lỗi cần khắc phục: " + "; ".join(reasons) + ".",
        ]
        if other_steps:
            parts.append("Các bước khác để tham khảo:\n" + "\n".join(other_steps))
        if title == "Hướng sửa" and source_code and fixed_code:
            parts.append(
                "Mã gốc:\n"
                + source_code
                + "\nMã đã sửa:\n"
                + fixed_code
                + "\nHãy chỉ mô tả thay đổi nhỏ nhất từ mã gốc sang mã đã sửa, không tự đề xuất cách khác."
            )
        system_prompt = (
            "Bạn viết nội dung một bước hướng dẫn gỡ lỗi bằng tiếng Việt có dấu. Viết đúng vai trò của bước, thành 1–2 câu văn xuôi "
            "hoàn chỉnh và cụ thể; toàn bộ câu trả lời phải là tiếng Việt có dấu kể cả khi nội dung hiện tại bằng tiếng Anh; "
            "không nhắc tên khóa nội bộ, không chép lại câu hướng dẫn hệ thống; không thêm tiêu đề, số thứ tự, backtick hay khối code; "
            "chỉ dùng thông tin trong dữ liệu được cung cấp, không bịa thêm. Chỉ trả JSON {\"step\": \"...\"}."
        )
        user_prompt = "\n\n".join(parts)

    schema = {
        "type": "object",
        "properties": {"step": {"type": "string"}},
        "required": ["step"],
        "additionalProperties": False,
    }
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    num_predict = 180
    if cfg.provider == "ollama":
        payload: dict = {
            "model": cfg.model,
            "messages": messages,
            "format": schema,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.1, "num_predict": num_predict, "num_ctx": cfg.num_ctx},
        }
    else:
        payload = {
            "model": cfg.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": num_predict,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "vietnamese_step", "strict": True, "schema": schema},
            },
        }
    post_kwargs: dict = {"json": payload}
    if headers:
        post_kwargs["headers"] = headers
    response = await client.post(endpoint, **post_kwargs)
    response.raise_for_status()
    data = response.json()
    if cfg.provider == "ollama":
        if data.get("done_reason") == "length":
            logger.warning("llm_step_repair_truncated provider=%s", cfg.provider)
            return None
        content = data.get("message", {}).get("content")
    else:
        choices = data.get("choices") or []
        if choices and isinstance(choices[0], dict) and choices[0].get("finish_reason") == "length":
            logger.warning("llm_step_repair_truncated provider=%s", cfg.provider)
            return None
        content = choices[0].get("message", {}).get("content") if choices and isinstance(choices[0], dict) else None
    if not isinstance(content, str) or not content.strip():
        logger.warning("llm_step_repair_empty provider=%s", cfg.provider)
        return None
    rewritten = _StepRewriteDraft.model_validate_json(_extract_json_content(content))
    cleaned = _clean_repaired_step(rewritten.step)
    if not cleaned:
        logger.warning("llm_step_repair_bad_count provider=%s expected=1 got=0", cfg.provider)
        return None
    return cleaned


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


async def request_analysis_notes(
    input_data: str,
    instructions: str,
    *,
    timeout_seconds: float | None = None,
    num_predict: int = 280,
) -> tuple[str, str]:
    """Run lightweight Analyzer Agent call to produce private evidence-based root cause notes."""
    cfg = _read_config()
    timeout = cfg.timeout
    if timeout_seconds is not None:
        timeout = min(timeout, timeout_seconds)
    if timeout <= 0:
        raise AIRequestTimeout("Ngân sách thời gian Analyzer Node đã hết.")

    response_schema = AnalysisDraft.model_json_schema()
    response_schema["additionalProperties"] = False
    provider_name = _provider_label(cfg)
    messages = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": input_data},
    ]

    if cfg.provider == "ollama":
        endpoint = f"{cfg.base_url}/api/chat"
        payload: dict = {
            "model": cfg.model,
            "messages": messages,
            "format": response_schema,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.1, "num_predict": num_predict, "num_ctx": cfg.num_ctx},
        }
    else:
        endpoint = _openai_chat_url(cfg.base_url)
        payload = {
            "model": cfg.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": num_predict,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "analyzer_notes",
                    "strict": True,
                    "schema": response_schema,
                },
            },
        }

    headers = _build_auth_headers(cfg)
    client_timeout = httpx.Timeout(timeout, connect=min(timeout, 2.5))
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=client_timeout) as client:
                post_kwargs: dict = {"json": payload}
                if headers:
                    post_kwargs["headers"] = headers
                response = await client.post(endpoint, **post_kwargs)
                if cfg.provider == "openai_compatible" and response.status_code in (400, 422):
                    payload["response_format"] = {"type": "json_object"}
                    response = await client.post(endpoint, **post_kwargs)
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
                    raise ValueError(f"{provider_name} analyzer returned empty content")
                draft = AnalysisDraft.model_validate_json(_extract_json_content(content))
                combined = draft.root_cause_notes.strip()
                if draft.dry_run_trace.strip():
                    combined = f"{combined}\nDry-run: {draft.dry_run_trace.strip()}"
                return combined, draft.error_category
    except (TimeoutError, httpx.TimeoutException):
        raise AIRequestTimeout(f"{provider_name} vượt quá ngân sách Analyzer Node.") from None
    except AIServiceError:
        raise
    except (ValueError, ValidationError, httpx.HTTPError) as error:
        raise AIServiceError(f"Analyzer Node tạm bỏ qua ({type(error).__name__}).") from None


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
    require_hypothesis_feedback: bool = False,
    max_attempts: int = MAX_ATTEMPTS,
    defer_validation_retry: bool = False,
    retry_attempt: int = 0,
    correction_message: str | None = None,
) -> HintDraft:
    cfg = _read_config()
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
    if require_hypothesis_feedback:
        response_schema["properties"]["hypothesis_feedback"] = {
            "type": "string",
            "minLength": 5,
            "description": "Concise constructive feedback comparing user_hypothesis against actual root cause.",
        }
        if "hypothesis_feedback" not in required_fields:
            required_fields.append("hypothesis_feedback")
    else:
        response_schema.get("properties", {}).pop("hypothesis_feedback", None)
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
        schema_keys = '"steps", "reference_ids"' + (', "suggested_code"' if allow_code else "") + (
            ', "hypothesis_feedback"' if require_hypothesis_feedback else ""
        )
        base_instructions = (
            f"{instructions}\n"
            f"BẮT BUỘC trả về JSON hợp lệ duy nhất khớp chính xác các khóa ({schema_keys}); "
            f"mảng steps có đúng {step_count} phần tử chuỗi không rỗng."
        )

    base_messages = [
        {"role": "system", "content": base_instructions},
        {"role": "user", "content": input_data},
    ]
    if correction_message and correction_message.strip():
        base_messages.append({"role": "user", "content": correction_message.strip()})

    initial_temp = 0.1 if retry_attempt == 0 else min(0.65, 0.25 + 0.15 * retry_attempt)

    if cfg.provider == "ollama":
        endpoint = f"{cfg.base_url}/api/chat"
        payload: dict = {
            "model": cfg.model,
            "messages": list(base_messages),
            "format": response_schema,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": initial_temp, "num_predict": num_predict, "num_ctx": cfg.num_ctx},
        }
    else:
        endpoint = _openai_chat_url(cfg.base_url)
        payload = {
            "model": cfg.model,
            "messages": list(base_messages),
            "temperature": initial_temp,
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
    effective_max_attempts = max(1, max_attempts)
    # max_attempts=1 only means guardrail retries are deferred to the graph validator;
    # malformed/truncated JSON still needs internal retries because there is no draft to validate.
    max_loop_attempts = (
        max(effective_max_attempts, MAX_ATTEMPTS) if defer_validation_retry else effective_max_attempts
    )

    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout) as client:
                for attempt in range(max_loop_attempts):
                    effective_attempt = max(attempt, retry_attempt)
                    temp = 0.1 if effective_attempt == 0 else min(0.65, 0.25 + 0.15 * effective_attempt)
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
                            if isinstance(data, dict) and data.get("done_reason") == "length":
                                raise ValueError(f"{provider_name} output hit num_predict limit")
                            content = data.get("message", {}).get("content")
                        else:
                            choices = data.get("choices") or []
                            if (
                                choices
                                and isinstance(choices[0], dict)
                                and choices[0].get("finish_reason") == "length"
                            ):
                                raise ValueError(f"{provider_name} output hit max_tokens limit")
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
                            if defer_validation_retry and effective_max_attempts == 1:
                                bad_indices = _step_text_violation_indices(
                                    violations,
                                    step_count=len(draft.steps),
                                )
                                if draft.steps and bad_indices:
                                    titles = _STEP_TITLES_BY_COUNT.get(
                                        len(draft.steps),
                                        tuple(f"Bước {number}" for number in range(1, len(draft.steps) + 1)),
                                    )
                                    source_code, line_offset = _extract_repair_source(input_data)
                                    raw_fixed_code = getattr(draft, "suggested_code", None) if allow_code else None
                                    fixed_code = (
                                        raw_fixed_code.strip()[:1800]
                                        if isinstance(raw_fixed_code, str) and raw_fixed_code.strip()
                                        else None
                                    )
                                    other_steps = [
                                        f"- {titles[position] if position < len(titles) else f'Bước {position + 1}'}: "
                                        f"{content.strip()[:400]}"
                                        for position, content in enumerate(draft.steps)
                                        if position not in bad_indices
                                    ]
                                    repaired_subset: list[str] | None = []
                                    try:
                                        for index in bad_indices:
                                            step_violations = [
                                                violation
                                                for violation in violations
                                                if re.match(rf"^\s*Bước\s+{index + 1}\b", violation)
                                            ]
                                            title = titles[index] if index < len(titles) else f"Bước {index + 1}"
                                            current = draft.steps[index]
                                            _, needs_expand, _ = _repair_step_violation_flags(
                                                step_violations or violations
                                            )
                                            repaired: str | None = None
                                            if title == "Hướng sửa" and (
                                                needs_expand or _CODE_LIKE_STEP_RE.search(current)
                                            ):
                                                repaired = _deterministic_fix_step(source_code, fixed_code, line_offset)
                                            if not repaired:
                                                repaired = await _rewrite_step_in_vietnamese(
                                                    client,
                                                    endpoint=endpoint,
                                                    headers=headers,
                                                    cfg=cfg,
                                                    title=title,
                                                    current=current,
                                                    violations=step_violations or violations,
                                                    other_steps=other_steps,
                                                    source_code=source_code,
                                                    fixed_code=fixed_code,
                                                )
                                            if not repaired:
                                                repaired_subset = None
                                                break
                                            repaired_subset.append(repaired)
                                    except (TimeoutError, httpx.TimeoutException):
                                        raise
                                    except Exception as error:
                                        logger.warning(
                                            "llm_step_repair_failed provider=%s error_type=%s",
                                            cfg.provider,
                                            type(error).__name__,
                                        )
                                        repaired_subset = None
                                    if repaired_subset:
                                        merged_steps = list(draft.steps)
                                        for index, repaired in zip(bad_indices, repaired_subset, strict=True):
                                            merged_steps[index] = repaired
                                        candidate = draft.model_copy(update={"steps": merged_steps})
                                        remaining_violations = output_validator(candidate)
                                        if not remaining_violations:
                                            return candidate
                                        logger.warning(
                                            "llm_step_repair_rejected provider=%s violations=%s",
                                            cfg.provider,
                                            "|".join(remaining_violations),
                                        )
                                        draft = candidate
                                    else:
                                        logger.warning("llm_step_repair_unavailable provider=%s", cfg.provider)
                                return draft
                            if attempt == effective_max_attempts - 1:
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
                                    + ". Hãy sửa lại JSON từ đầu: mỗi phần tử trong steps chỉ viết 1-2 câu văn xuôi mô tả đúng bước đó (không chèn tiêu đề hay đánh số 1./2./3./4. bên trong), và suggested_code phải là code thuần túy hợp lệ cú pháp không có ``` hay số dòng."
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
                                joined_violations = "; ".join(violations)
                                needs_code_strip = bool(bad_ticks) or any(
                                    tok in joined_violations.lower()
                                    for tok in ("backtick", "code", "biểu thức", "trích")
                                )
                                user_correction = (
                                    "Phản hồi JSON vừa rồi vi phạm: "
                                    + joined_violations
                                    + "."
                                    + bad_hint
                                    + (
                                        " Hãy viết lại toàn bộ JSON CHỈ BẰNG VĂN XUÔI TIẾNG VIỆT, tuyệt đối không dùng bất kỳ dấu backtick (`), cặp ngoặc hàm hay biểu thức code nào."
                                        if needs_code_strip
                                        else " Hãy viết lại toàn bộ JSON mới từ đầu bằng văn xuôi tiếng Việt rõ ràng (nhắc đủ tên hàm và tên tham số bằng chữ thường, không chèn dấu backtick hay khối code)."
                                    )
                                )
                            retry_messages = [
                                {"role": "system", "content": base_instructions + retry_note + "\n- ".join(violations)},
                                {"role": "user", "content": input_data},
                                {"role": "user", "content": user_correction},
                            ]
                            payload["messages"] = retry_messages
                            continue
                        return draft
                    except httpx.HTTPStatusError as error:
                        status_code = error.response.status_code
                        logger.warning(
                            "llm_http_status_error provider=%s attempt=%s status_code=%s",
                            cfg.provider,
                            attempt + 1,
                            status_code,
                        )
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
                        if attempt == max_loop_attempts - 1:
                            raise AIServiceError(f"{provider_name} đang bận hoặc quá tải (HTTP {status_code}).") from None
                    except (ValueError, ValidationError) as error:
                        logger.warning(
                            "llm_malformed_output provider=%s attempt=%s error_type=%s detail=%s",
                            cfg.provider,
                            attempt + 1,
                            type(error).__name__,
                            str(error).splitlines()[0][:160],
                        )
                        if attempt == max_loop_attempts - 1:
                            raise AIServiceError(
                                f"{provider_name} trả về nội dung không đúng cấu trúc yêu cầu.",
                                status_code=502,
                                error_code="AI_INVALID_RESPONSE",
                            ) from None
                        schema_note = (
                            f"YÊU CẦU SỬA CẤU TRÚC JSON: Phản hồi trước bị cắt ngắn, thiếu khóa hoặc sai số phần tử trong steps "
                            f"(bắt buộc đúng {step_count} phần tử chuỗi ngắn gọn mỗi phần tử 1–2 câu, không bọc code block trong steps"
                            + (", và phải có suggested_code hợp lệ" if allow_code else "")
                            + f"). Hãy viết thật súc tích, đóng đủ JSON và xuất lại duy nhất JSON hợp lệ với đúng {step_count} phần tử chuỗi ngắn gọn trong steps"
                            + (', "suggested_code", và "reference_ids"' if allow_code else ' và "reference_ids"')
                            + ", không thêm bước thừa và không để JSON bị cắt ngang."
                        )
                        # Keep the system prompt stable and append the correction as a trailing user message
                        # so Ollama can reuse the cached prompt prefix on retries.
                        payload["messages"] = [*base_messages, {"role": "user", "content": schema_note}]
                        if "limit" in str(error).lower():
                            if cfg.provider == "ollama":
                                current_limit = int(payload.get("options", {}).get("num_predict", num_predict))
                                payload.setdefault("options", {})["num_predict"] = min(current_limit + 250, 1400)
                            else:
                                current_limit = int(payload.get("max_tokens", num_predict))
                                payload["max_tokens"] = min(current_limit + 250, 1400)

                    await asyncio.sleep(0.2 * (attempt + 1))
    except (TimeoutError, httpx.TimeoutException):
        raise AIRequestTimeout(f"{provider_name} vượt quá ngân sách thời gian xử lý.") from None
    except AIServiceError:
        raise
    except httpx.HTTPError as error:
        logger.warning(
            "llm_transport_error provider=%s error_type=%s",
            cfg.provider,
            type(error).__name__,
        )
        location = "Ollama cục bộ" if cfg.provider == "ollama" and not cfg.allow_remote else provider_name
        raise AIServiceError(f"Không thể kết nối tới {location}.") from None

    raise AIServiceError(f"{provider_name} không trả về hướng dẫn hợp lệ.")
