
import pytest

from ai_engine.services.analysis.logic.control_structure import (
    ControlStructureType,
)
from ai_engine.services.analysis.logic.control_structure_analyzer import (
    ControlStructureAnalyzer,
)


@pytest.fixture
def analyzer():
    return ControlStructureAnalyzer()


@pytest.mark.parametrize(
    ("language", "source"),
    [
        (
            "python",
            """
if price > 100:
    print("expensive")
else:
    print("cheap")
""",
        ),
        (
            "java",
            """
class Main {
    void test() {
        if (price > 100) {
            System.out.println("expensive");
        } else {
            System.out.println("cheap");
        }
    }
}
""",
        ),
        (
            "cpp",
            """
int main() {
    if (price > 100) {
        return 1;
    } else {
        return 0;
    }
}
""",
        ),
        (
            "javascript",
            """
if (price > 100) {
    console.log("expensive");
} else {
    console.log("cheap");
}
""",
        ),
    ],
)
def test_detect_if_else(analyzer, language, source):
    result = analyzer.analyze(source, language)

    assert result.if_count == 1
    assert result.else_count == 1
    assert result.structure_count == 2


def test_detect_python_elif(analyzer):
    source = """
if score >= 90:
    print("A")
elif score >= 80:
    print("B")
else:
    print("C")
"""

    result = analyzer.analyze(source, "python")

    assert result.if_count == 1
    assert result.elif_count == 1
    assert result.else_count == 1


def test_extract_condition(analyzer):
    source = """
if price > 100:
    print("expensive")
"""

    result = analyzer.analyze(source, "python")

    assert result.structure_count == 1

    structure = result.structures[0]

    assert structure.structure_type == ControlStructureType.IF
    assert structure.condition == "price > 100"


def test_detect_nested_if(analyzer):
    source = """
if price > 100:
    if quantity > 10:
        print("discount")
"""

    result = analyzer.analyze(source, "python")

    assert result.if_count == 2

    outer = result.structures[0]
    inner = result.structures[1]

    assert inner.parent_id == outer.structure_id


def test_nested_if_inside_else_is_not_elif(analyzer):
    source = """
if price > 100:
    print("expensive")
else:
    if quantity > 10:
        print("discount")
"""

    result = analyzer.analyze(source, "python")

    assert result.if_count == 2
    assert result.else_count == 1
    assert result.elif_count == 0


def test_line_offset(analyzer):
    source = """
if price > 100:
    print("expensive")
"""

    result = analyzer.analyze(
        source=source,
        language="python",
        line_offset=10,
    )

    structure = result.structures[0]

    assert structure.location.start_line == 11


def test_relative_path(analyzer):
    result = analyzer.analyze(
        source="if price > 100:\n    pass",
        language="python",
        relative_path="src/main.py",
    )

    assert result.structures[0].location.relative_path == "src/main.py"


def test_empty_source(analyzer):
    result = analyzer.analyze("", "python")

    assert result.structure_count == 0


def test_unsupported_language(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze(
            source="if True: pass",
            language="ruby",
        )


def test_invalid_line_offset(analyzer):
    with pytest.raises(ValueError):
        analyzer.analyze(
            source="if True: pass",
            language="python",
            line_offset=0,
        )


@pytest.mark.parametrize(
    ("language", "source"),
    [
        (
            "java",
            """
class Main {
    void test(int value) {
        switch (value) {
            case 1:
                break;
            case 2:
                break;
            default:
                break;
        }
    }
}
""",
        ),
        (
            "cpp",
            """
int main() {
    int value = 1;

    switch (value) {
        case 1:
            break;
        case 2:
            break;
        default:
            break;
    }
}
""",
        ),
        (
            "javascript",
            """
function test(value) {
    switch (value) {
        case 1:
            break;
        case 2:
            break;
        default:
            break;
    }
}
""",
        ),
    ],
)
def test_detect_switch_case(analyzer, language, source):
    result = analyzer.analyze(source, language)

    assert result.switch_count == 1
    assert result.case_count >= 2
    assert result.structure_count >= 3


def test_extract_switch_condition(analyzer):
    source = """
function test(value) {
    switch (value) {
        case 1:
            break;
    }
}
"""

    result = analyzer.analyze(source, "javascript")

    switch_structure = next(
        structure
        for structure in result.structures
        if structure.structure_type == ControlStructureType.SWITCH
    )

    assert switch_structure.condition == "value"


def test_nested_switch(analyzer):
    source = """
function test(value, option) {
    switch (value) {
        case 1:
            switch (option) {
                case 2:
                    break;
            }
            break;
    }
}
"""

    result = analyzer.analyze(source, "javascript")

    switches = [
        structure
        for structure in result.structures
        if structure.structure_type == ControlStructureType.SWITCH
    ]

    assert len(switches) == 2
    parent = next(
        structure
        for structure in result.structures
        if structure.structure_id == switches[1].parent_id
    )

    assert parent.structure_type == ControlStructureType.CASE


def test_detect_python_deeply_nested_if(analyzer):
    source = """
if a > 0:
    if b > 0:
        if c > 0:
            print("positive")
"""

    result = analyzer.analyze(source, "python")

    assert result.if_count == 3

    structures = [
        item for item in result.structures
        if item.structure_type == ControlStructureType.IF
    ]

    assert structures[1].parent_id == structures[0].structure_id
    assert structures[2].parent_id == structures[1].structure_id


def test_detect_multiple_switch_statements(analyzer):
    source = """
function test(a, b) {
    switch (a) {
        case 1:
            break;
    }

    switch (b) {
        case 2:
            break;
    }
}
"""

    result = analyzer.analyze(source, "javascript")

    assert result.switch_count == 2


def test_detect_default_branch(analyzer):
    cases = [
        (
            "java",
            """
class Main {
    void test(int value) {
        switch (value) {
            case 1:
                break;
            case 2:
                break;
            default:
                break;
        }
    }
}
""",
        ),
        (
            "cpp",
            """
int main() {
    int value = 1;

    switch (value) {
        case 1:
            break;
        case 2:
            break;
        default:
            break;
    }
}
""",
        ),
        (
            "javascript",
            """
function test(value) {
    switch (value) {
        case 1:
            break;
        case 2:
            break;
        default:
            break;
    }
}
""",
        ),
    ]

    for language, source in cases:
        result = analyzer.analyze(source, language)

        assert result.switch_count == 1
        assert result.case_count >= 3, (
            f"Default branch was not recognized in {language}"
        )


def test_control_structure_ids_are_unique(analyzer):
    source = """
if a:
    if b:
        pass
else:
    pass
"""

    result = analyzer.analyze(source, "python")

    ids = [
        item.structure_id
        for item in result.structures
    ]

    assert len(ids) == len(set(ids))


def test_control_structure_locations(analyzer):
    source = """if price > 100:
    print("expensive")
else:
    print("cheap")
"""

    result = analyzer.analyze(source, "python")

    if_structure = next(
        item for item in result.structures
        if item.structure_type == ControlStructureType.IF
    )

    else_structure = next(
        item for item in result.structures
        if item.structure_type == ControlStructureType.ELSE
    )

    assert if_structure.location.start_line == 1
    assert if_structure.location.start_column == 0

    assert else_structure.location.start_line == 3
    assert else_structure.location.start_column == 0


def test_analyze_source_with_multiple_if_else(analyzer):
    source = """
if a:
    pass
else:
    pass

if b:
    pass
else:
    pass
"""

    result = analyzer.analyze(source, "python")

    assert result.if_count == 2
    assert result.else_count == 2
