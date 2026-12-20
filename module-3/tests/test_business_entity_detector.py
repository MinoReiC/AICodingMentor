
import pytest

from ai_engine.services.analysis.business.business_entity_detector import (
    BusinessEntityDetector,
)


@pytest.mark.parametrize(
    "language,code",
    [
        (
            "python",
            """
class Customer:
    def __init__(self, name, email):
        self.name = name
        self.email = email

    def validate(self):
        pass

    def calculate_total(self):
        pass
""",
        ),
        (
            "java",
            """
class Customer {
    private String name;
    private String email;

    public void validate() {}

    public double calculateTotal() {
        return 0;
    }
}
""",
        ),
        (
            "cpp",
            """
class Customer {
public:
    std::string name;
    std::string email;

    void validate() {}

    double calculate_total() {
        return 0;
    }
};
""",
        ),
        (
            "javascript",
            """
class Customer {
    name;
    email;

    validate() {}

    calculateTotal() {}
}
""",
        ),
    ],
)
def test_detect_customer_entity(language, code):
    detector = BusinessEntityDetector(language)

    result = detector.analyze(code)

    assert result.language == language
    assert result.has_entities
    assert result.total_entities >= 1

    entity = result.entities[0]

    assert entity.name == "Customer"
    assert entity.kind == "domain_entity"
    assert entity.confidence > 0
    assert entity.location.start_line >= 1


def test_extract_python_business_attributes_and_behaviors():
    code = """
class Order:
    def __init__(self, total, status):
        self.total = total
        self.status = status

    def validate(self):
        pass

    def calculate_total(self):
        pass
"""

    detector = BusinessEntityDetector("python")
    result = detector.analyze(code)

    assert result.has_entities

    entity = result.entities[0]

    attribute_names = {
        item.name for item in entity.attributes
    }

    behavior_names = {
        item.name for item in entity.behaviors
    }

    assert "total" in attribute_names
    assert "status" in attribute_names
    assert "validate" in behavior_names
    assert "calculate_total" in behavior_names


@pytest.mark.parametrize(
    "language,code",
    [
        (
            "python",
            """
class DatabaseConnection:
    def connect(self):
        pass
""",
        ),
        (
            "java",
            """
class HttpClient {
    public void connect() {}
}
""",
        ),
        (
            "cpp",
            """
class Logger {
public:
    void write() {}
};
""",
        ),
        (
            "javascript",
            """
class DatabaseConnection {
    connect() {}
}
""",
        ),
    ],
)
def test_ignore_technical_classes(language, code):
    detector = BusinessEntityDetector(language)

    result = detector.analyze(code)

    assert not result.has_entities


def test_ignore_class_without_business_evidence():
    code = """
class Processor:
    def execute(self):
        pass
"""

    detector = BusinessEntityDetector("python")
    result = detector.analyze(code)

    assert not result.has_entities


def test_detect_entity_using_business_attributes_and_behaviors():
    code = """
class Record:
    name = ""
    status = ""

    def validate(self):
        pass
"""

    detector = BusinessEntityDetector("python")
    result = detector.analyze(code)

    assert result.has_entities

    entity = result.entities[0]

    assert entity.name == "Record"

    categories = {
        evidence.category
        for evidence in entity.evidence
    }

    assert "business_attribute" in categories
    assert "business_behavior" in categories


def test_relative_path_and_line_offset():
    code = """
class Customer:
    name = ""
    email = ""

    def validate(self):
        pass
"""

    detector = BusinessEntityDetector("python")

    result = detector.analyze(
        code,
        relative_path="models/customer.py",
        line_offset=10,
    )

    assert result.has_entities

    entity = result.entities[0]

    assert entity.location.relative_path == "models/customer.py"
    assert entity.location.start_line >= 10


def test_empty_source_code():
    detector = BusinessEntityDetector("python")

    result = detector.analyze("")

    assert not result.has_entities
    assert "Empty source code." in result.analysis_limitations


def test_unsupported_language():
    with pytest.raises(ValueError):
        BusinessEntityDetector("ruby")


def test_invalid_line_offset():
    detector = BusinessEntityDetector("python")

    with pytest.raises(ValueError):
        detector.analyze(
            "class Customer:\n    pass",
            line_offset=0,
        )
