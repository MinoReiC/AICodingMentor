"""Verify a running Module 2/Module 3 integration and save the response."""

import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import httpx


OUTPUT_FILE = Path(__file__).resolve().parents[1] / "output" / "real-integration-response.json"

base_payload = {
    "message": "Toi gap loi khi chay doan ma nay; hay phan tich theo cap huong dan da chon.",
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
        "Traceback (most recent call last):\n"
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

client_id = str(uuid4())
analysis_cases = []
session_id = None


def response_json(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError:
        return response.text


with httpx.Client(timeout=30.0) as client:
    module2_health = client.get("http://127.0.0.1:8000/api/v1/health")
    module3_health = client.get("http://127.0.0.1:8001/internal/v1/health")
    for selected_level in ("BASIC_HINT", "DETAILED_EXPLANATION", "SOLUTION"):
        request_id = str(uuid4())
        payload = {
            **base_payload,
            "request_id": request_id,
            "session_id": session_id,
            "selected_level": selected_level,
        }
        response = client.post(
            "http://127.0.0.1:8000/api/v1/debug/analyze",
            headers={
                "X-Client-Id": client_id,
                "X-Request-Id": request_id,
            },
            json=payload,
        )
        body = response_json(response)
        if isinstance(body, dict) and body.get("session_id"):
            session_id = body["session_id"]
        analysis_cases.append(
            {
                "selected_level": selected_level,
                "httpStatus": response.status_code,
                "response": body,
            }
        )

result = {
    "checkedAt": datetime.now().astimezone().isoformat(),
    "module2Health": {
        "httpStatus": module2_health.status_code,
        "response": response_json(module2_health),
    },
    "module3Health": {
        "httpStatus": module3_health.status_code,
        "response": response_json(module3_health),
    },
    "analysis": analysis_cases[1],
    "analysisCases": analysis_cases,
}

OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
OUTPUT_FILE.write_text(
    json.dumps(result, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print(OUTPUT_FILE)
