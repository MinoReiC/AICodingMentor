import asyncio
import logging
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.ai import AIServiceError
from app.rag import MAX_DOCUMENT_BYTES, RagUnavailableError, rag_service
from app.security import require_internal_token

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/internal/v1/rag/documents",
    tags=["Internal RAG Documents"],
    dependencies=[Depends(require_internal_token)],
)


@router.post("/ingest")
async def ingest_document(
    document_id: UUID = Form(...),
    scope: Literal["USER", "GLOBAL"] = Form(...),
    file: UploadFile = File(...),
    user_id: str | None = Form(default=None, max_length=100),
) -> dict:
    if scope == "USER" and not user_id:
        raise AIServiceError(
            "Tài liệu USER cần user_id đã được Backend xác thực.",
            status_code=400,
            error_code="INVALID_DOCUMENT",
        )
    if scope == "GLOBAL" and user_id:
        raise AIServiceError(
            "Tài liệu GLOBAL không được gắn user_id.",
            status_code=400,
            error_code="INVALID_DOCUMENT",
        )

    content = await file.read(MAX_DOCUMENT_BYTES + 1)
    if len(content) > MAX_DOCUMENT_BYTES:
        raise AIServiceError(
            "Dung lượng tệp vượt quá giới hạn 10 MB.",
            status_code=413,
            error_code="FILE_TOO_LARGE",
        )

    file_name = Path(file.filename or "document").name
    try:
        chunk_count = await asyncio.to_thread(
            rag_service.ingest_document,
            document_id=str(document_id),
            scope=scope,
            user_id=user_id,
            file_name=file_name,
            content=content,
        )
    except ValueError as error:
        raise AIServiceError(
            str(error),
            status_code=400,
            error_code="INVALID_DOCUMENT",
        ) from None
    except RagUnavailableError:
        raise AIServiceError(
            "Kho tri thức cục bộ hiện không khả dụng.",
            status_code=503,
            error_code="RAG_UNAVAILABLE",
        ) from None
    except Exception as error:
        logger.error(
            "rag_ingest_failed document_id=%s failure_type=%s",
            document_id,
            type(error).__name__,
        )
        raise AIServiceError(
            "Không thể lập chỉ mục tài liệu trong kho tri thức.",
            status_code=503,
            error_code="RAG_INGEST_FAILED",
        ) from error

    return {
        "document_id": str(document_id),
        "status": "SUCCESS",
        "chunk_count": chunk_count,
        "error": None,
    }


@router.delete("/{document_id}")
async def delete_document(document_id: UUID) -> dict:
    try:
        deleted = await asyncio.to_thread(rag_service.delete_document, str(document_id))
    except RagUnavailableError:
        raise AIServiceError(
            "Kho tri thức cục bộ hiện không khả dụng.",
            status_code=503,
            error_code="RAG_UNAVAILABLE",
        ) from None
    return {"document_id": str(document_id), "deleted": deleted}
