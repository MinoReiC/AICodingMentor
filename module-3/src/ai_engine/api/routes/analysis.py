from fastapi import APIRouter, Depends, HTTPException

from ai_engine.api.dependencies import get_generator, get_pipeline
from ai_engine.schemas.analysis_request import AnalysisRequest
from ai_engine.schemas.analysis_response import (
    AnalysisResponse,
    Validation,
)
from ai_engine.services.analysis.pipeline import (
    AnalysisDeadlineExceeded,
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


@router.post("/diagnose", response_model=AnalysisResponse)
async def diagnose(
    request: AnalysisRequest,
    pipeline: RAGPipeline = Depends(get_pipeline),
    generator: LLMGenerator = Depends(get_generator),
):
    debug_case = InputProcessor.process(request)
    analysis_pipeline = AnalysisPipeline(
        pipeline,
        generator,
        static_analysis_runner=analyze_code,
    )

    try:
        result = await analysis_pipeline.analyze(debug_case)
    except AnalysisDeadlineExceeded as exc:
        raise HTTPException(
            status_code=504,
            detail={
                "code": "LLM_TIMEOUT",
                "message": str(exc),
            },
        ) from exc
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

    generated = result.generated
    return AnalysisResponse(
        request_id=result.debug_case.request_id,
        hint_level=result.debug_case.hint_level,
        status="success",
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
        analysis_limitations=result.limitations,
        references=build_references(result.retrieved_chunks),
        validation=Validation(
            status="passed",
            retries=generated.retries,
        ),
    )
