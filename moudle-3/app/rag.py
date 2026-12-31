from __future__ import annotations

import hashlib
import io
import logging
import math
import os
import re
import zipfile
from pathlib import Path
from typing import Any

import fitz
from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from dotenv import dotenv_values
from langchain_text_splitters import RecursiveCharacterTextSplitter

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEED_DIRECTORY = PROJECT_ROOT / "knowledge" / "seed"
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
logger = logging.getLogger(__name__)


class RagUnavailableError(RuntimeError):
    pass


def _config_value(key: str, default: str) -> str:
    config = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    return (config.get(key) or "").strip() or default


def _resolve_data_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else PROJECT_ROOT / path


class _VectorList(list):
    def tolist(self) -> list[list[float]]:
        return [list(vector) for vector in self]


class _HashedLexicalEmbedder:
    """Offline hashed bag-of-token embedding fallback when sentence-transformers is missing."""

    dimension = 384
    _TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)

    def encode(
        self,
        texts: list[str],
        *,
        batch_size: int = 32,
        normalize_embeddings: bool = True,
        convert_to_numpy: bool = True,
        show_progress_bar: bool = False,
    ) -> _VectorList:
        vectors = _VectorList()
        for text in texts:
            vector = [0.0] * self.dimension
            counts: dict[str, int] = {}
            for token in self._TOKEN_RE.findall((text or "").lower()):
                counts[token] = counts.get(token, 0) + 1
            for token, count in counts.items():
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                bucket = int.from_bytes(digest[:4], "little") % self.dimension
                sign = 1.0 if digest[4] & 1 else -1.0
                vector[bucket] += sign * (1.0 + math.log(count))
            if normalize_embeddings:
                norm = math.sqrt(sum(value * value for value in vector))
                if norm > 0:
                    vector = [value / norm for value in vector]
            vectors.append(vector)
        return vectors


def configured_top_k() -> int:
    try:
        top_k = int(_config_value("RAG_TOP_K", "5"))
    except ValueError:
        raise ValueError("RAG_TOP_K phải là số nguyên từ 1 đến 5.") from None
    if not 1 <= top_k <= 5:
        raise ValueError("RAG_TOP_K phải là số nguyên từ 1 đến 5.")
    return top_k


def chunk_text(text: str, *, chunk_size: int = 800, chunk_overlap: int = 100) -> list[str]:
    if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("Kích thước chunk hoặc overlap không hợp lệ.")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        add_start_index=False,
    )
    return [chunk.strip() for chunk in splitter.split_text(text) if chunk.strip()]


_SECTION_HEADING_RE = re.compile(
    r"(?m)^(?:#{1,4}\s+.+|(?:Điều|Mục|Phần|Section|Chapter|FR-[A-Z0-9-]+|\d+(?:\.\d+)*\.)\s+[^\r\n]{2,100})$"
)


def _chunk_page_with_sections(
    text: str,
    *,
    chunk_size: int = 800,
    chunk_overlap: int = 100,
    start_index: int = 0,
    fallback_section: str = "Nội dung chính",
) -> list[dict[str, Any]]:
    chunks = chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    active_section = fallback_section
    enriched: list[dict[str, Any]] = []
    for offset, chunk in enumerate(chunks):
        headings = _SECTION_HEADING_RE.findall(chunk)
        chunk_section = headings[0].lstrip("#").strip()[:120] if headings else active_section
        if headings:
            active_section = headings[-1].lstrip("#").strip()[:120]
        enriched.append(
            {
                "text": chunk,
                "section_title": chunk_section,
                "chunk_index": start_index + offset,
            }
        )
    return enriched


def stable_chunk_id(document_id: str, content_version: str, index: int) -> str:
    identity = f"{document_id}:{content_version}:{index}".encode("utf-8")
    return hashlib.sha256(identity).hexdigest()


def build_scope_filter(*, use_user_docs: bool, user_id: str | None) -> dict[str, Any]:
    if use_user_docs and user_id and user_id.strip():
        return {
            "$or": [
                {"scope": "GLOBAL"},
                {"$and": [{"scope": "USER"}, {"user_id": user_id.strip()}]},
            ]
        }
    return {"scope": "GLOBAL"}


