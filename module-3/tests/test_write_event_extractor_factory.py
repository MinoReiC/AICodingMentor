
import pytest

from ai_engine.services.analysis.semantic.write_events import (
    PythonWriteEventExtractor,
    JavaWriteEventExtractor,
    CppWriteEventExtractor,
    JavaScriptWriteEventExtractor,
    WriteEventExtractorFactory,
)


@pytest.mark.parametrize(
    ("language", "expected_class"),
    [
        ("python", PythonWriteEventExtractor),
        ("java", JavaWriteEventExtractor),
        ("cpp", CppWriteEventExtractor),
        ("javascript", JavaScriptWriteEventExtractor),
        ("PYTHON", PythonWriteEventExtractor),
        ("Java", JavaWriteEventExtractor),
    ],
)
def test_create_extractor(language, expected_class):
    extractor = WriteEventExtractorFactory.create(language)

    assert isinstance(extractor, expected_class)


def test_unsupported_language():
    with pytest.raises(ValueError):
        WriteEventExtractorFactory.create("ruby")


def test_empty_language():
    with pytest.raises(ValueError):
        WriteEventExtractorFactory.create("")

