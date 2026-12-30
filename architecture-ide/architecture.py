"""Read the CodeGraphContext index and derive file-level architecture findings."""

from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
import posixpath
from pathlib import Path, PurePosixPath

import kuzu


SCRIPT_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")


def query_rows(connection, query):
    result = connection.execute(query)
    try:
        while result.has_next():
            yield result.get_next()
    finally:
        result.close()


def extract_graph(db_path: Path, source: Path) -> tuple[list[str], list[dict]]:
    def relative(path):
        if not path:
            return None
        try:
            return Path(path).relative_to(source).as_posix()
        except ValueError:
            return None

    def add(source_path, target_path, kind, line, symbol):
        if not source_path or target_path not in files or source_path not in files or target_path == source_path:
            return
        evidence = edges.setdefault((source_path, target_path, kind), [])
        row = {"line": line, "symbol": symbol or ""}
        if len(evidence) < 6 and row not in evidence:
            evidence.append(row)

    edges = {}
    database = kuzu.Database(db_path, read_only=True)
    try:
        connection = kuzu.Connection(database)
        try:
            files = {relative(row[0]) for row in query_rows(connection, "MATCH (f:File) RETURN f.path")}
            files.discard(None)
            imports = "MATCH (f:File)-[r:IMPORTS]->(m:Module) RETURN f.path,m.path,m.name,r.full_import_name,r.line_number"
            for origin, destination, name, full, line in query_rows(connection, imports):
                origin = relative(origin)
                target = relative(destination) or resolve_import(origin, name, full, files)
                add(origin, target, "imports", line, full or name)
            calls = "MATCH (a)-[r:CALLS]->(b) RETURN a.path,b.path,r.line_number,r.full_call_name"
            for origin, destination, line, name in query_rows(connection, calls):
                add(relative(origin), relative(destination), "calls", line, name)
        finally:
            connection.close()
    finally:
        database.close()

    return sorted(files), [
        {"source": start, "target": end, "kind": kind, "evidence": evidence}
        for (start, end, kind), evidence in sorted(edges.items())
    ]


def resolve_import(origin: str | None, name: str | None, full: str | None, files: set[str]) -> str | None:
    if not origin or not (name or full):
        return None

    suffix = PurePosixPath(origin).suffix
    if suffix in SCRIPT_SUFFIXES:
        module = full or name
        if not module.startswith(("./", "../")):
            return None
        # Normalise relative imports against the importing file inside the index.
        base = posixpath.normpath(posixpath.join(posixpath.dirname(origin), module))
        candidates = [base, *(base + ext for ext in SCRIPT_SUFFIXES)]
        if base.endswith((".js", ".mjs", ".cjs")):
            candidates.extend(str(PurePosixPath(base).with_suffix(ext)) for ext in (".ts", ".tsx", ".mts", ".cts"))
        candidates.extend(base + "/index" + ext for ext in SCRIPT_SUFFIXES)
        return next((path for path in candidates if path in files), None)

    if suffix not in {".py", ".pyi"}:
        return None

    for module in dict.fromkeys(value for value in (full, name) if value):
        relative_depth = len(module) - len(module.lstrip("."))
        parts = module.lstrip(".").split(".") if module.lstrip(".") else []
        roots = [PurePosixPath("."), PurePosixPath("src")]
        if relative_depth:
            folders = PurePosixPath(origin).parent.parts
            if relative_depth - 1 > len(folders):
                continue
            roots = [PurePosixPath(*folders[:len(folders) - relative_depth + 1])]
        for depth in range(len(parts), -1 if relative_depth else 0, -1):
            bases = [root.joinpath(*parts[:depth]) for root in roots]
            matches = {
                candidate.as_posix()
                for base in bases
                for candidate in (base / "__init__.py", PurePosixPath(base.as_posix() + ".py"))
                if candidate.as_posix() in files and candidate.as_posix() != origin
            }
            if len(matches) == 1:
                return matches.pop()
            if matches:
                break
    return None


def architecture_findings(files: list[str], edges: list[dict]) -> list[dict]:
    imports = defaultdict(dict)
    incoming = defaultdict(set)
    outgoing = defaultdict(set)
    for edge in edges:
        start, end = edge["source"], edge["target"]
        incoming[end].add(start)
        outgoing[start].add(end)
        if edge["kind"] == "imports":
            imports[start][end] = edge

    findings = []
    try:
        tuple(TopologicalSorter({file: list(imports[file]) for file in files}).static_order())
    except CycleError as error:
        # TopologicalSorter returns a closed cycle in its reported edge order.
        cycle = list(reversed(error.args[1]))
        evidence = []
        for start, end in zip(cycle, cycle[1:]):
            location = imports[start][end]["evidence"][0]["line"]
            evidence.append(f"{start}:{location}" if location else start)
        evidence.append(cycle[-1])
        findings.append({
            "title": "Vòng phụ thuộc giữa các tệp",
            "path": cycle[0],
            "evidence": " → ".join(evidence),
            "action": "Xác định trách nhiệm dùng chung trong vòng này. Cân nhắc chuyển phần dùng chung sang module riêng để các tệp có thể phụ thuộc theo một chiều.",
        })

    for label, counts, advice in (
        ("Tệp phụ thuộc nhiều tệp khác", outgoing,
         "Rà các import theo trách nhiệm. Nếu tệp đang điều phối nhiều việc độc lập, cân nhắc chia use case theo chức năng và đưa tích hợp bên ngoài qua adapter."),
        ("Tệp được nhiều tệp khác sử dụng", incoming,
         "Kiểm tra giao diện công khai và bổ sung kiểm thử trước khi thay đổi. Nếu các nhóm sử dụng cần chức năng khác nhau, cân nhắc tách giao diện theo nhóm gọi."),
    ):
        ranked = sorted(counts, key=lambda file: (-len(counts[file]), file))
        for path in (file for file in ranked[:3] if len(counts[file]) >= 5):
            neighbors = counts[path]
            preview = ", ".join(sorted(neighbors)[:5])
            findings.append({
                "title": label,
                "path": path,
                "evidence": f"{path} · {len(neighbors)} tệp liên quan: {preview}",
                "action": advice,
            })
    return findings