def extract_document_text(file_name: str, content: bytes) -> list[dict[str, Any]]:
    if not content:
        raise ValueError("Tệp tải lên bị rỗng.")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("Dung lượng tệp vượt quá giới hạn 10 MB.")

    extension = Path(file_name).suffix.lower()
    if extension == ".pdf":
        try:
            with fitz.open(stream=content, filetype="pdf") as pdf:
                pages = [
                    {"page": number, "text": page.get_text("text").strip()}
                    for number, page in enumerate(pdf, start=1)
                ]
        except (fitz.FileDataError, fitz.EmptyFileError, ValueError):
            raise ValueError("Không thể đọc nội dung PDF.") from None
    elif extension == ".docx":
        try:
            document = Document(io.BytesIO(content))
        except (ValueError, OSError, PackageNotFoundError, zipfile.BadZipFile):
            raise ValueError("Không thể đọc nội dung DOCX.") from None
        sections = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    sections.append(" | ".join(cells))
        pages = [{"page": 1, "text": "\n".join(sections)}]
    elif extension in {".txt", ".md"}:
        if b"\x00" in content[:4096]:
            raise ValueError("Không thể đọc nội dung tệp văn bản chứa ký tự nhị phân.")
        try:
            text_content = content.decode("utf-8-sig").strip()
        except UnicodeDecodeError:
            text_content = content.decode("utf-8", errors="replace").strip()
        pages = [{"page": 1, "text": text_content}]
    else:
        raise ValueError("Chỉ chấp nhận tệp định dạng .pdf, .docx, .md hoặc .txt.")

    if not any(page["text"] for page in pages):
        raise ValueError("Không trích xuất được văn bản từ tài liệu.")
    return pages


