import asyncio
from pathlib import Path
from uuid import uuid4

import pytest

from ai_engine.schemas.analysis_request import HintLevel
from ai_engine.schemas.debug_case import CodeContext, DebugCase
from ai_engine.services.analysis.pipeline import (
    AnalysisPipeline,
    StaticAnalysisResult,
)
from ai_engine.services.llm.generator import GeneratedAnalysis


SOURCE = (
    Path(__file__).resolve().parents[2]
    / "examples"
    / "single_file_error_cases"
    / "case_01.py"
).read_text(encoding="utf-8")

SYNTAX_DIAGNOSTIC = {
    "message": "Expected ':'",
    "severity": "Error",
    "file": "case_01.py",
    "start_line": 5,
    "start_column": 23,
    "end_line": 5,
    "end_column": 23,
    "code": "reportSyntaxError",
    "source": "Pylance",
}


def build_case(
    hint_level: HintLevel,
    diagnostics: list[dict] | None = None,
    content: str = SOURCE,
) -> DebugCase:
    return DebugCase(
        request_id=uuid4(),
        session_id=uuid4(),
        user_id="test-user",
        use_user_docs=True,
        hint_level=hint_level,
        language="python",
        user_message="Tìm lỗi cú pháp trong file hiện tại.",
        code_context=CodeContext(
            content=content,
            relative_path="case_01.py",
            start_line=1,
            end_line=len(content.splitlines()),
        ),
        raw_diagnostics=diagnostics or [],
    )


class CountingRag:
    def __init__(self):
        self.calls = 0

    async def retrieve_context(self, **_kwargs):
        self.calls += 1
        return []


class CountingGenerator:
    def __init__(self):
        self.calls = 0

    async def generate(self, **_kwargs):
        self.calls += 1
        return GeneratedAnalysis(
            answer="Fallback analysis was used.",
            confidence=0.5,
        )


def test_level_1_pylance_syntax_error_uses_fast_validated_hint():
    rag = CountingRag()
    generator = CountingGenerator()

    def unexpected_static_analysis(*_args):
        raise AssertionError("Fast syntax hint should skip full static analysis.")

    pipeline = AnalysisPipeline(
        rag,
        generator,
        static_analysis_runner=unexpected_static_analysis,
    )

    result = asyncio.run(
        pipeline.analyze(
            build_case("Level 1", [SYNTAX_DIAGNOSTIC])
        )
    )

    assert rag.calls == 0
    assert generator.calls == 0
    assert result.findings[0].category == "SYNTAX"
    assert result.findings[0].finding_status == "CONFIRMED"
    assert "Syntax Error (Pylance)" in result.generated.answer
    assert "Dòng 5, câu lệnh if score &gt;= 60." in result.generated.answer
    assert "dấu hai chấm" in result.generated.answer
    assert "không phải lỗi luồng xử lý dữ liệu" not in result.generated.answer
    assert "Kiểm tra lại dòng 5" in result.generated.answer
    assert "xác nhận Pylance không còn báo lỗi" in result.generated.answer
    assert "1. Vị trí cần chú ý" in result.generated.answer
    assert "2. Gợi ý từ AI" in result.generated.answer
    assert "3. Câu hỏi định hướng" in result.generated.answer
    assert "4. Việc bạn nên thử" in result.generated.answer


def test_missing_colon_hint_does_not_assume_an_if_statement():
    source = "def greet(name)\n    return name\n"
    diagnostic = {
        **SYNTAX_DIAGNOSTIC,
        "message": "Expected ':'",
        "start_line": 1,
        "end_line": 1,
    }
    pipeline = AnalysisPipeline(
        CountingRag(),
        CountingGenerator(),
        static_analysis_runner=lambda *_args: pytest.fail(
            "Fast syntax hint should skip full static analysis."
        ),
    )

    result = asyncio.run(
        pipeline.analyze(build_case("Level 1", [diagnostic], source))
    )

    assert "dấu hai chấm" in result.generated.answer
    assert "Dòng 1, câu lệnh def greet\\(name\\)." in result.generated.answer
    assert "tiêu đề điều kiện" not in result.generated.answer


@pytest.mark.parametrize(
    ("hint_level", "diagnostics"),
    [
        ("Level 1", []),
        ("Level 2", [SYNTAX_DIAGNOSTIC]),
    ],
)
def test_uncertain_or_non_level_1_syntax_uses_full_analysis(
    hint_level: HintLevel,
    diagnostics: list[dict],
):
    rag = CountingRag()
    generator = CountingGenerator()
    static_analysis_calls = 0

    def static_analysis(*_args):
        nonlocal static_analysis_calls
        static_analysis_calls += 1
        return StaticAnalysisResult(
            code_analysis=None,
            evidence=[],
            limitations=[],
        )

    pipeline = AnalysisPipeline(
        rag,
        generator,
        static_analysis_runner=static_analysis,
    )

    result = asyncio.run(
        pipeline.analyze(build_case(hint_level, diagnostics))
    )

    assert static_analysis_calls > 0
    assert generator.calls == 1
    assert result.generated.answer == "Fallback analysis was used."
