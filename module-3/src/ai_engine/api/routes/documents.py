import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile

from ai_engine.api.dependencies import get_pipeline
from ai_engine.services.rag.document_loader import DocumentLoaderError
from ai_engine.services.rag.pipeline import RAGPipeline, RAGPipelineError

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024

router = APIRouter()


def _failed(document_id: UUID, message: str) -> dict:
    return {
        "document_id": str(document_id),
        "status": "failed",
        "chunk_count": 0,
        "error": message,
    }


@router.post("/documents/ingest")
async def ingest_document(
    session_id: UUID = Form(...),
    document_id: UUID = Form(...),
    file: UploadFile = File(...),
    pipeline: RAGPipeline = Depends(get_pipeline),
):
    source_name = Path(file.filename or "document").name
    content = await file.read(MAX_DOCUMENT_BYTES + 1)

    if len(content) > MAX_DOCUMENT_BYTES:
        return _failed(document_id, "Document is larger than 10 MB.")

    with tempfile.TemporaryDirectory() as folder:
        # Không dùng tên người dùng gửi lên làm đường dẫn
        path = Path(folder) / f"upload{Path(source_name).suffix.lower()}"
        path.write_bytes(content)

        try:
            result = await pipeline.ingest_document(
                session_id=str(session_id),
                file_path=path,
                document_id=str(document_id),
                source_name=source_name,
            )
        except DocumentLoaderError as exc:
            return _failed(document_id, str(exc).replace(path.name, source_name))
        except RAGPipelineError as exc:
            return _failed(document_id, str(exc.__cause__ or exc))

    return {**result, "error": None}


@router.delete("/documents/{document_id}")
async def delete_document(
    document_id: UUID,
    pipeline: RAGPipeline = Depends(get_pipeline),
):
    deleted = pipeline.retriever.delete_document_by_id(str(document_id))
    return {
        "document_id": str(document_id),
        "deleted": deleted > 0,
        "deleted_chunks": deleted,
    }


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: UUID,
    pipeline: RAGPipeline = Depends(get_pipeline),
):
    deleted = await pipeline.delete_session(str(session_id))
    return {"session_id": str(session_id), "deleted_chunks": deleted}