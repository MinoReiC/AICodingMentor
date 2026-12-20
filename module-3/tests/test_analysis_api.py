from uuid import uuid4
import pytest
from ai_engine.api.dependencies import get_generator, get_pipeline

from fastapi.testclient import TestClient

from ai_engine.main import app
from ai_engine.services.llm.generator import GeneratedAnalysis
import asyncio

from ai_engine.services.rag.pipeline import RAGPipelineError

client = TestClient(app)

URL = "/internal/v1/ai/diagnose"


def create_valid_payload():
    # Giống dữ liệu Module 2 gửi xuống
    return {
        "request_id": str(uuid4()),
        "session_id": str(uuid4()),
        "user_id": "anonymous-local-user",
        "use_user_docs": True,
        "message": "Help me debug this code",
        "code_snippet": "arr = [1]\nprint(arr[1])",
        "relative_path": "main.py",
        "line_offset": 1,
        "language": "python",
        "hint_level": "Level 1",
        "parsed_error": {
            "error_category": "RUNTIME",
            "error_type": "IndexError",
            "error_message": "list index out of range",
            "error_line": 2,
        },
        "raw_diagnostics": [],
        "terminal_log": None,
        "conversation_history": [],
        "execution_trace": None,
    }


def test_diagnose_success():
    payload = create_valid_payload()

    response = client.post(URL, json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["request_id"] == payload["request_id"]
    assert data["hint_level"] == "Level 1"
    assert data["status"] == "success"
    assert data["suggested_code"] is None
    assert data["confidence"] == 0.9
    assert len(data["references"]) == 1
    assert data["references"][0]["title"] == "python_rules.md"
    assert "Retrieved context" in data["answer"]


def test_diagnose_accepts_history():
    payload = create_valid_payload()
    payload["conversation_history"] = [
        {"role": "user", "content": "why?", "hint_level": None},
        {"role": "assistant", "content": "look at line 2", "hint_level": "Level 1"},
    ]

    response = client.post(URL, json=payload)

    assert response.status_code == 200


def test_diagnose_missing_required_field():
    payload = create_valid_payload()
    del payload["hint_level"]

    response = client.post(URL, json=payload)

    assert response.status_code == 422


def test_diagnose_invalid_hint_level():
    payload = create_valid_payload()
    payload["hint_level"] = "Level 4"

    response = client.post(URL, json=payload)

    assert response.status_code == 422


def test_diagnose_unsupported_language():
    payload = create_valid_payload()
    payload["language"] = "ruby"

    response = client.post(URL, json=payload)

    assert response.status_code == 200
    assert response.json()["analysis_limitations"]


def test_health():
    response = client.get("/internal/v1/health")

    assert response.status_code == 200

class FakePipeline:
    async def retrieve_context(self, session_id, query, top_k=4):
        return [
            {
                "content": "IndexError xảy ra khi truy cập index không tồn tại.",
                "source_name": "python_rules.md",
                "chunk_index": 0,
            }
        ]


class FakeGenerator:
    async def generate(self, debug_case, retrieved_context=None):
        error = debug_case.parsed_error
        error_type = error.error_type if error else "Unknown"

        return GeneratedAnalysis(
            answer=(
                f"Problem Overview: {error_type}\n"
                f"Retrieved context: {retrieved_context or 'None'}"
            ),
            confidence=0.9,
        )


@pytest.fixture(autouse=True)
def override_dependencies():
    app.dependency_overrides[get_pipeline] = lambda: FakePipeline()
    app.dependency_overrides[get_generator] = lambda: FakeGenerator()

    yield

    app.dependency_overrides.clear()

class ConfigurablePipeline:
    def __init__(self, chunks=None, error=None):
        self.chunks = chunks or []
        self.error = error
        self.calls = 0

    async def retrieve_context(self, session_id, query, top_k=4):
        self.calls += 1

        if self.error:
            raise self.error

        return self.chunks


def use_pipeline(pipeline):
    app.dependency_overrides[get_pipeline] = lambda: pipeline


def test_references_include_document_id_and_source_name():
    use_pipeline(
        ConfigurablePipeline(
            chunks=[
                {
                    "content": "IndexError xảy ra khi index vượt quá độ dài.",
                    "document_id": "doc-123",
                    "source_name": "python_rules.md",
                    "chunk_index": 0,
                }
            ]
        )
    )

    data = client.post(URL, json=create_valid_payload()).json()

    assert data["references"] == [
        {
            "document_id": "doc-123",
            "title": "python_rules.md",
            "source": "python_rules.md",
            "programming_language": "plaintext",
            "snippet": "IndexError xảy ra khi index vượt quá độ dài.",
        }
    ]


def test_references_are_empty_when_user_docs_are_not_used():
    pipeline = ConfigurablePipeline(
        chunks=[{"content": "x", "document_id": "d", "source_name": "a.md"}]
    )
    use_pipeline(pipeline)

    payload = create_valid_payload()
    payload["use_user_docs"] = False

    data = client.post(URL, json=payload).json()

    assert data["references"] == []
    assert pipeline.calls == 0


def test_references_are_empty_when_no_document_matches():
    use_pipeline(ConfigurablePipeline(chunks=[]))

    response = client.post(URL, json=create_valid_payload())

    assert response.status_code == 200
    assert response.json()["references"] == []


def test_references_are_empty_when_rag_is_unavailable():
    use_pipeline(ConfigurablePipeline(error=RAGPipelineError("ChromaDB down")))

    response = client.post(URL, json=create_valid_payload())
    data = response.json()

    assert response.status_code == 200
    assert data["references"] == []
    assert data["analysis_limitations"]


def test_long_chunk_is_shortened_at_a_word_boundary():
    long_text = "từ " * 400  # 1200 ký tự
    use_pipeline(
        ConfigurablePipeline(
            chunks=[
                {"content": long_text, "document_id": "d", "source_name": "a.md"}
            ]
        )
    )

    snippet = client.post(URL, json=create_valid_payload()).json()[
        "references"
    ][0]["snippet"]

    assert len(snippet) <= 501
    assert snippet.endswith("…")
    assert snippet[:-1].endswith("từ")  # không cắt giữa chữ


def test_empty_and_repeated_chunks_are_not_listed_twice():
    chunk = {"content": "cùng một đoạn", "document_id": "d", "source_name": "a.md"}
    use_pipeline(
        ConfigurablePipeline(
            chunks=[
                chunk,
                dict(chunk),
                {"content": "   ", "document_id": "d", "source_name": "a.md"},
                {**chunk, "document_id": "other"},
            ]
        )
    )

    references = client.post(URL, json=create_valid_payload()).json()[
        "references"
    ]

    assert [item["document_id"] for item in references] == ["d", "other"]


def test_references_come_from_documents_uploaded_in_the_same_session(
    pipeline, tmp_path
):
    payload = create_valid_payload()
    other_session = str(uuid4())

    for session_id, document_id, name in (
        (payload["session_id"], "doc-123", "python_rules.md"),
        (other_session, "doc-other", "secret.md"),
    ):
        file_path = tmp_path / name
        file_path.write_text(f"Nội dung của {name}", encoding="utf-8")

        asyncio.run(
            pipeline.ingest_document(
                session_id=session_id,
                file_path=file_path,
                document_id=document_id,
            )
        )

    use_pipeline(pipeline)

    data = client.post(URL, json=payload).json()

    # Chỉ tài liệu của đúng session, kèm document_id và tên tệp.
    assert [(r["document_id"], r["title"]) for r in data["references"]] == [
        ("doc-123", "python_rules.md")
    ]