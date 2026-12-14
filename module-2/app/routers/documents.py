from uuid import UUID
from fastapi import APIRouter, Depends, File, Request, UploadFile
from app.database import db
from app.schemas import DocumentItemResponse
from app.security import require_user_id, verify_optional_access_token
from app.services.rag_gateway import ingest_document, remove_document

router = APIRouter(
    prefix="/api/v1/documents",
    tags=["User Documents (FR-04)"],
    dependencies=[Depends(verify_optional_access_token)],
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


@router.post("", response_model=DocumentItemResponse)
async def upload_user_document(
    request: Request,
    file: UploadFile = File(...),
    user_id: str = Depends(require_user_id),
) -> DocumentItemResponse:
    req_id = getattr(request.state, "request_id", "")
    doc = await ingest_document(scope="USER", user_id=user_id, file=file, request_id=req_id)
    return _to_response(doc)


@router.get("")
def list_user_documents(user_id: str = Depends(require_user_id)) -> dict:
    docs = db.list_rag_documents(scope="USER", user_id=user_id)
    return {
        "user_id": user_id,
        "documents": [_to_response(d).model_dump() for d in docs],
    }


@router.delete("/{document_id}")
async def delete_user_document(
    document_id: UUID,
    request: Request,
    user_id: str = Depends(require_user_id),
) -> dict:
    req_id = getattr(request.state, "request_id", "")
    await remove_document(
        document_id=str(document_id),
        expected_scope="USER",
        owner_user_id=user_id,
        request_id=req_id,
    )
    return {
        "document_id": str(document_id),
        "deleted": True,
    }
