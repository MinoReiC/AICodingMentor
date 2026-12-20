
import pytest

from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol
from ai_engine.services.analysis.semantic.duplicate_declaration_detector import (
    DuplicateDeclarationDetector,
)


@pytest.fixture
def detector():
    return DuplicateDeclarationDetector()


def make_location(line):
    return CodeLocation(
        start_line=line,
        start_column=0,
        end_line=line,
        end_column=10,
    )


def make_symbol(
    name,
    kind,
    line,
    qualified_name=None,
    parent_symbol=None,
    signature=None,
):
    return CodeSymbol(
        name=name,
        kind=kind,
        qualified_name=qualified_name or name,
        parent_symbol=parent_symbol,
        signature=signature,
        location=make_location(line),
    )


def test_detect_duplicate_function(detector):
    symbols = [
        make_symbol("calculate", "function", 1),
        make_symbol("calculate", "function", 5),
    ]

    result = detector.detect(symbols, "python")

    assert len(result) == 1
    assert result[0].code == "duplicate-declaration"
    assert result[0].location.start_line == 5


def test_different_scopes_are_not_duplicates(detector):
    symbols = [
        make_symbol(
            "calculate",
            "function",
            1,
            parent_symbol="Calculator",
        ),
        make_symbol(
            "calculate",
            "function",
            5,
            parent_symbol="OtherCalculator",
        ),
    ]

    result = detector.detect(symbols, "python")

    assert result == []


def test_detect_duplicate_class(detector):
    symbols = [
        make_symbol("User", "class", 1),
        make_symbol("User", "class", 10),
    ]

    result = detector.detect(symbols, "python")

    assert len(result) == 1
    assert result[0].severity == "error"


def test_java_method_overloading_is_allowed(detector):
    symbols = [
        make_symbol(
            "calculate",
            "method",
            1,
            parent_symbol="Calculator",
            signature="calculate(int)",
        ),
        make_symbol(
            "calculate",
            "method",
            5,
            parent_symbol="Calculator",
            signature="calculate(String)",
        ),
    ]

    result = detector.detect(symbols, "java")

    assert result == []


def test_java_duplicate_method_signature(detector):
    symbols = [
        make_symbol(
            "calculate",
            "method",
            1,
            parent_symbol="Calculator",
            signature="calculate(int)",
        ),
        make_symbol(
            "calculate",
            "method",
            5,
            parent_symbol="Calculator",
            signature="calculate(int)",
        ),
    ]

    result = detector.detect(symbols, "java")

    assert len(result) == 1


def test_cpp_method_overloading_is_allowed(detector):
    symbols = [
        make_symbol(
            "calculate",
            "method",
            1,
            parent_symbol="Calculator",
            signature="calculate(int)",
        ),
        make_symbol(
            "calculate",
            "method",
            5,
            parent_symbol="Calculator",
            signature="calculate(double)",
        ),
    ]

    result = detector.detect(symbols, "cpp")

    assert result == []


def test_duplicate_parameter(detector):
    symbols = [
        make_symbol(
            "value",
            "parameter",
            1,
            parent_symbol="calculate",
        ),
        make_symbol(
            "value",
            "parameter",
            1,
            parent_symbol="calculate",
        ),
    ]

    result = detector.detect(symbols, "python")

    assert len(result) == 1


def test_different_names_are_not_duplicates(detector):
    symbols = [
        make_symbol("calculate", "function", 1),
        make_symbol("process", "function", 5),
    ]

    result = detector.detect(symbols, "python")

    assert result == []


def test_variable_reassignment_is_not_reported(detector):
    symbols = [
        make_symbol("total", "variable", 1),
        make_symbol("total", "variable", 5),
    ]

    result = detector.detect(symbols, "python")

    assert result == []
