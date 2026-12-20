from ai_engine.services.analysis.python_analyzer import analyze_code


def codes(result):
    return [
        (d.code, d.location.start_line if d.location else None)
        for d in result.diagnostics
    ]


def test_off_by_one_and_offset():
    code = (
        "def sum_elements(arr):\n"
        "    total = 0\n"
        "    for i in range(len(arr) + 1):\n"
        "        total += arr[i]\n"
        "    return total\n"
    )
    r = analyze_code("python", code, "app.py", line_offset=20)
    assert r.status == "success"
    assert ("off-by-one-range", 23) in codes(r)  # dòng 4 của đoạn + 20 - 1
    assert any(s.name == "sum_elements" and s.kind == "function" for s in r.symbols)


def test_legit_one_based_loop_not_flagged():
    code = "def f(xs):\n    for i in range(1, len(xs) + 1):\n        print(xs[i - 1])\n"
    assert not codes(analyze_code("python", code))


def test_mutable_default_swallow_unreachable_missing_return():
    code = (
        "def add(x, items=[]):\n"
        "    try:\n"
        "        items.append(x)\n"
        "    except:\n"
        "        pass\n"
        "    return items\n"
        "    print('never')\n"
        "\n"
        "def find(xs, t):\n"
        "    for x in xs:\n"
        "        if x == t:\n"
        "            return x\n"
    )
    got = {c for c, _ in codes(analyze_code("python", code))}
    assert {
        "mutable-default-arg",
        "swallowed-exception",
        "unreachable-code",
        "missing-return-path",
    } <= got


def test_indented_fragment_is_dedented():
    code = "    def m(self):\n        return 1\n"
    assert analyze_code("python", code).status == "success"


def test_syntax_error():
    r = analyze_code("python", "def f(:\n    pass\n", line_offset=10)
    assert r.status == "partial"
    assert r.diagnostics[0].code == "syntax-error"
    assert r.diagnostics[0].source == "parser"
    assert r.diagnostics[0].location.start_line == 10


def test_symbols_imports_and_unsupported():
    code = "import os\nfrom . import util\nclass A:\n    def m(self, x):\n        y = x\n        return y\n"
    r = analyze_code("python", code)
    kinds = {(s.name, s.kind) for s in r.symbols}
    assert ("A", "class") in kinds
    assert ("m", "method") in kinds
    assert ("x", "parameter") in kinds
    assert ("y", "variable") in kinds
    assert [i.module for i in r.imports] == ["os", "."]
    assert analyze_code("java", "class A {}").status == "unsupported"
    assert analyze_code("plaintext", "x") is None
    assert analyze_code("python", "   \n").status == "failed"


def test_clean_code_has_no_findings():
    assert not analyze_code("python", "def add(a, b):\n    return a + b\n").diagnostics