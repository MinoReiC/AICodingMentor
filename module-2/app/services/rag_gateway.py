import hashlib
from pathlib import Path
import uuid
import httpx
from fastapi import UploadFile

from app.config import settings
from app.database import db
from app.exceptions import AppException

ALLOWED_EXTENSIONS = {
    ".pdf": ("pdf", "application/pdf"),
    ".docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".txt": ("txt", "text/plain"),
    ".md": ("md", "text/markdown"),
}


def _module3_internal_headers() -> dict[str, str] | None:
    token = settings.module3_internal_token.strip()
    if not token:
        return None
    return {"Authorization": f"Bearer {token}"}


async def _validate_and_save_file(
    file: UploadFile,
    document_id: str,
    *,
    preserve_existing: bool = False,
) -> tuple[str, str, int, Path]:
    filename = Path(file.filename or "document.pdf").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise AppException(400, "INVALID_FILE_TYPE", "Chỉ chấp nhận tệp định dạng .pdf, .docx, .md hoặc .txt.")

    file_type, _ = ALLOWED_EXTENSIONS[ext]
    content = await file.read()
    size_bytes = len(content)
    if size_bytes == 0:
        raise AppException(400, "INVALID_PAYLOAD", "Tệp tải lên bị rỗng.")
    if size_bytes > settings.max_document_bytes:
        raise AppException(413, "FILE_TOO_LARGE", "Dung lượng tệp vượt quá giới hạn 10 MB.")

    suffix = f"-{uuid.uuid4()}" if preserve_existing else ""
    target_path = Path(settings.upload_dir) / f"{document_id}{suffix}{ext}"
    target_path.write_bytes(content)
    return filename, file_type, size_bytes, target_path


