import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.exceptions import AppException
from app.main import app
from app.security import create_jwt_token, decode_jwt_token, verify_optional_access_token
from app.services.privacy import (
    make_redacted_code_placeholder,
    redact_secrets,
    summarize_code_for_log,
)


def test_redact_secrets_masks_keys_jwt_db_uri_and_passwords():
    raw = (
        'api_key = "supersecretvalue123"\n'
        "token = sk-abcdefghijklmnop12345\n"
        "db = postgresql://admin:p4ssword@localhost:5432/mydb\n"
        "auth = Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk123456\n"
    )
    redacted = redact_secrets(raw)
    assert "supersecretvalue123" not in redacted
    assert "sk-abcdefghijklmnop12345" not in redacted
    assert "p4ssword" not in redacted
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "[REDACTED]" in redacted


def test_summarize_code_and_placeholder_never_contain_raw_code():
    raw = "def secret_algo(x):\n    return x * 42\n"
    meta = summarize_code_for_log(raw)
    placeholder = make_redacted_code_placeholder(raw)
    assert meta["code_lines"] == 2
    assert meta["code_chars"] == len(raw)
    assert len(meta["code_sha256"]) == 16
    assert "secret_algo" not in placeholder
    assert "RAW_CODE_NOT_STORED" in placeholder
    assert meta["code_sha256"] in placeholder


def test_jwt_issue_verify_and_auth_endpoints(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "unit-test-secret-key-123456")
    monkeypatch.setattr(settings, "server_auth_passcode", "")
    monkeypatch.setattr(settings, "require_jwt_auth", True)

    client_id = str(uuid.uuid4())
    client = TestClient(app)

    res = client.post("/api/v1/auth/token", json={"client_id": client_id})
    assert res.status_code == 200
    data = res.json()
    assert data["token_type"] == "Bearer"
    assert data["subject"] == client_id
    token = data["access_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["authenticated"] is True
    assert me.json()["subject"] == client_id

    # Missing header fails when require_jwt_auth=True
    with pytest.raises(AppException) as exc:
        verify_optional_access_token(authorization=None)
    assert exc.value.status_code == 401

    # Valid header passes
    verify_optional_access_token(authorization=f"Bearer {token}")

    # Expired token rejected
    expired_token, _ = create_jwt_token(subject=client_id, expires_minutes=1)
    future_ts = time.time() + 120
    monkeypatch.setattr(time, "time", lambda: future_ts)
    with pytest.raises(AppException) as exc2:
        decode_jwt_token(expired_token)
    assert exc2.value.status_code == 401
