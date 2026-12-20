
import pytest

from ai_engine.services.analysis.external.environment_config_analyzer import (
    EnvironmentConfigAnalyzer,
)


@pytest.mark.parametrize(
    ("language", "code", "expected"),
    [
        (
            "python",
            """
import os

value = os.getenv("API_KEY")
host = os.environ["DB_HOST"]
port = os.environ.get("PORT")
""",
            [
                ("environment_variable", "API_KEY"),
                ("environment_variable", "DB_HOST"),
                ("environment_variable", "PORT"),
            ],
        ),
        (
            "java",
            """
class Demo {
    void test() {
        String value = System.getenv("API_KEY");
        String home = System.getProperty("user.home");
    }
}
""",
            [
                ("environment_variable", "API_KEY"),
                ("system_property", "user.home"),
            ],
        ),
        (
            "cpp",
            """
#include <cstdlib>

void test() {
    const char* value = std::getenv("API_KEY");
}
""",
            [
                ("environment_variable", "API_KEY"),
            ],
        ),
        (
            "javascript",
            """
const value = process.env.API_KEY;
const port = process.env["PORT"];
""",
            [
                ("environment_variable", "API_KEY"),
                ("environment_variable", "PORT"),
            ],
        ),
    ],
)
def test_detect_environment_config(language, code, expected):
    result = EnvironmentConfigAnalyzer(language).analyze(code)

    actual = [
        (reference.kind, reference.name)
        for reference in result.references
    ]

    assert actual == expected
    assert result.has_environment_config


def test_detect_python_dotenv():
    code = """
from dotenv import load_dotenv

load_dotenv()
"""

    result = EnvironmentConfigAnalyzer("python").analyze(code)

    assert any(
        reference.kind == "configuration"
        and reference.name == ".env"
        for reference in result.references
    )


def test_detect_javascript_dotenv():
    code = """
require("dotenv").config();
"""

    result = EnvironmentConfigAnalyzer("javascript").analyze(code)

    assert any(
        reference.kind == "configuration"
        and reference.name == ".env"
        for reference in result.references
    )


def test_no_environment_config():
    result = EnvironmentConfigAnalyzer("python").analyze(
        """
def add(a, b):
    return a + b
"""
    )

    assert result.references == []
    assert not result.has_environment_config


def test_location_and_relative_path():
    result = EnvironmentConfigAnalyzer("python").analyze(
        'value = os.getenv("API_KEY")',
        relative_path="config.py",
        line_offset=5,
    )

    reference = result.references[0]

    assert reference.name == "API_KEY"
    assert reference.location.relative_path == "config.py"
    assert reference.location.start_line == 5


def test_unsupported_language():
    with pytest.raises(ValueError):
        EnvironmentConfigAnalyzer("go")