async def _dispatch_ingest_to_module3(
    *,
    document_id: str,
    scope: str,
    user_id: str | None,
    file_name: str,
    file_type: str,
    file_path: Path,
) -> tuple[str, int, str | None]:
    if settings.mock_ai_mode:
        estimated_chunks = max(3, min(50, file_path.stat().st_size // 4096 + 4))
        return "SUCCESS", estimated_chunks, None
    headers = _module3_internal_headers()
    if headers is None:
        return "FAILED", 0, "Module 2 chưa cấu hình token nội bộ cho Module 3."

    url = f"{settings.ai_engine_url.rstrip('/')}/internal/v1/rag/documents/ingest"
    _, mime_type = ALLOWED_EXTENSIONS[f".{file_type}"]
    data = {
        "document_id": document_id,
        "scope": scope,
    }
    if user_id:
        data["user_id"] = user_id

    try:
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
            with file_path.open("rb") as f:
                files = {"file": (file_name, f, mime_type)}
                resp = await client.post(url, data=data, files=files, headers=headers)
    except httpx.TimeoutException:
        return "FAILED", 0, "Module 3 xử lý ingest tài liệu quá thời gian quy định."
    except httpx.HTTPError:
        return "FAILED", 0, "Không thể kết nối tới Internal RAG API của Module 3."

    if resp.status_code >= 400:
        return "FAILED", 0, f"Module 3 từ chối ingest tài liệu (HTTP {resp.status_code})."

    try:
        body = resp.json()
    except ValueError:
        return "FAILED", 0, "Module 3 trả phản hồi ingest không phải JSON hợp lệ."
    if not isinstance(body, dict):
        return "FAILED", 0, "Module 3 trả phản hồi ingest sai cấu trúc."
    status = str(body.get("status", "FAILED")).upper()
    try:
        chunk_count = int(body.get("chunk_count") or 0)
    except (TypeError, ValueError):
        return "FAILED", 0, "Module 3 trả số chunk không hợp lệ."
    if chunk_count < 0:
        return "FAILED", 0, "Module 3 trả số chunk không hợp lệ."
    err = body.get("error")
    if err is not None and not isinstance(err, str):
        err = "Module 3 báo ingest tài liệu thất bại."
    return ("SUCCESS" if status == "SUCCESS" else "FAILED"), chunk_count, err


async def _dispatch_delete_to_module3(document_id: str) -> None:
    if settings.mock_ai_mode:
        return
    headers = _module3_internal_headers()
    if headers is None:
        raise AppException(503, "INTERNAL_AUTH_NOT_CONFIGURED", "Module 2 chưa cấu hình token nội bộ cho Module 3.")
    url = f"{settings.ai_engine_url.rstrip('/')}/internal/v1/rag/documents/{document_id}"
    try:
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
            resp = await client.delete(url, headers=headers)
        if resp.status_code >= 400 and resp.status_code != 404:
            raise AppException(502, "AI_ENGINE_UNAVAILABLE", "Module 3 không thể xóa vector của tài liệu.")
    except AppException:
        raise
    except httpx.HTTPError:
        raise AppException(502, "AI_ENGINE_UNAVAILABLE", "Không kết nối được Module 3 để xóa vector tài liệu.")


async def ingest_document(
    *,
    scope: str,
    user_id: str | None,
    file: UploadFile,
    request_id: str,
) -> dict:
    existing_doc: dict | None = None
    candidate_name = Path(file.filename or "document.pdf").name
    if scope == "USER" and user_id:
        user_docs = db.list_rag_documents(scope="USER", user_id=user_id)
        existing_doc = next(
            (doc for doc in user_docs if str(doc.get("file_name") or "").strip().lower() == candidate_name.lower()),
            None,
        )

    if existing_doc is not None:
        document_id = existing_doc["document_id"]
        old_path = Path(existing_doc["storage_path"])
        file_name, file_type, size_bytes, new_path = await _validate_and_save_file(
            file,
            document_id,
            preserve_existing=True,
        )
        new_hash = hashlib.sha256(new_path.read_bytes()).hexdigest()
        old_hash = (
            hashlib.sha256(old_path.read_bytes()).hexdigest()
            if old_path.exists()
            else None
        )
        if old_hash == new_hash and existing_doc.get("status") == "SUCCESS":
            new_path.unlink(missing_ok=True)
            db.log_audit(request_id, "rag_ingest_user_unchanged", 200, None)
            return existing_doc

        status, chunk_count, error_msg = await _dispatch_ingest_to_module3(
            document_id=document_id,
            scope=scope,
            user_id=user_id,
            file_name=file_name,
            file_type=file_type,
            file_path=new_path,
        )
        if status == "SUCCESS":
            updated = db.update_rag_document(
                document_id,
                status=status,
                chunk_count=chunk_count,
                error_message=None,
                file_name=file_name,
                file_type=file_type,
                file_size_bytes=size_bytes,
                storage_path=str(new_path),
            )
            if old_path.exists() and old_path != new_path:
                old_path.unlink(missing_ok=True)
        else:
            if new_path.exists():
                new_path.unlink(missing_ok=True)
            updated = db.update_rag_document(
                document_id,
                status="FAILED",
                error_message=error_msg,
            )
        db.log_audit(request_id, "rag_update_user", 200 if status == "SUCCESS" else 502, None if status == "SUCCESS" else "INGEST_FAILED")
        return updated

    document_id = str(uuid.uuid4())
    file_name, file_type, size_bytes, file_path = await _validate_and_save_file(file, document_id)

    db.insert_rag_document(
        {
            "document_id": document_id,
            "scope": scope,
            "user_id": user_id if scope == "USER" else None,
            "file_name": file_name,
            "file_type": file_type,
            "file_size_bytes": size_bytes,
            "storage_path": str(file_path),
            "status": "PROCESSING",
            "chunk_count": 0,
            "error_message": None,
        }
    )

    status, chunk_count, error_msg = await _dispatch_ingest_to_module3(
        document_id=document_id,
        scope=scope,
        user_id=user_id,
        file_name=file_name,
        file_type=file_type,
        file_path=file_path,
    )
    if status == "SUCCESS":
        updated = db.update_rag_document(
            document_id,
            status=status,
            chunk_count=chunk_count,
            error_message=None,
        )
    else:
        updated = db.update_rag_document(
            document_id,
            status="FAILED",
            error_message=error_msg,
        )
    db.log_audit(request_id, f"rag_ingest_{scope.lower()}", 200 if status == "SUCCESS" else 502, None if status == "SUCCESS" else "INGEST_FAILED")
    return updated


async def update_global_document(
    *,
    document_id: str,
    file: UploadFile,
    request_id: str,
) -> dict:
    existing = db.get_rag_document(document_id)
    if not existing or existing["scope"] != "GLOBAL":
        raise AppException(404, "DOCUMENT_NOT_FOUND", "Không tìm thấy tài liệu tri thức chung (GLOBAL) cần cập nhật.")

    old_path = Path(existing["storage_path"])
    file_name, file_type, size_bytes, new_path = await _validate_and_save_file(
        file,
        document_id,
        preserve_existing=True,
    )

    status, chunk_count, error_msg = await _dispatch_ingest_to_module3(
        document_id=document_id,
        scope="GLOBAL",
        user_id=None,
        file_name=file_name,
        file_type=file_type,
        file_path=new_path,
    )
    if status == "SUCCESS":
        updated = db.update_rag_document(
            document_id,
            status=status,
            chunk_count=chunk_count,
            error_message=None,
            file_name=file_name,
            file_type=file_type,
            file_size_bytes=size_bytes,
            storage_path=str(new_path),
        )
        if old_path.exists():
            old_path.unlink(missing_ok=True)
    else:
        if new_path.exists():
            new_path.unlink(missing_ok=True)
        updated = db.update_rag_document(
            document_id,
            status="FAILED",
            error_message=error_msg,
        )
    db.log_audit(request_id, "rag_update_global", 200 if status == "SUCCESS" else 502, None if status == "SUCCESS" else "INGEST_FAILED")
    return updated


async def remove_document(
    *,
    document_id: str,
    expected_scope: str,
    owner_user_id: str | None,
    request_id: str,
) -> None:
    existing = db.get_rag_document(document_id)
    if not existing:
        raise AppException(404, "DOCUMENT_NOT_FOUND", "Không tìm thấy tài liệu được yêu cầu.")

    if existing["scope"] != expected_scope:
        raise AppException(403, "FORBIDDEN", "Không có quyền thao tác trên phạm vi tài liệu này.")

    if expected_scope == "USER" and existing["user_id"] != owner_user_id:
        raise AppException(403, "FORBIDDEN", "Bạn không có quyền truy cập hoặc xóa tài liệu của người dùng khác.")

    await _dispatch_delete_to_module3(document_id)
    file_path = Path(existing["storage_path"])
    if file_path.exists():
        file_path.unlink(missing_ok=True)
    db.delete_rag_document(document_id)
    db.log_audit(request_id, f"rag_delete_{expected_scope.lower()}", 200, None)


async def sync_global_documents(request_id: str) -> dict:
    docs = db.list_rag_documents(scope="GLOBAL")
    synced = 0
    failed = 0
    details = []

    for doc in docs:
        file_path = Path(doc["storage_path"])
        if not file_path.exists():
            db.update_rag_document(doc["document_id"], status="FAILED", chunk_count=0, error_message="Không tìm thấy tệp gốc trên ổ đĩa.")
            failed += 1
            details.append({"document_id": doc["document_id"], "status": "FAILED"})
            continue

        status, chunk_count, error_msg = await _dispatch_ingest_to_module3(
            document_id=doc["document_id"],
            scope="GLOBAL",
            user_id=None,
            file_name=doc["file_name"],
            file_type=doc["file_type"],
            file_path=file_path,
        )
        db.update_rag_document(doc["document_id"], status=status, chunk_count=chunk_count, error_message=error_msg)
        if status == "SUCCESS":
            synced += 1
        else:
            failed += 1
        details.append({"document_id": doc["document_id"], "status": status, "chunk_count": chunk_count})

    db.log_audit(request_id, "rag_sync_global", 200, None)
    return {
        "total": len(docs),
        "synced": synced,
        "failed": failed,
        "details": details,
    }
