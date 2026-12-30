"""Run local Module 2 integration cases and save JSON responses."""

import json
from pathlib import Path
import sys
from uuid import uuid4
MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE_ROOT))

from fastapi.testclient import TestClient

from app.main import app


OUTPUT_FILE = MODULE_ROOT / "output" / "module-2-responses.json"


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


client = TestClient(app)
client_id = str(uuid4())

health = client.get("/api/v1/health")
base_payload = {
    "message": "Vòng lặp truy cập sai phần tử cuối của danh sách.",
    "code": (
        "def sum_elements(arr):\n"
        "    total = 0\n"
        "    for i in range(len(arr) + 1):\n"
        "        total += arr[i]\n"
        "    return total"
    ),
    "language": "python",
    "diagnostics": [
        {
            "message": "Variable index out of range",
            "severity": "Error",
            "file": "src/main.py",
            "start_line": 3,
            "start_column": 18,
            "end_line": 3,
            "end_column": 24,
            "source": "pylance",
        }
    ],
    "terminal_log": (
        'Traceback (most recent call last):\n'
        '  File "src/main.py", line 23, in sum_elements\n'
        "IndexError: list index out of range"
    ),
    "file_context": {
        "relative_path": "src/main.py",
        "scope_mode": "SELECTION",
        "start_line": 1,
        "end_line": 5,
    },
    "use_user_docs": False,
}

cases = []
session_id = None
for selected_level in (
    "BASIC_HINT",
    "DETAILED_EXPLANATION",
    "SOLUTION",
):
    payload = {
        **base_payload,
        "request_id": str(uuid4()),
        "session_id": session_id,
        "selected_level": selected_level,
    }
    response = client.post(
        "/api/v1/debug/analyze",
        json=payload,
        headers={"X-Client-Id": client_id},
    )
    body = response.json()
    session_id = body.get("session_id")
    cases.append(
        {
            "selected_level": selected_level,
            "http_status": response.status_code,
            "response": body,
        }
    )

session_detail = (
    client.get(f"/api/v1/sessions/{session_id}", headers={"X-Client-Id": client_id}).json()
    if session_id
    else None
)

result = {
    "health": {
        "http_status": health.status_code,
        "response": health.json(),
    },
    "analysis_cases": cases,
    "session_detail": session_detail,
}
write_json(OUTPUT_FILE, result)
print(OUTPUT_FILE)
