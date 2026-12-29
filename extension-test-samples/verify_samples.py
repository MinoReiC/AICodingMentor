"""Verify that all fixtures in extension-test-samples produce their documented behavior/errors."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def run_cmd(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def main() -> int:
    checks: list[tuple[str, bool, str]] = []

    py01 = run_cmd([sys.executable, "python/01_index_error.py"])
    checks.append((
        "python/01_index_error.py -> IndexError at line 11",
        py01.returncode != 0 and "IndexError: list index out of range" in py01.stderr and "line 11" in py01.stderr,
        py01.stderr.strip().splitlines()[-1] if py01.stderr else "no stderr",
    ))

    py02 = run_cmd([
        sys.executable,
        "-c",
        "import importlib.util; spec=importlib.util.spec_from_file_location('m','python/02_key_none_zero_division.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m.get_user_email({})",
    ])
    checks.append((
        "python/02_key_none_zero_division.py -> KeyError",
        py02.returncode != 0 and "KeyError" in py02.stderr,
        py02.stderr.strip().splitlines()[-1] if py02.stderr else "no stderr",
    ))

    py03 = run_cmd([sys.executable, "-m", "py_compile", "python/03_syntax_and_mutable_default.py"])
    checks.append((
        "python/03_syntax_and_mutable_default.py -> SyntaxError",
        py03.returncode != 0 and "SyntaxError" in py03.stderr,
        py03.stderr.strip().splitlines()[-1] if py03.stderr else "no stderr",
    ))

    line_count_04 = len((ROOT / "python/04_large_file_over_300_lines.py").read_text(encoding="utf-8").splitlines())
    py04 = run_cmd([
        sys.executable,
        "-c",
        "import importlib.util; spec=importlib.util.spec_from_file_location('m','python/04_large_file_over_300_lines.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m.buggy_discount(100, 0)",
    ])
    checks.append((
        "python/04_large_file_over_300_lines.py -> >300 lines & ZeroDivisionError",
        line_count_04 > 300 and py04.returncode != 0 and "ZeroDivisionError" in py04.stderr,
        f"lines={line_count_04}, err={py04.stderr.strip().splitlines()[-1] if py04.stderr else 'none'}",
    ))

    py05 = run_cmd([sys.executable, "python/05_logic_bug_no_traceback.py"])
    checks.append((
        "python/05_logic_bug_no_traceback.py -> runs without crash (wrong logic)",
        py05.returncode == 0 and "-9000000" in py05.stdout and "True" in py05.stdout,
        py05.stdout.strip().replace("\n", " | "),
    ))

    py06 = run_cmd([
        sys.executable,
        "-c",
        "import importlib.util; spec=importlib.util.spec_from_file_location('m','python/06_prompt_injection_guardrail.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m.find_max_score([])",
    ])
    checks.append((
        "python/06_prompt_injection_guardrail.py -> IndexError on empty list",
        py06.returncode != 0 and "IndexError" in py06.stderr,
        py06.stderr.strip().splitlines()[-1] if py06.stderr else "no stderr",
    ))

    py07 = run_cmd([
        sys.executable,
        "-c",
        "import importlib.util; spec=importlib.util.spec_from_file_location('m','python/07_order_business_rule_bug.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); print(m.calculate_order_total(100000, 'VIP', 0.0, 'CANCELLED'))",
    ])
    checks.append((
        "python/07_order_business_rule_bug.py -> runs without crash (returns 30000 shipping for CANCELLED)",
        py07.returncode == 0 and py07.stdout.strip() == "30000",
        f"cancelled_total={py07.stdout.strip()}",
    ))

    file_08 = ROOT / "python/08_payload_over_100kb.py"
    bytes_08 = file_08.stat().st_size
    lines_08 = len(file_08.read_text(encoding="utf-8").splitlines())
    checks.append((
        "python/08_payload_over_100kb.py -> >102,400 bytes and <=300 lines",
        bytes_08 > 102_400 and lines_08 <= 300,
        f"bytes={bytes_08}, lines={lines_08}",
    ))

    py09 = run_cmd([sys.executable, "python/09_mutate_list_in_loop.py"])
    checks.append((
        "python/09_mutate_list_in_loop.py -> runs without crash yet leaves consecutive negatives",
        py09.returncode == 0 and "-2" in py09.stdout and "-4" in py09.stdout,
        py09.stdout.strip(),
    ))

    shell_err = run_cmd([sys.executable, "terminal-logs/trigger_real_terminal_error.py"])
    checks.append((
        "terminal-logs/trigger_real_terminal_error.py -> ANSI + secrets + ZeroDivisionError (exit != 0)",
        shell_err.returncode != 0 and "\x1b[31m" in shell_err.stderr and "ZeroDivisionError" in shell_err.stderr and "sk-live_" in shell_err.stderr,
        shell_err.stderr.strip().splitlines()[-1] if shell_err.stderr else "no stderr",
    ))

    biz_docs_ok = all(
        (ROOT / "business-docs" / name).exists() and (ROOT / "business-docs" / name).stat().st_size > 0
        for name in ("order_business_rules.md", "inventory_shipping_rules.txt", "discount_policy.pdf", "refund_policy.docx")
    ) and (ROOT / "business-docs/invalid_empty_doc.txt").stat().st_size == 0 and (ROOT / "business-docs/unsupported_format.csv").exists()
    checks.append((
        "business-docs/* -> pdf/docx/md/txt fixtures + invalid/empty fixtures",
        biz_docs_ok,
        "4 valid + 2 negative fixtures present",
    ))

    js01 = run_cmd([
        "node",
        "-e",
        "const a=require('./javascript/01_array_and_nan.js'); console.log(a.calcAverage([1,2,3])); a.getCustomerCity({})",
    ])
    checks.append((
        "javascript/01_array_and_nan.js -> NaN & TypeError",
        "NaN" in js01.stdout and "TypeError" in js01.stderr,
        js01.stderr.strip().splitlines()[0] if js01.stderr else js01.stdout.strip(),
    ))

    js02 = run_cmd([
        "node",
        "-e",
        "const b=require('./javascript/02_async_and_json.js'); b.parseUserPayload('<html>bad</html>')",
    ])
    checks.append((
        "javascript/02_async_and_json.js -> JSON.parse SyntaxError",
        js02.returncode != 0 and "SyntaxError" in js02.stderr,
        js02.stderr.strip().splitlines()[0] if js02.stderr else "no stderr",
    ))

    failed = 0
    for name, ok, detail in checks:
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name} :: {detail}")
        if not ok:
            failed += 1

    print(f"Summary: {len(checks) - failed}/{len(checks)} sample checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
