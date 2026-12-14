import hashlib
import json
import logging
import os
from collections.abc import Callable
from functools import cache, partial
from io import BytesIO
from pathlib import Path, PurePosixPath
from secrets import compare_digest
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from docx.opc.exceptions import OpcError
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from filelock import FileLock, Timeout
from lxml.etree import XMLSyntaxError
from pydantic import BaseModel
from pymupdf import FileDataError

from code_analysis.ai_diagnosis import DiagnosisTrace, failure, guarded_diagnose
from code_analysis.ai_response import AiResponse
from code_analysis.analyzer import analyze
from code_analysis.diagnosis import diagnose
from code_analysis.diagnosis_models import DiagnosisResult
from code_analysis.models import MAX_ANALYSIS_BODY_BYTES, AnalysisRequest, AnalysisResult
from code_analysis.ollama_runtime import InvalidModelOutput, OllamaRuntime, RuntimeConfigurationError, RuntimeUnavailable

from .diagnosis_console import add_console_headers, mount_console
from .embedding import Embedder
from .extract import MAX_FILE_BYTES, SUPPORTED_SUFFIXES, Extracted, extract
from .retrieval import RetrievedChunk, retrieve
from .seed import index_document
from .store import ProjectScope, open_collection

BASE = Path(__file__).resolve().parents[1]
UPLOAD_ENDPOINT = "/internal/v1/documents"
MAX_DOCX_EXPANDED_BYTES = 100 * 1024 * 1024
LOG = logging.getLogger(__name__)


class IndexedDocument(BaseModel):
    document_id: UUID
    filename: str
    chunk_count: int
    status: Literal["indexed"] = "indexed"


def _extract_upload(filename: Path, data: bytes) -> Extracted:
    suffix = filename.suffix.lower()
    if suffix == ".pdf" and b"%PDF-" not in data[:1024]:
        raise HTTPException(422, "The uploaded file is not a PDF.")
    try:
        if suffix == ".docx":
            with ZipFile(BytesIO(data)) as package:
                if sum(member.file_size for member in package.infolist()) > MAX_DOCX_EXPANDED_BYTES:
                    raise HTTPException(413, "Expanded DOCX exceeds 100 MiB.")
        return extract(filename, data)
    except ValueError as error:
        detail = "Text documents must use UTF-8." if isinstance(error, UnicodeDecodeError) else str(error)
        raise HTTPException(422, detail) from error
    except (BadZipFile, OpcError, XMLSyntaxError, FileDataError, KeyError) as error:
        raise HTTPException(422, "The document could not be read.") from error