class RagService:
    def __init__(self) -> None:
        self._client = None
        self._collection = None
        self._embedder = None
        self._ready = False
        self._failure_code: str | None = None

    @property
    def status(self) -> str:
        if self._ready:
            return "ready"
        return "unavailable"

    @property
    def failure_code(self) -> str | None:
        return self._failure_code

    def _load_embedder(self, model_name: str, sentence_cache: Path) -> Any:
        try:
            from sentence_transformers import SentenceTransformer

            return SentenceTransformer(
                model_name,
                cache_folder=str(sentence_cache),
                device="cpu",
            )
        except Exception as error:
            logger.warning("rag_embedding_fallback failure_type=%s", type(error).__name__)
            return _HashedLexicalEmbedder()

    def initialize(self) -> None:
        if self._ready:
            return

        try:
            model_cache = _resolve_data_path(_config_value("HF_HOME", ".rag_data/hf_cache"))
            sentence_cache = _resolve_data_path(
                _config_value(
                    "SENTENCE_TRANSFORMERS_HOME",
                    str(model_cache / "sentence-transformers"),
                )
            )
            model_cache.mkdir(parents=True, exist_ok=True)
            sentence_cache.mkdir(parents=True, exist_ok=True)
            os.environ["HF_HOME"] = str(model_cache)
            os.environ["SENTENCE_TRANSFORMERS_HOME"] = str(sentence_cache)
            os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

            import chromadb

            model_name = _config_value("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
            model = self._load_embedder(model_name, sentence_cache)
            persistent_path = _resolve_data_path(_config_value("CHROMA_PATH", ".rag_data/chroma_db"))
            persistent_path.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(persistent_path))
            collection = client.get_or_create_collection(
                name="coding_mentor_knowledge",
                metadata={"hnsw:space": "cosine"},
            )
            self._client = client
            self._collection = collection
            self._embedder = model
            self._seed_knowledge()
            self._ready = True
            self._failure_code = None
        except Exception as error:
            self._failure_code = type(error).__name__
            logger.error("rag_initialization_failed failure_type=%s", self._failure_code)
            raise RagUnavailableError("Không khởi tạo được kho tri thức cục bộ.") from error

    def _encode(self, texts: list[str]) -> list[list[float]]:
        if self._embedder is None:
            raise RagUnavailableError("Embedding chưa sẵn sàng.")
        return self._embedder.encode(
            texts,
            batch_size=32,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        ).tolist()

    @staticmethod
    def _programming_language(file_name: str) -> str:
        seed_language = Path(file_name).stem.split("-", maxsplit=1)[0].lower()
        if seed_language in {"python", "java", "cpp", "javascript"}:
            return seed_language
        return "plaintext"

    def _index_pages(
        self,
        *,
        document_id: str,
        scope: str,
        user_id: str | None,
        file_name: str,
        pages: list[dict[str, Any]],
    ) -> int:
        if self._collection is None:
            raise RagUnavailableError("Kho vector chưa sẵn sàng.")

        content = "\n".join(page["text"] for page in pages)
        version = hashlib.sha256(content.encode("utf-8")).hexdigest()
        documents: list[str] = []
        metadatas: list[dict[str, Any]] = []
        running_index = 0
        fallback_section = Path(file_name).name
        for page in pages:
            enriched_chunks = _chunk_page_with_sections(
                page["text"],
                start_index=running_index,
                fallback_section=fallback_section,
            )
            running_index += len(enriched_chunks)
            for item in enriched_chunks:
                documents.append(item["text"])
                metadatas.append(
                    {
                        "document_id": document_id,
                        "content_version": version,
                        "scope": scope,
                        "user_id": user_id or "",
                        "file_name": file_name,
                        "page": int(page["page"]),
                        "section_title": item["section_title"],
                        "chunk_index": int(item["chunk_index"]),
                        "programming_language": self._programming_language(file_name),
                    }
                )
        if not documents:
            raise ValueError("Tài liệu không tạo được chunk văn bản.")

        ids = [stable_chunk_id(document_id, version, index) for index in range(len(documents))]
        self._collection.upsert(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=self._encode(documents),
        )
        existing = self._collection.get(where={"document_id": document_id}, include=[])
        current_ids = set(ids)
        stale_ids = [chunk_id for chunk_id in existing["ids"] if chunk_id not in current_ids]
        if stale_ids:
            self._collection.delete(ids=stale_ids)
        return len(documents)

    def _seed_knowledge(self) -> None:
        if not SEED_DIRECTORY.exists():
            return
        for seed_file in sorted(SEED_DIRECTORY.glob("*.md")):
            text = seed_file.read_text(encoding="utf-8").strip()
            if text:
                self._index_pages(
                    document_id=f"seed:{seed_file.stem}",
                    scope="GLOBAL",
                    user_id=None,
                    file_name=seed_file.name,
                    pages=[{"page": 1, "text": text}],
                )

    def ingest_document(
        self,
        *,
        document_id: str,
        scope: str,
        user_id: str | None,
        file_name: str,
        content: bytes,
    ) -> int:
        if not self._ready:
            raise RagUnavailableError("Kho tri thức cục bộ chưa sẵn sàng.")
        if scope not in {"GLOBAL", "USER"}:
            raise ValueError("Phạm vi tài liệu không hợp lệ.")
        if scope == "USER" and not user_id:
            raise ValueError("Tài liệu USER cần user_id.")
        pages = extract_document_text(file_name, content)
        return self._index_pages(
            document_id=document_id,
            scope=scope,
            user_id=user_id if scope == "USER" else None,
            file_name=Path(file_name).name,
            pages=pages,
        )

    def delete_document(self, document_id: str) -> bool:
        if not self._ready or self._collection is None:
            raise RagUnavailableError("Kho tri thức cục bộ chưa sẵn sàng.")
        existing = self._collection.get(where={"document_id": document_id}, include=[])
        if not existing["ids"]:
            return False
        self._collection.delete(ids=existing["ids"])
        return True

    @staticmethod
    def _query_tokens(query: str) -> set[str]:
        stop_words = {
            "the", "and", "for", "with", "this", "that", "from", "into", "line",
            "file", "code", "error", "lỗi", "của", "trong", "khi", "chạy", "đoạn",
            "này", "hãy", "phân", "tích", "theo", "cấp", "hướng", "dẫn", "đã", "chọn",
            "tôi", "gặp", "def", "return", "var", "let", "const", "int", "void",
            "giúp", "mình", "sửa", "hết", "các", "và", "là", "bị", "cho", "với",
            "tại", "sao", "như", "thế", "nào", "để", "tìm", "xem", "kiểm", "tra",
        }
        raw = re.findall(r"[\w+#.-]{2,}", query.lower())
        tokens: set[str] = set()
        for token in raw:
            for part in re.split(r"[.\-_/]+", token):
                cleaned = part.strip(".,:;()[]{}")
                if len(cleaned) >= 2 and cleaned not in stop_words:
                    tokens.add(cleaned)
        return tokens

    @staticmethod
    def _dedupe_key(text: str, metadata: dict[str, Any]) -> str:
        normalized = " ".join(text.split()).lower()[:240]
        return f"{metadata.get('document_id', '')}:{normalized}"

    @staticmethod
    def _rerank_score(
        *,
        distance_value: float,
        text: str,
        metadata: dict[str, Any],
        query_tokens: set[str],
        normalized_language: str | None,
        analysis_mode: str = "STANDARD",
    ) -> float:
        semantic = max(0.0, min(1.0, 1.0 - distance_value))
        haystack = f"{metadata.get('file_name', '')}\n{text}".lower()
        if query_tokens:
            hits = sum(1 for token in query_tokens if token in haystack)
            lexical = min(1.0, hits / min(len(query_tokens), 6))
        else:
            lexical = 0.0

        chunk_lang = str(metadata.get("programming_language") or "plaintext").lower()
        lang_bonus = 0.0
        if normalized_language in {"python", "java", "cpp", "javascript"}:
            if chunk_lang == normalized_language:
                lang_bonus = 0.16
            elif chunk_lang == "plaintext":
                lang_bonus = 0.03 if analysis_mode != "BUSINESS_DOCS" else 0.06
            else:
                lang_bonus = -0.14

        scope_bonus = 0.0
        if metadata.get("scope") == "USER":
            scope_bonus = 0.18 if analysis_mode == "BUSINESS_DOCS" else 0.03
        score = 0.68 * semantic + 0.32 * lexical + lang_bonus + scope_bonus
        return round(max(0.0, min(1.0, score)), 4)

    @staticmethod
    def _build_user_scope_filter(
        user_id: str,
        selected_document_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        doc_ids = [doc_id.strip() for doc_id in (selected_document_ids or []) if str(doc_id).strip()]
        clauses: list[dict[str, Any]] = [{"scope": "USER"}, {"user_id": user_id}]
        if len(doc_ids) == 1:
            clauses.append({"document_id": doc_ids[0]})
        elif len(doc_ids) > 1:
            clauses.append({"document_id": {"$in": doc_ids}})
        return {"$and": clauses}

    def search(
        self,
        *,
        query: str,
        user_id: str | None,
        use_user_docs: bool,
        top_k: int,
        language: str | None = None,
        selected_document_ids: list[str] | None = None,
        analysis_mode: str = "STANDARD",
    ) -> list[dict[str, Any]]:
        if not self._ready or self._collection is None:
            raise RagUnavailableError("Kho tri thức cục bộ chưa sẵn sàng.")
        count = self._collection.count()
        if count == 0:
            return []

        normalized_language = (language or "").strip().lower() or None
        query_tokens = self._query_tokens(query)
        candidate_k = min(max(top_k * 3, 12), count)
        candidates: dict[str, dict[str, Any]] = {}
        scopes: list[tuple[str, dict[str, Any]]] = [("GLOBAL", {"scope": "GLOBAL"})]
        if use_user_docs and user_id and user_id.strip():
            scopes.insert(
                0,
                ("USER", self._build_user_scope_filter(user_id.strip(), selected_document_ids)),
            )

        embedding = self._encode([query[:4000]])[0]
        using_hashed = isinstance(self._embedder, _HashedLexicalEmbedder)
        for scope_name, scope_filter in scopes:
            results = self._collection.query(
                query_embeddings=[embedding],
                n_results=candidate_k,
                where=scope_filter,
                include=["documents", "metadatas", "distances"],
            )
            ids = results.get("ids", [[]])[0]
            documents = results.get("documents", [[]])[0]
            metadatas = results.get("metadatas", [[]])[0]
            distances = results.get("distances", [[]])[0]
            max_distance = 1.05 if using_hashed else (
                1.25 if (scope_name == "USER" and analysis_mode == "BUSINESS_DOCS") else 0.9
            )
            for chunk_id, text, metadata, distance in zip(ids, documents, metadatas, distances, strict=True):
                distance_value = float(distance)
                if not text or not metadata or distance_value > max_distance:
                    continue
                relevance = self._rerank_score(
                    distance_value=distance_value,
                    text=text,
                    metadata=metadata,
                    query_tokens=query_tokens,
                    normalized_language=normalized_language,
                    analysis_mode=analysis_mode,
                )
                if not (scope_name == "USER" and analysis_mode == "BUSINESS_DOCS"):
                    if using_hashed:
                        if relevance < 0.18:
                            continue
                    elif distance_value > 0.8 and relevance < 0.32:
                        continue
                dedupe_key = self._dedupe_key(text, metadata)
                candidate = {
                    "chunk_id": chunk_id,
                    "text": text,
                    "metadata": metadata,
                    "distance": distance_value,
                    "relevance": relevance,
                }
                existing = candidates.get(dedupe_key)
                if existing is None or candidate["relevance"] > existing["relevance"]:
                    candidates[dedupe_key] = candidate

        limit = max(1, top_k)
        ranked = sorted(
            candidates.values(),
            key=lambda match: (-match["relevance"], match["distance"]),
        )
        if analysis_mode == "BUSINESS_DOCS":
            user_ranked = [m for m in ranked if m["metadata"].get("scope") == "USER"]
            global_ranked = [m for m in ranked if m["metadata"].get("scope") != "USER"]
            reserved_user = user_ranked[: max(1, min(len(user_ranked), max(2, limit - 1)))]
            remaining = [m for m in global_ranked if m not in reserved_user]
            return (reserved_user + remaining)[:limit]
        return ranked[:limit]

    def get_user_document_overview(
        self,
        *,
        user_id: str | None,
        selected_document_ids: list[str] | None = None,
        exclude_chunk_ids: set[str] | None = None,
        max_chars: int = 3200,
    ) -> list[dict[str, Any]]:
        if not self._ready or self._collection is None or not user_id or not user_id.strip():
            return []
        if not hasattr(self._collection, "get"):
            return []

        scope_filter = self._build_user_scope_filter(user_id.strip(), selected_document_ids)
        try:
            raw = self._collection.get(where=scope_filter, include=["documents", "metadatas"])
        except Exception:
            return []

        ids = raw.get("ids") or []
        documents = raw.get("documents") or []
        metadatas = raw.get("metadatas") or []
        excluded = exclude_chunk_ids or set()

        ordered: list[tuple[tuple[str, int, int], dict[str, Any]]] = []
        for chunk_id, text, metadata in zip(ids, documents, metadatas):
            if not text or not metadata or chunk_id in excluded:
                continue
            file_name = str(metadata.get("file_name") or "")
            page = int(metadata.get("page") or 1)
            chunk_index = int(metadata.get("chunk_index") or 0)
            ordered.append(
                (
                    (file_name, page, chunk_index),
                    {
                        "chunk_id": chunk_id,
                        "text": text,
                        "metadata": metadata,
                        "distance": 0.45,
                        "relevance": 0.55,
                    },
                )
            )
        ordered.sort(key=lambda item: item[0])

        overview: list[dict[str, Any]] = []
        total_chars = 0
        for _, chunk in ordered:
            chunk_len = len(chunk["text"])
            if overview and total_chars + chunk_len > max_chars:
                break
            overview.append(chunk)
            total_chars += min(chunk_len, max_chars)
        return overview


rag_service = RagService()
