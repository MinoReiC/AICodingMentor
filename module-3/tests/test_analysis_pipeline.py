import asyncio
import time
from uuid import uuid4

import pytest

from ai_engine.schemas.analysis_request import AnalysisRequest
from ai_engine.services.analysis import pipeline as analysis_pipeline_module
from ai_engine.services.analysis.pipeline import (
    AnalysisDeadlineExceeded,
    AnalysisPipeline,
    StaticAnalysisResult,
    run_static_analysis,
)
from ai_engine.services.input_processor import InputProcessor
from ai_engine.services.llm.generator import GeneratedAnalysis


class EmptyRAG:
    async def retrieve_context(self, session_id, query, top_k=5):
        return []


class FakeGenerator:
    async def generate(self, debug_case, retrieved_context=None):
        return GeneratedAnalysis(answer="Diagnosis")


def make_debug_case(use_user_docs=False):
    request = AnalysisRequest(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        use_user_docs=use_user_docs,
        message="Explain this code",
        code_snippet="def total(values):\n    return sum(values)\n",
        relative_path="app.py",
        language="python",
        hint_level="Level 1",
    )
    return InputProcessor.process(request)


def make_empty_average_case(hint_level="Level 3", include_runtime_error=True):
    request = AnalysisRequest(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        use_user_docs=False,
        message="giải thích rõ",
        code_snippet=(
            "def tinh_trung_binh(danh_sach):\n"
            "    tong = 0\n"
            "    for i in range(1, len(danh_sach)):\n"
            "        tong += danh_sach[i]\n"
            "    return tong / len(danh_sach)\n"
            "\n"
            "diem_so = []\n"
            "print(\"Điểm trung bình:\", tinh_trung_binh(diem_so))"
        ),
        relative_path="main.py",
        language="python",
        hint_level=hint_level,
        parsed_error=(
            {
                "error_category": "RUNTIME",
                "error_type": "ZeroDivisionError",
                "error_message": "division by zero",
                "error_line": 5,
            }
            if include_runtime_error
            else None
        ),
    )
    return InputProcessor.process(request)


def make_known_zero_divisor_case(hint_level="Level 3"):
    request = AnalysisRequest(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        use_user_docs=False,
        message="Giải thích lỗi chia cho 0",
        code_snippet="def chia(a, b):\n    return a / b\n\nprint(chia(10, 0))",
        relative_path="main.py",
        language="python",
        hint_level=hint_level,
        parsed_error={
            "error_category": "RUNTIME",
            "error_type": "ZeroDivisionError",
            "error_message": "division by zero",
            "error_line": 2,
        },
    )
    return InputProcessor.process(request)


def test_static_pipeline_runs_each_analysis_layer():
    result = run_static_analysis(
        "python",
        "def total(values):\n    return sum(values)\n",
        "app.py",
        1,
        [],
    )

    assert result.code_analysis is not None
    assert result.code_analysis.status == "success"
    assert any(item.startswith("Semantic analysis:") for item in result.evidence)
    assert any(item.startswith("Logic analysis:") for item in result.evidence)
    assert any(item.startswith("Business analysis:") for item in result.evidence)
    assert any(item.startswith("external API/library:") for item in result.evidence)


def test_empty_average_hint_uses_fast_vietnamese_response_without_solution():
    pipeline = AnalysisPipeline(EmptyRAG(), FakeGenerator())

    result = asyncio.run(
        pipeline.analyze(
            make_empty_average_case(
                "Level 1",
                include_runtime_error=False,
            )
        )
    )

    assert "rỗng" in result.generated.answer.casefold()
    assert result.generated.suggested_code is None
    assert result.generated.answer != "Diagnosis"


@pytest.mark.parametrize("hint_level", ["Level 2", "Level 3"])
def test_empty_average_explanation_and_solution_use_evidence_based_detail(
    hint_level,
):
    pipeline = AnalysisPipeline(EmptyRAG(), FakeGenerator())

    result = asyncio.run(
        pipeline.analyze(
            make_empty_average_case(hint_level)
        )
    )

    assert "rỗng" in result.generated.answer.casefold()
    if hint_level == "Level 2":
        assert "tổng vẫn bằng 0" in result.generated.answer
        assert "Cách tự kiểm tra" in result.generated.answer
        assert result.generated.suggested_code is None
    else:
        assert "phần tử" in result.generated.answer
        assert "Vì sao hiệu quả" in result.generated.answer
        assert "raise ValueError" in result.generated.suggested_code
        assert "range(len(danh_sach))" in result.generated.suggested_code
        assert "diem_so = []" in result.generated.suggested_code


def test_empty_average_fast_path_does_not_override_another_reported_error():
    case = make_empty_average_case()
    case.parsed_error = case.parsed_error.model_copy(
        update={"error_type": "IndexError"}
    )
    pipeline = AnalysisPipeline(EmptyRAG(), FakeGenerator())

    result = asyncio.run(pipeline.analyze(case))

    assert result.generated.answer == "Diagnosis"


@pytest.mark.parametrize("hint_level", ["Level 2", "Level 3"])
def test_known_zero_divisor_uses_fast_evidence_based_response(hint_level):
    pipeline = AnalysisPipeline(EmptyRAG(), FakeGenerator())

    result = asyncio.run(
        pipeline.analyze(make_known_zero_divisor_case(hint_level))
    )

    assert "dòng 2" in result.generated.answer
    assert "b=0" in result.generated.answer
    if hint_level == "Level 2":
        assert "Diễn tiến giá trị" in result.generated.answer
        assert "Cách tự kiểm tra" in result.generated.answer
        assert result.generated.suggested_code is None
    else:
        assert result.generated.suggested_code is not None
        compiled = compile(result.generated.suggested_code, "main.py", "exec")
        with pytest.raises(ValueError, match="Mẫu số không được bằng 0"):
            exec(compiled, {})
        valid_code = result.generated.suggested_code.replace(
            "chia(10, 0)",
            "chia(10, 2)",
        )
        exec(compile(valid_code, "main.py", "exec"), {})


@pytest.mark.parametrize(
    ("language", "code"),
    [
        ("java", "class Main { void run() {} }"),
        ("cpp", "int main() { return 0; }"),
        ("javascript", "function run() { return true; }"),
    ],
)
def test_static_pipeline_accepts_mvp_languages(language, code):
    result = run_static_analysis(language, code, "main", 1, [])

    assert result.code_analysis is not None
    assert result.code_analysis.language == language
    assert result.code_analysis.status == "success"


def test_pipeline_enforces_one_deadline_for_all_stages(monkeypatch):
    def slow_static_analysis(*args):
        time.sleep(0.05)
        return StaticAnalysisResult(None, [], [])

    monkeypatch.setattr(
        analysis_pipeline_module,
        "ANALYSIS_DEADLINE_SECONDS",
        0.001,
    )
    pipeline = AnalysisPipeline(
        EmptyRAG(),
        FakeGenerator(),
        static_analysis_runner=slow_static_analysis,
    )

    with pytest.raises(AnalysisDeadlineExceeded):
        asyncio.run(pipeline.analyze(make_debug_case()))