def _archive_document(
    directory: Path, filename: Path, data: bytes, metadata: dict[str, str],
) -> None:
    directory.parent.mkdir(parents=True, exist_ok=True)
    # Publish the original and its metadata together on the same filesystem.
    with TemporaryDirectory(prefix=".incoming-", dir=directory.parent) as temp:
        staging = Path(temp) / "document"
        staging.mkdir()
        (staging / f"original{filename.suffix.lower()}").write_bytes(data)
        (staging / "metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        staging.rename(directory)


def create_app(
    *,
    internal_token: str | None = None,
    upload_dir: Path | None = None,
    db_dir: Path | None = None,
    embedder_factory: Callable[[], Embedder] | None = None,
    diagnosis_runtime: OllamaRuntime | None = None,
    enable_test_ui: bool | None = None,
) -> FastAPI:
    load_dotenv(BASE / ".env", override=False)
    token = internal_token if internal_token is not None else os.getenv("RAG_INTERNAL_TOKEN", "")
    if not token.strip():
        raise RuntimeError("Set RAG_INTERNAL_TOKEN before starting the Module 3 API.")
    upload_dir = (upload_dir or Path(os.getenv("RAG_UPLOAD_DIR", str(BASE / "data" / "uploads")))).resolve()
    db_dir = (db_dir or Path(os.getenv("RAG_DB_DIR", str(BASE / ".chroma")))).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)

    bearer = HTTPBearer(auto_error=False)

    def authenticate(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> None:
        if credentials is None or not compare_digest(credentials.credentials.encode(), token.encode()):
            raise HTTPException(401, "Invalid internal credentials.", headers={"WWW-Authenticate": "Bearer"})

    @cache
    def load_embedder() -> Embedder:
        if embedder_factory is not None:
            return embedder_factory()
        return Embedder(
            device=os.getenv("RAG_DEVICE"),
            local_files_only=os.getenv("RAG_OFFLINE") == "1",
        )

    app = FastAPI(title="Module 3 AI Engine", max_body_size=MAX_FILE_BYTES + 64 * 1024)
    test_ui_enabled = os.getenv("RAG_TEST_UI") == "1" if enable_test_ui is None else enable_test_ui
    if test_ui_enabled:
        mount_console(app)
        if db_dir.is_dir():
            try:
                load_embedder()
            except Exception as error:
                LOG.warning("Test UI could not prewarm RAG (%s).", type(error).__name__)

    @app.post(
        "/internal/v1/analyze-code", response_model=AnalysisResult,
        dependencies=[Depends(authenticate)], max_body_size=MAX_ANALYSIS_BODY_BYTES,
    )
    def analyze_code(request: AnalysisRequest) -> AnalysisResult:
        return analyze(request)

    def project_scope(request: AnalysisRequest) -> ProjectScope:
        try:
            return ProjectScope(request.user_id, request.project_id)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    def gather_rag(query: AnalysisRequest, *, project: ProjectScope) -> list[RetrievedChunk]:
        if not query.user_message.strip() and not query.code_context.content.strip():
            return []
        try:
            if not db_dir.is_dir():
                raise FileNotFoundError
            collection, _ = open_collection(db_dir)
            return retrieve(
                collection, load_embedder(), query.user_message, project=project,
                code_context=query.code_context.content, top_k=2,
            )
        except Exception as error:
            LOG.warning("Diagnosis RAG unavailable (%s).", type(error).__name__)
            raise OSError("Diagnosis RAG unavailable.") from error

    @app.post(
        "/internal/v1/ai/diagnose", response_model=AiResponse,
        dependencies=[Depends(authenticate)], max_body_size=MAX_ANALYSIS_BODY_BYTES,
        responses={502: {"model": AiResponse}, 503: {"model": AiResponse}, 504: {"model": AiResponse}},
    )
    async def diagnose_for_backend(request: AnalysisRequest, response: Response) -> AiResponse:
        project = project_scope(request)
        trace = DiagnosisTrace() if test_ui_enabled else None
        try:
            runtime = diagnosis_runtime if diagnosis_runtime is not None else OllamaRuntime.from_env()
        except RuntimeConfigurationError as error:
            response.status_code = 503
            result = failure(request, "LLM_UNAVAILABLE", str(error))
        else:
            response.status_code, result = await guarded_diagnose(
                request, runtime, partial(gather_rag, project=project), trace=trace,
            )
        if trace is not None:
            add_console_headers(response, result, trace)
        return result

    @app.post(
        "/internal/v1/diagnose", response_model=DiagnosisResult,
        dependencies=[Depends(authenticate)], max_body_size=MAX_ANALYSIS_BODY_BYTES,
    )
    async def diagnose_code(request: AnalysisRequest) -> DiagnosisResult:
        project = project_scope(request)
        try:
            runtime = diagnosis_runtime if diagnosis_runtime is not None else OllamaRuntime.from_env()
            return await diagnose(request, runtime, partial(gather_rag, project=project))
        except RuntimeConfigurationError as error:
            raise HTTPException(503, {"code": "LLM_UNAVAILABLE", "message": str(error)}) from error
        except RuntimeUnavailable as error:
            raise HTTPException(503, {"code": "LLM_UNAVAILABLE", "message": "Local Ollama is unavailable."}) from error
        except TimeoutError as error:
            raise HTTPException(504, {"code": "LLM_TIMEOUT", "message": "Diagnosis deadline exceeded."}) from error
        except InvalidModelOutput as error:
            raise HTTPException(502, {
                "code": "GUARDRAIL_VIOLATION", "message": "No valid diagnosis was produced.",
            }) from error

    @app.post(
        UPLOAD_ENDPOINT, response_model=IndexedDocument, status_code=201,
        dependencies=[Depends(authenticate)],
        form_limits={"max_files": 1, "max_fields": 4, "max_part_size": 4096},
        responses={200: {"model": IndexedDocument, "description": "Existing indexed document"}},
    )
    def receive_document(
        response: Response,
        file: Annotated[UploadFile, File()],
        user_id: Annotated[str, Form(min_length=1, max_length=256)],
        project_id: Annotated[str, Form(min_length=1, max_length=256)],
        document_id: Annotated[UUID, Form()],
        language: Annotated[str, Form(min_length=1, max_length=40)] = "python",
    ) -> IndexedDocument:
        try:
            project = ProjectScope(user_id, project_id)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        language = language.strip().lower()
        filename = PurePosixPath((file.filename or "").replace("\\", "/")).name
        if not language or not filename or len(filename) > 255 or any(ord(ch) < 32 for ch in filename):
            raise HTTPException(422, "Provide a valid filename and language.")
        source = Path(filename)
        if source.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise HTTPException(415, "Supported extensions are PDF, DOCX, Markdown and TXT.")
        data = file.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "File exceeds 20 MiB.")
        if not data:
            raise HTTPException(422, "File is empty.")

        scope_key = hashlib.sha256(json.dumps([project.user_id, project.project_id]).encode()).hexdigest()
        directory = upload_dir / scope_key / str(document_id)
        metadata = {
            **project.metadata, "document_id": str(document_id), "filename": filename,
            "language": language, "sha256": hashlib.sha256(data).hexdigest(),
        }
        try:
            db_dir.mkdir(parents=True, exist_ok=True)
            with FileLock(str(db_dir / ".seed.lock"), timeout=5):
                document = None
                if directory.is_dir():
                    stored = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
                    if stored != metadata:
                        raise HTTPException(409, "This document_id already identifies a different upload.")
                else:
                    document = _extract_upload(source, data)
                    _archive_document(directory, source, data, metadata)
                embedder = load_embedder()
                collection, write_limit = open_collection(db_dir, create=True)
                chunk_count, indexed = index_document(
                    collection, embedder, data, source, size=320, overlap=48,
                    batch_size=16, write_limit=write_limit, language=language,
                    project=project, document_id=document_id, extracted=document,
                )
        except HTTPException:
            raise
        except Timeout as error:
            raise HTTPException(503, "RAG indexing is busy. Retry with the same document_id.") from error
        except Exception as error:
            LOG.exception("RAG upload failed for document %s", document_id)
            raise HTTPException(503, "RAG indexing failed. Retry with the same document_id.") from error

        if not indexed:
            response.status_code = 200
        return IndexedDocument(document_id=document_id, filename=filename, chunk_count=chunk_count)

    return app
