
import pytest

from ai_engine.services.analysis.external import (
    ExternalApiLibraryAnalyzer,
)


def test_python_imports():
    analyzer = ExternalApiLibraryAnalyzer("python")

    result = analyzer.analyze(
        "import requests\n"
        "import numpy as np\n"
        "from pathlib import Path\n"
        "from .utils import helper\n",
        relative_path="main.py",
    )

    assert len(result.imports) == 4
    assert result.imports[0].module == "requests"
    assert result.imports[1].module == "numpy"
    assert result.imports[1].alias == "np"
    assert result.imports[2].module == "pathlib"
    assert result.imports[2].imported_names == ["Path"]
    assert result.imports[3].module == ".utils"
    assert result.imports[3].is_relative is True

    assert result.dependencies[2].kind == "standard_library"
    assert result.dependencies[3].kind == "local"


def test_java_imports():
    analyzer = ExternalApiLibraryAnalyzer("java")

    result = analyzer.analyze(
        "import java.util.List;\n"
        "import com.example.Api;\n",
        relative_path="Demo.java",
    )

    assert len(result.imports) == 2
    assert result.imports[0].module == "java.util.List"
    assert result.imports[1].module == "com.example.Api"
    assert result.dependencies[0].kind == "standard_library"
    assert result.dependencies[1].kind == "unknown"


def test_cpp_includes():
    analyzer = ExternalApiLibraryAnalyzer("cpp")

    result = analyzer.analyze(
        "#include <iostream>\n"
        "#include <vector>\n"
        '#include "my_api.h"\n',
        relative_path="main.cpp",
    )

    assert len(result.imports) == 3
    assert result.imports[0].module == "iostream"
    assert result.imports[1].module == "vector"
    assert result.imports[2].module == "my_api.h"

    assert result.dependencies[0].kind == "standard_library"
    assert result.dependencies[1].kind == "standard_library"


def test_javascript_import_and_require():
    analyzer = ExternalApiLibraryAnalyzer("javascript")

    result = analyzer.analyze(
        "import axios from 'axios';\n"
        "const fs = require('fs');\n"
        "import helper from './helper.js';\n",
        relative_path="main.js",
    )

    modules = [item.module for item in result.imports]

    assert "axios" in modules
    assert "fs" in modules
    assert "./helper.js" in modules

    dependencies = {
        item.name: item.kind for item in result.dependencies
    }

    assert dependencies["axios"] == "third_party"
    assert dependencies["fs"] == "standard_library"
    assert dependencies["./helper.js"] == "local"


def test_line_offset_and_relative_path():
    analyzer = ExternalApiLibraryAnalyzer("python")

    result = analyzer.analyze(
        "import os\n",
        relative_path="src/main.py",
        line_offset=10,
    )

    location = result.imports[0].location

    assert location.relative_path == "src/main.py"
    assert location.start_line == 10


def test_empty_source():
    analyzer = ExternalApiLibraryAnalyzer("python")

    result = analyzer.analyze("")

    assert result.imports == []
    assert result.dependencies == []


def test_unsupported_language():
    with pytest.raises(ValueError):
        ExternalApiLibraryAnalyzer("ruby")
