import httpx
import numpy as np
from fastapi.testclient import TestClient

from code_analysis.ollama_runtime import OllamaRuntime
from knowledge_rag.api import create_app
from knowledge_rag.store import GLOBAL_FILTER, open_collection

from test_ai_guardrail import AUTH, ENDPOINT, answer
from test_diagnosis_api import example_request, proposal
from test_retrieval import ContextEmbedder, vector


def test_console_checks_contract_and_reports_actual_prompt_chunks(tmp_path):
    db_dir = tmp_path / "db"
    collection, _ = open_collection(db_dir, create=True)
    collection.add(
        ids=["chunk-1"], documents=["Index errors when accessing Python lists"],
        metadatas=[{**GLOBAL_FILTER, "document_title": "Index errors", "source": "lists.md"}],
        embeddings=np.array([vector(1.0)]),
    )
    finding = {**proposal(), "evidence": ["ast-1", "e1", "chunk-1"]}
    runtime = OllamaRuntime("local-test", "http://127.0.0.1:11434",
                            httpx.MockTransport(lambda _: answer(finding=finding)))
    settings = dict(internal_token="test-token", upload_dir=tmp_path / "uploads",
                    db_dir=db_dir, embedder_factory=ContextEmbedder, diagnosis_runtime=runtime)
    with TestClient(create_app(**settings, enable_test_ui=True)) as client:
        page = client.get("/test-ui/")
        assert page.status_code == 200 and "request-form" in page.text
        assert "connect-src 'self'" in page.headers["Content-Security-Policy"]
        assert client.get("/test-ui/assets/console.js").status_code == 200
        assert client.post(ENDPOINT, json=example_request()).status_code == 401
        result = client.post(ENDPOINT, json=example_request(), headers=AUTH)
        assert result.status_code == 200, result.text
        assert result.headers["X-Test-Contract"] == "passed"
        assert result.headers["X-Test-Rag-Status"] == "used"
        assert result.headers["X-Test-Rag-Chunks"] == "1"
        assert result.json()["references"] == [
            {"title": "Index errors", "source": "lists.md", "programming_language": "python"},
        ]
    with TestClient(create_app(**settings, enable_test_ui=False)) as client:
        assert client.get("/test-ui/").status_code == 404
        regular = client.post(ENDPOINT, json=example_request(), headers=AUTH)
        assert regular.json() == result.json()
        assert "X-Test-Contract" not in regular.headers
