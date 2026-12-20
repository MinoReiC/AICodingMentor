
from ai_engine.services.analysis.semantic.write_events.base_write_event_extractor import (
    BaseWriteEventExtractor,
)
from ai_engine.services.analysis.semantic.write_events.python_write_event_extractor import (
    PythonWriteEventExtractor,
)
from ai_engine.services.analysis.semantic.write_events.java_write_event_extractor import (
    JavaWriteEventExtractor,
)
from ai_engine.services.analysis.semantic.write_events.cpp_write_event_extractor import (
    CppWriteEventExtractor,
)
from ai_engine.services.analysis.semantic.write_events.javascript_write_event_extractor import (
    JavaScriptWriteEventExtractor,
)


class WriteEventExtractorFactory:
    """Create a write event extractor for a supported language."""

    EXTRACTORS = {
        "python": PythonWriteEventExtractor,
        "java": JavaWriteEventExtractor,
        "cpp": CppWriteEventExtractor,
        "javascript": JavaScriptWriteEventExtractor,
    }

    @classmethod
    def create(
        cls,
        language: str,
    ) -> BaseWriteEventExtractor:
        normalized = language.strip().lower()

        extractor_class = cls.EXTRACTORS.get(normalized)

        if extractor_class is None:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        return extractor_class()
