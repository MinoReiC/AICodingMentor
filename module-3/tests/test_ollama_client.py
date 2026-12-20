import asyncio

from ai_engine.services.llm import client as client_module
from ai_engine.services.llm.client import OllamaClient


class FakeResponse:
    def raise_for_status(self):
        pass

    def json(self):
        return {"message": {"content": "ok"}}


class FakeAsyncClient:
    def __init__(self, *, timeout):
        self.timeout = timeout
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def post(self, url, json):
        self.request = {"url": url, "payload": json}
        return FakeResponse()


def test_ollama_request_uses_configured_output_token_limit(monkeypatch):
    fake_client = FakeAsyncClient(timeout=1)
    monkeypatch.setattr(
        client_module.httpx,
        "AsyncClient",
        lambda *, timeout: fake_client,
    )
    ollama = OllamaClient()

    response = asyncio.run(
        ollama.generate([{"role": "user", "content": "Explain this error."}])
    )

    assert response == "ok"
    assert fake_client.request["payload"]["options"]["num_predict"] == (
        ollama.settings.ollama_num_predict
    )


def test_ollama_request_accepts_level_specific_model_and_token_budget(
    monkeypatch,
):
    fake_client = FakeAsyncClient(timeout=1)
    monkeypatch.setattr(
        client_module.httpx,
        "AsyncClient",
        lambda *, timeout: fake_client,
    )
    ollama = OllamaClient()

    asyncio.run(
        ollama.generate(
            [{"role": "user", "content": "Explain this error."}],
            model="qwen2.5-coder:3b",
            num_predict=384,
        )
    )

    assert fake_client.request["payload"]["model"] == "qwen2.5-coder:3b"
    assert fake_client.request["payload"]["options"]["num_predict"] == 384
