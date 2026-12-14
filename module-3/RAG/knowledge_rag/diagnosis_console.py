import json
import logging
from functools import cache
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from code_analysis.ai_diagnosis import DiagnosisTrace
from code_analysis.ai_response import AiResponse

UI = Path(__file__).resolve().parent / "test_ui"
CONTRACT = UI.parents[2] / "specs/001-ai-output-guardrails/contracts/ai-success-response.schema.json"
LOG = logging.getLogger(__name__)


def mount_console(app: FastAPI) -> None:
    @app.get("/test-ui/", include_in_schema=False)
    def show_console() -> FileResponse:
        return FileResponse(UI / "index.html", headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
        })

    app.mount("/test-ui/assets", StaticFiles(directory=UI / "assets"), name="test-ui-assets")


@cache
def _load_validator() -> Draft202012Validator:
    schema = json.loads(CONTRACT.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def add_console_headers(response: Response, result: AiResponse, trace: DiagnosisTrace) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Test-Rag-Status"] = trace.rag_status
    response.headers["X-Test-Rag-Chunks"] = str(trace.rag_chunks)
    contract = "not_run"
    if result.status == "success":
        try:
            valid = _load_validator().is_valid(result.model_dump(mode="json"))
            contract = "passed" if valid else "failed"
        except (OSError, ValueError, SchemaError):
            LOG.warning("Test UI could not load the Contract 2 success schema.")
            contract = "unavailable"
    response.headers["X-Test-Contract"] = contract
