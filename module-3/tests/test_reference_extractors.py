
import pytest

from ai_engine.services.analysis.semantic.references import (
    ReferenceExtractorFactory,
)


@pytest.mark.parametrize(
    "language,source,expected",
    [
        (
            "python",
            """
price = 100
quantity = 5
total = price * quantity
print(total)
""",
            {"price", "quantity", "print", "total"},
        ),
        (
            "java",
            """
class Calculator {
    int price = 10;

    int calculate() {
        int result = price + unknownValue;
        return result;
    }
}
""",
            {"price", "unknownValue", "result"},
        ),
        (
            "cpp",
            """
int price = 10;

int calculate() {
    int result = price + unknownValue;
    return result;
}
""",
            {"price", "unknownValue", "result"},
        ),
        (
            "javascript",
            """
const price = 10;
function calculate() {
    const result = price + unknownValue;
    return result;
}
""",
            {"price", "unknownValue", "result"},
        ),
    ],
)
def test_extract_references(language, source, expected):
    extractor = ReferenceExtractorFactory.create(language)

    references = extractor.extract(
        source,
        relative_path="main." + {
            "python": "py",
            "java": "java",
            "cpp": "cpp",
            "javascript": "js",
        }[language],
    )

    actual = {reference.name for reference in references}

    assert expected.issubset(actual)


@pytest.mark.parametrize(
    "language",
    ["python", "java", "cpp", "javascript"],
)
def test_extractor_returns_symbol_references(language):
    extractor = ReferenceExtractorFactory.create(language)

    references = extractor.extract("")

    assert isinstance(references, list)


def test_reference_contains_location():
    extractor = ReferenceExtractorFactory.create("python")

    references = extractor.extract(
        "value = unknown",
        relative_path="main.py",
        line_offset=5,
    )

    unknown = next(
        reference
        for reference in references
        if reference.name == "unknown"
    )

    assert unknown.location is not None
    assert unknown.location.relative_path == "main.py"
    assert unknown.location.start_line == 5


def test_factory_normalizes_language_name():
    extractor = ReferenceExtractorFactory.create(" Python ")

    assert extractor.language == "python"


def test_factory_rejects_unsupported_language():
    with pytest.raises(ValueError):
        ReferenceExtractorFactory.create("ruby")


def test_invalid_line_offset():
    extractor = ReferenceExtractorFactory.create("python")

    with pytest.raises(ValueError):
        extractor.extract("value = 1", line_offset=0)
