import json
from io import BytesIO
from uuid import uuid4

import pymupdf
import pytest
from docx import Document
from fastapi.testclient import TestClient

from knowledge_rag import api
from knowledge_rag.store import ProjectScope, open_collection

from test_pipeline import WordEmbedder

HEADERS = {"Authorization": "Bearer test-token"}


@pytest.fixture
def intake(tmp_path):
    upload_dir, db_dir = tmp_path / "uploads", tmp_path / "db"
    app = api.create_app(
        internal_token="test-token", upload_dir=upload_dir,
        db_dir=db_dir, embedder_factory=WordEmbedder,
    )
    with TestClient(app) as client:
        yield client, upload_dir, db_dir


def send(client, document_id, *, filename="notes.txt", data=b"Python dictionary lookup",
         project_id="project-one", headers=HEADERS):
    return client.post(
        api.UPLOAD_ENDPOINT,
        data={"user_id": "user-one", "project_id": project_id, "document_id": str(document_id)},
        files={"file": (filename, data)},
        headers=headers,
    )


def test_archives_and_indexes_each_project_independently(intake):
    client, uploads, db = intake
    document_id = uuid4()
    initial = send(client, document_id, filename="../../notes.txt")
    assert initial.status_code == 201, initial.text
    assert initial.json() == {"document_id": str(document_id), "filename": "notes.txt",
                              "chunk_count": 1, "status": "indexed"}
    assert send(client, document_id, filename="notes.txt").status_code == 200
    assert send(client, document_id, data=b"Different bytes").status_code == 409
    assert send(client, document_id, project_id="project-two", data=b"Other project").status_code == 201

    archives = list(uploads.glob(f"*/{document_id}/original.txt"))
    assert {path.read_bytes() for path in archives} == {b"Python dictionary lookup", b"Other project"}
    assert all(json.loads(path.with_name("metadata.json").read_text())["document_id"] == str(document_id)
               for path in archives)
    collection, _ = open_collection(db)
    assert collection.count() == 2
    for project_id, text in (("project-one", "Python dictionary lookup"), ("project-two", "Other project")):
        rows = collection.get(where=ProjectScope("user-one", project_id).where)
        assert rows["documents"] == [text]
        assert rows["metadatas"][0]["document_id"] == str(document_id)


def test_uploads_pdf_and_docx(intake):
    client, _, db = intake
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Python lists")
        assert send(client, uuid4(), filename="guide.pdf", data=pdf.tobytes()).status_code == 201

    doc = Document()
    doc.add_heading("Python dictionaries", level=1)
    doc.add_paragraph("Check whether the key exists.")
    raw = BytesIO()
    doc.save(raw)
    assert send(client, uuid4(), filename="guide.docx", data=raw.getvalue()).status_code == 201
    collection, _ = open_collection(db)
    rows = collection.get(include=["metadatas"])
    metadata = {row["format"]: row for row in rows["metadatas"]}
    assert metadata["pdf"]["page"] == 1
    assert metadata["docx"]["heading"] == "Python dictionaries"


@pytest.mark.parametrize(("filename", "data", "status"), [
    ("example.py", b"pass", 415),
    ("invalid.pdf", b"Not a PDF", 422),
    ("invalid.docx", b"Not a DOCX", 422),
    ("invalid.txt", b"\xff", 422),
    ("empty.txt", b"", 422),
])
def test_invalid_files_are_not_archived(intake, filename, data, status):
    client, uploads, _ = intake
    assert send(client, uuid4(), filename=filename, data=data).status_code == status
    assert not list(uploads.iterdir())


def test_auth_and_size_limits(intake, monkeypatch):
    client, uploads, db = intake
    assert send(client, uuid4(), headers={}).status_code == 401
    monkeypatch.setattr(api, "MAX_FILE_BYTES", 32)
    assert send(client, uuid4(), data=b"x" * 33).status_code == 413
    app = api.create_app(internal_token="test-token", upload_dir=uploads, db_dir=db)
    with TestClient(app) as bounded:
        assert bounded.post(api.UPLOAD_ENDPOINT, headers=HEADERS,
                            content=b"x" * (32 + 64 * 1024 + 1)).status_code == 413
    assert not list(uploads.iterdir())


def test_retry_after_index_failure_keeps_original(tmp_path, monkeypatch):
    upload_dir, db_dir = tmp_path / "uploads", tmp_path / "db"
    app = api.create_app(
        internal_token="test-token", upload_dir=upload_dir,
        db_dir=db_dir, embedder_factory=WordEmbedder,
    )
    document_id = uuid4()

    def unavailable(*args, **kwargs):
        raise RuntimeError("index unavailable")

    with TestClient(app) as client:
        with monkeypatch.context() as patch:
            patch.setattr(api, "index_document", unavailable)
            assert send(client, document_id).status_code == 503
        assert next(upload_dir.glob(f"*/{document_id}/original.txt")).read_bytes() == b"Python dictionary lookup"
        assert send(client, document_id).status_code == 201
        assert send(client, document_id).status_code == 200
    collection, _ = open_collection(db_dir)
    assert collection.count() == 1
