import asyncio
import json
from uuid import uuid4

import pytest

from ai_engine.schemas.analysis_request import AnalysisRequest
from ai_engine.services.input_processor import InputProcessor
from ai_engine.services.llm.client import OllamaClientError
from ai_engine.services.llm.generator import LLMGenerator


class FakeOllamaClient:
    def __init__(self, content: str):
        self.content = content
        self.received_format = None
        self.received_model = None
        self.received_num_predict = None

    async def generate(
        self,
        messages,
        response_format=None,
        model=None,
        num_predict=None,
    ):
        self.received_format = response_format
        self.received_model = model
        self.received_num_predict = num_predict
        return self.content


def create_debug_case(hint_level: str = "Level 1"):
    request = AnalysisRequest(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        message="Help me debug this code",
        code_snippet="arr = [1]\nprint(arr[1])",
        language="python",
        hint_level=hint_level,
    )
    return InputProcessor.process(request)


def create_model_json(suggested_code=None):
    return json.dumps(
        {
            "answer": "Check the valid index range of the list.",
            "suggested_code": suggested_code,
            "findings": [],
            "target_range": None,
            "confidence": 0.82,
            "required_context": [],
            "analysis_limitations": [],
        }
    )


def create_model_json_with_confidence(confidence):
    response = json.loads(create_model_json())
    response["confidence"] = confidence
    return json.dumps(response)


def test_generator_returns_structured_output_and_json_schema():
    client = FakeOllamaClient(create_model_json())
    generator = LLMGenerator(client=client)

    result = asyncio.run(generator.generate(create_debug_case()))

    assert result.answer.startswith("Check the valid index")
    assert result.confidence == 0.82
    assert "properties" in client.received_format
    assert set(client.received_format["required"]) == {
        "answer",
        "suggested_code",
        "confidence",
    }
    assert client.received_model == "qwen2.5-coder:1.5b"
    assert client.received_num_predict == 128


def test_explanation_level_uses_quality_model_and_detailed_output_budget():
    client = FakeOllamaClient(create_model_json())
    generator = LLMGenerator(client=client)

    asyncio.run(generator.generate(create_debug_case("Level 2")))

    assert client.received_model == "qwen2.5-coder:3b"
    assert client.received_num_predict == 320


def test_solution_level_uses_the_quality_model():
    client = FakeOllamaClient(create_model_json())
    generator = LLMGenerator(client=client)

    asyncio.run(generator.generate(create_debug_case("Level 3")))

    assert client.received_model == "qwen2.5-coder:3b"
    assert client.received_num_predict == 384


def test_generator_normalizes_percentage_confidence_from_local_model():
    response = json.loads(create_model_json())
    response["confidence"] = 85
    response["findings"] = [
        {
            "error_type": "ZeroDivisionError",
            "error_code": None,
            "error_location": None,
            "root_cause": "Dividing by an empty collection.",
            "finding_status": "SUSPECTED",
            "confidence": 90,
            "evidence": [],
        }
    ]
    generator = LLMGenerator(client=FakeOllamaClient(json.dumps(response)))

    result = asyncio.run(generator.generate(create_debug_case("Level 3")))

    assert result.confidence == 0.85
    assert result.findings[0].confidence == 0.9


def test_generator_removes_suggested_code_for_level_1():
    client = FakeOllamaClient(create_model_json("print(arr[0])"))
    generator = LLMGenerator(client=client)

    result = asyncio.run(generator.generate(create_debug_case("Level 1")))

    assert result.suggested_code is None


def test_generator_rejects_invalid_json():
    client = FakeOllamaClient("not-json")
    generator = LLMGenerator(client=client)

    with pytest.raises(OllamaClientError):
        asyncio.run(generator.generate(create_debug_case()))


def test_level_3_low_confidence_is_explicitly_marked_as_uncertain():
    client = FakeOllamaClient(
        create_model_json_with_confidence(0.65).replace(
            '"suggested_code": null',
            '"suggested_code": "print(arr[0])"',
        )
    )
    generator = LLMGenerator(client=client)

    result = asyncio.run(
        generator.generate(create_debug_case("Level 3"))
    )

    assert "chưa đủ căn cứ" in result.answer.casefold()
    assert result.suggested_code is None
