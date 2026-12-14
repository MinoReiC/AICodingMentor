from uuid import UUID
from fastapi import APIRouter, Depends, File, Request, UploadFile
from app.database import db
from app.schemas import DocumentItemResponse
from app.security import require_admin_key
from app.services.rag_gateway import (
    ingest_document,
    remove_document,
    sync_global_documents,
    update_global_document,
)

router = APIRouter(
    prefix="/api/v1/admin/knowledge",
    tags=["Admin Knowledge Base (FR-11)"],
    dependencies=[Depends(require_admin_key)],
)


def _to_response(doc: dict) -> DocumentItemResponse:
    return DocumentItemResponse(
        document_id=doc["document_id"],
        scope=doc["scope"],
        user_id=doc["user_id"],
        file_name=doc["file_name"],
        file_type=doc["file_type"],
        file_size_bytes=doc["file_size_bytes"],
        status=doc["status"],
        chunk_count=doc["chunk_count"],
        error_message=doc["error_message"],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


@router.get("")
def list_global_knowledge() -> dict:
    docs = db.list_rag_documents(scope="GLOBAL")
    return {
        "scope": "GLOBAL",
        "documents": [_to_response(d).model_dump() for d in docs],
    }


@router.post("", response_model=DocumentItemResponse)
async def create_global_knowledge(
    request: Request,
    file: UploadFile = File(...),
) -> DocumentItemResponse:
    req_id = getattr(request.state, "request_id", "")
    doc = await ingest_document(scope="GLOBAL", user_id=None, file=file, request_id=req_id)
    return _to_response(doc)


@router.put("/{document_id}", response_model=DocumentItemResponse)
async def replace_global_knowledge(
    document_id: UUID,
    request: Request,
    file: UploadFile = File(...),
) -> DocumentItemResponse:
    req_id = getattr(request.state, "request_id", "")
    doc = await update_global_document(document_id=str(document_id), file=file, request_id=req_id)
    return _to_response(doc)


@router.delete("/{document_id}")
async def delete_global_knowledge(
    document_id: UUID,
    request: Request,
) -> dict:
    req_id = getattr(request.state, "request_id", "")
    await remove_document(
        document_id=str(document_id),
        expected_scope="GLOBAL",
        owner_user_id=None,
        request_id=req_id,
    )
    return {
        "document_id": str(document_id),
        "deleted": True,
    }


@router.post("/sync")
async def sync_knowledge_base(request: Request) -> dict:
    req_id = getattr(request.state, "request_id", "")
    return await sync_global_documents(request_id=req_id)
