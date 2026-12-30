import hashlib
import re
from typing import Any

_PROVIDER_KEY_RE = re.compile(
    r"\b(?:"
    r"sk-[A-Za-z0-9_-]{16,}"
    r"|AIza[0-9A-Za-z\-_]{20,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|glpat-[A-Za-z0-9\-_]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r")\b"
)
_BEARER_TOKEN_RE = re.compile(
    r"(?i)\b(Bearer\s+)[A-Za-z0-9\-._~+/]+=*"
)
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)
_DB_URI_RE = re.compile(
    r"(?i)\b((?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis)://)([^:@/\s]+):([^@/\s]+)@"
)
_ASSIGNMENT_SECRET_RE = re.compile(
    r'(?i)\b((?:password|passwd|pwd|secret|api_?key|access_?token|auth_?token|private_?key)\s*[:=]\s*)(["\']?)([^"\'\s,;]{4,})\2'
)


def summarize_code_for_log(code: str | None) -> dict[str, Any]:
    """Return safe, non-reversible metadata about a code snippet for logging (never raw code)."""
    text = code or ""
    digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]
    line_count = len(text.splitlines()) if text else 0
    return {
        "code_lines": line_count,
        "code_chars": len(text),
        "code_sha256": digest,
    }


def redact_secrets(text: str | None) -> str:
    """Replace API keys, JWT/Bearer tokens, DB credentials, and inline secret assignments with [REDACTED]."""
    if not text:
        return ""
    redacted = _PROVIDER_KEY_RE.sub("[REDACTED]", text)
    redacted = _BEARER_TOKEN_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _JWT_RE.sub("[REDACTED]", redacted)
    redacted = _DB_URI_RE.sub(r"\1[REDACTED]:[REDACTED]@", redacted)
    redacted = _ASSIGNMENT_SECRET_RE.sub(r"\1\2[REDACTED]\2", redacted)
    return redacted


def make_redacted_code_placeholder(code: str | None) -> str:
    """Build a DB placeholder string when STORE_RAW_CODE=false."""
    meta = summarize_code_for_log(code)
    return (
        f"[RAW_CODE_NOT_STORED sha256={meta['code_sha256']} "
        f"lines={meta['code_lines']} chars={meta['code_chars']}]"
    )
