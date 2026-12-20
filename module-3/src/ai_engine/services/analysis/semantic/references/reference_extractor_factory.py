
from ai_engine.services.analysis.semantic.references.base_reference_extractor import (
    BaseReferenceExtractor,
)
from ai_engine.services.analysis.semantic.references.python_reference_extractor import (
    PythonReferenceExtractor,
)
from ai_engine.services.analysis.semantic.references.java_reference_extractor import (
    JavaReferenceExtractor,
)
from ai_engine.services.analysis.semantic.references.cpp_reference_extractor import (
    CppReferenceExtractor,
)
from ai_engine.services.analysis.semantic.references.javascript_reference_extractor import (
    JavaScriptReferenceExtractor,
)


class ReferenceExtractorFactory:
    """Create the correct reference extractor for a language."""

    EXTRACTORS = {
        "python": PythonReferenceExtractor,
        "java": JavaReferenceExtractor,
        "cpp": CppReferenceExtractor,
        "javascript": JavaScriptReferenceExtractor,
    }

    @classmethod
    def create(cls, language: str) -> BaseReferenceExtractor:
        normalized = language.strip().lower()

        extractor_class = cls.EXTRACTORS.get(normalized)

        if extractor_class is None:
            raise ValueError(
                f"Unsupported language: {language}"
            )

        return extractor_class()
