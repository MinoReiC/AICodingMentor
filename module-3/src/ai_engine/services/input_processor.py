from ai_engine.schemas.analysis_request import AnalysisRequest
from ai_engine.schemas.debug_case import CodeContext, DebugCase

SUPPORTED_LANGUAGES = {"python", "java", "cpp", "javascript"}


class InputProcessor:

    @staticmethod
    def process(request: AnalysisRequest) -> DebugCase:
        line_count = max(len(request.code_snippet.splitlines()), 1)

        data = request.model_dump(
            exclude={"message", "code_snippet", "relative_path", "line_offset"}
        )

        return DebugCase(
            **data,
            user_message=request.message,
            code_context=CodeContext(
                content=request.code_snippet,
                relative_path=request.relative_path,
                start_line=request.line_offset,
                end_line=request.line_offset + line_count - 1,
            ),
        )