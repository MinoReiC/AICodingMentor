
import pytest

from ai_engine.services.analysis.external import FileIOAnalyzer


def test_python_file_io():
    analyzer = FileIOAnalyzer("python")

    result = analyzer.analyze(
        'with open("data.txt", "r") as f:\n'
        "    data = f.read()\n"
        'with open("out.txt", "w") as out:\n'
        "    out.write(data)\n",
        relative_path="main.py",
    )

    assert len(result.operations) == 4

    assert [item.operation for item in result.operations] == [
        "open_read",
        "read",
        "open_write",
        "write",
    ]

    assert result.operations[0].path == "data.txt"
    assert result.operations[0].mode == "r"
    assert result.operations[2].path == "out.txt"
    assert result.operations[2].mode == "w"
    assert result.operations[0].location.relative_path == "main.py"


def test_java_file_io():
    analyzer = FileIOAnalyzer("java")

    result = analyzer.analyze(
        """
class Demo {
    void test() throws Exception {
        FileInputStream in = new FileInputStream("data.txt");
        FileOutputStream out = new FileOutputStream("out.txt");
        in.read();
        out.write(1);
        in.close();
    }
}
""",
        relative_path="Demo.java",
    )

    operations = [item.operation for item in result.operations]

    assert "open_read" in operations
    assert "open_write" in operations
    assert "read" in operations
    assert "write" in operations
    assert "close" in operations

    paths = [item.path for item in result.operations]
    assert "data.txt" in paths
    assert "out.txt" in paths


def test_cpp_file_io():
    analyzer = FileIOAnalyzer("cpp")

    result = analyzer.analyze(
        """
#include <fstream>
#include <cstdio>
void test() {
    std::ifstream in("data.txt");
    std::ofstream out("out.txt");
    FILE* f = fopen("data.txt", "r");
    fclose(f);
}
""",
        relative_path="main.cpp",
    )

    operations = [item.operation for item in result.operations]

    assert "open_read" in operations
    assert "open_write" in operations
    assert "close" in operations

    apis = [item.api for item in result.operations]
    assert "ifstream" in apis
    assert "ofstream" in apis
    assert "fopen" in apis
    assert "fclose" in apis


def test_javascript_file_io():
    analyzer = FileIOAnalyzer("javascript")

    result = analyzer.analyze(
        """
const fs = require("fs");
const data = fs.readFileSync("data.txt", "utf8");
fs.writeFileSync("out.txt", data);
""",
        relative_path="main.js",
    )

    assert len(result.operations) == 2

    assert result.operations[0].operation == "read"
    assert result.operations[0].api == "readFileSync"
    assert result.operations[0].path == "data.txt"

    assert result.operations[1].operation == "write"
    assert result.operations[1].api == "writeFileSync"
    assert result.operations[1].path == "out.txt"


def test_line_offset():
    analyzer = FileIOAnalyzer("python")

    result = analyzer.analyze(
        'open("data.txt", "r")\n',
        relative_path="src/main.py",
        line_offset=20,
    )

    assert len(result.operations) == 1
    assert result.operations[0].location.start_line == 20
    assert result.operations[0].location.relative_path == "src/main.py"


def test_empty_source():
    analyzer = FileIOAnalyzer("python")

    result = analyzer.analyze("")

    assert result.operations == []
    assert result.has_file_io is False


def test_unsupported_language():
    with pytest.raises(ValueError):
        FileIOAnalyzer("ruby")


def test_invalid_line_offset():
    analyzer = FileIOAnalyzer("python")

    with pytest.raises(ValueError):
        analyzer.analyze("open('data.txt')", line_offset=0)
