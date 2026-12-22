import asyncio
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from ai_engine.api.dependencies import get_generator, get_pipeline
from ai_engine.schemas.analysis_request import AnalysisRequest
from ai_engine.schemas.analysis_response import (
    AnalysisResponse,
    Validation,
)
from ai_engine.services.analysis.pipeline import (
    AnalysisPipeline,
    build_references,
    run_static_analysis as analyze_code,
)
from ai_engine.services.input_processor import InputProcessor
from ai_engine.services.llm.client import (
    OllamaClientError,
    OllamaConnectionError,
    OllamaTimeoutError,
)
from ai_engine.services.llm.generator import (
    LLMGenerator,
    LLMOutputValidationError,
)
from ai_engine.services.rag.pipeline import RAGPipeline

router = APIRouter()
_active_analysis_tasks: dict[str, asyncio.Task] = {}
_cancelled_analysis_requests: dict[str, float] = {}
_CANCELLED_REQUEST_TTL_SECONDS = 60
_MAX_CANCELLED_REQUESTS = 256


def _prune_cancelled_requests() -> None:
    now = time.monotonic()
    expired = [
        request_id
        for request_id, expires_at in _cancelled_analysis_requests.items()
        if expires_at <= now
    ]
    for request_id in expired:
        _cancelled_analysis_requests.pop(request_id, None)


def _consume_cancelled_request(request_id: str) -> bool:
    _prune_cancelled_requests()
    return _cancelled_analysis_requests.pop(request_id, None) is not None


@router.post("/cancel/{request_id}")
async def cancel_analysis(request_id: UUID) -> dict[str, object]:
    request_key = str(request_id)
    _prune_cancelled_requests()
    task = _active_analysis_tasks.get(request_key)
    if task is not None and not task.done():
        task.cancel()
        cancelled = True
    else:
        if len(_cancelled_analysis_requests) >= _MAX_CANCELLED_REQUESTS:
            oldest_request_id = next(iter(_cancelled_analysis_requests))
            _cancelled_analysis_requests.pop(oldest_request_id, None)
        _cancelled_analysis_requests[request_key] = (
            time.monotonic() + _CANCELLED_REQUEST_TTL_SECONDS
        )
        cancelled = True
    return {"request_id": request_key, "cancelled": cancelled}


@router.post("/diagnose", response_model=AnalysisResponse)
async def diagnose(
    request: AnalysisRequest,
    pipeline: RAGPipeline = Depends(get_pipeline),
    generator: LLMGenerator = Depends(get_generator),
):
    debug_case = InputProcessor.process(request)
    request_id = str(debug_case.request_id)
    if _consume_cancelled_request(request_id):
        return JSONResponse(
            status_code=499,
            content={
                "detail": {
                    "code": "ANALYSIS_CANCELLED",
                    "message": "Analysis was cancelled before it started.",
                }
            },
        )
    analysis_pipeline = AnalysisPipeline(
        pipeline,
        generator,
        static_analysis_runner=analyze_code,
    )

    current_task = asyncio.current_task()
    if current_task is None:
        raise HTTPException(
            status_code=500,
            detail="Analysis task could not be registered.",
        )
    existing_task = _active_analysis_tasks.get(request_id)
    if existing_task is not None and not existing_task.done():
        raise HTTPException(
            status_code=409,
            detail="An analysis with this request_id is already running.",
        )
    _active_analysis_tasks[request_id] = current_task

    try:
        result = await analysis_pipeline.analyze(debug_case)
    except asyncio.CancelledError:
        return JSONResponse(
            status_code=499,
            content={
                "detail": {
                    "code": "ANALYSIS_CANCELLED",
                    "message": "Analysis was cancelled by the user.",
                }
            },
        )
    except OllamaTimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail={
                "code": "LLM_TIMEOUT",
                "message": str(exc),
            },
        ) from exc
    except OllamaConnectionError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "LLM_UNAVAILABLE",
                "message": "AI model is currently unavailable.",
            },
        ) from exc
    except OllamaClientError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "LLM_INVALID_RESPONSE",
                "message": str(exc),
            },
        ) from exc
    except LLMOutputValidationError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "LLM_OUTPUT_REJECTED",
                "message": str(exc),
            },
        ) from exc
    finally:
        if _active_analysis_tasks.get(request_id) is current_task:
            _active_analysis_tasks.pop(request_id, None)

    generated = result.generated
    return AnalysisResponse(
        request_id=result.debug_case.request_id,
        hint_level=result.debug_case.hint_level,
        status=generated.status,
        answer=generated.answer,
        confidence=generated.confidence,
        suggested_code=(
            generated.suggested_code
            if result.debug_case.hint_level == "Level 3"
            else None
        ),
        findings=result.findings,
        target_range=generated.target_range,
        required_context=generated.required_context,
        terminal_command=generated.terminal_command,
        analysis_limitations=result.limitations,
        references=build_references(result.retrieved_chunks),
        validation=Validation(
            status="passed",
            retries=generated.retries,
        ),
    )
