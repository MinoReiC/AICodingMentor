"""Local architecture IDE backed by CodeGraphContext and Kùzu."""

import hashlib
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from threading import Lock
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pathspec import GitIgnoreSpec
from pydantic import BaseModel, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware
from typing import Annotated

from architecture import SCRIPT_SUFFIXES, architecture_findings, extract_graph

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
STATE_DIR = BASE_DIR / ".state"
LATEST = STATE_DIR / "project.json"
PORT = 8765
LOCAL_ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
SOURCE_SUFFIXES = {*SCRIPT_SUFFIXES, ".py", ".pyi"}
EXCLUDED_DIRS = {
    "__pycache__", "build", "coverage", "dist", "env", "node_modules",
    "output", "site-packages", "target", "vendor", "venv",
}
MAX_FILES = 1200
MAX_SOURCE_BYTES = 512 * 1024
MAX_PROJECT_BYTES = 25 * 1024 * 1024
INDEX_TIMEOUT = 180
INDEX_LOCK = Lock()
LOGGER = logging.getLogger("uvicorn.error")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


class ImportProject(BaseModel):
    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]


@app.middleware("http")
async def local_requests(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and origin not in LOCAL_ORIGINS:
        return JSONResponse({"detail": "Chỉ nhận request từ giao diện local."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    return response


@app.get("/")
def ui():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/style.css")
def styles():
    return FileResponse(STATIC_DIR / "style.css", media_type="text/css")


@app.get("/ide.js")
def script():
    return FileResponse(STATIC_DIR / "ide.js", media_type="text/javascript")


def project_root(raw: str) -> Path:
    path = Path(raw.removeprefix('"').removesuffix('"'))
    if not path.is_absolute() or path.anchor.startswith("\\\\"):
        raise HTTPException(400, "Nhập đường dẫn tuyệt đối tới thư mục trên máy.")
    try:
        path = path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(400, "Không tìm thấy thư mục hoặc không có quyền đọc.") from None
    if not path.is_dir() or path == path.parent or path.anchor.startswith("\\\\"):
        raise HTTPException(400, "Chọn thư mục dự án cụ thể.")
    return path


def collect_sources(root: Path) -> tuple[dict[str, bytes], int, str]:
    sources: dict[str, bytes] = {}
    size = 0
    skipped = 0
    digest = hashlib.sha256(os.fsencode(root))
    ignore_patterns = []
    for name in (".gitignore", ".cgcignore"):
        ignore = root / name
        if ignore.is_file() and not ignore.is_symlink() and ignore.stat().st_size <= MAX_SOURCE_BYTES:
            ignore_patterns.extend(ignore.read_text(encoding="utf-8-sig", errors="replace").splitlines())
    ignored = GitIgnoreSpec.from_lines(ignore_patterns)

    for folder, directories, names in os.walk(root, followlinks=False):
        parent = Path(folder)
        directories[:] = sorted(
            name for name in directories
            if not name.startswith(".") and name.lower() not in EXCLUDED_DIRS
            and not (parent / name).is_symlink() and not (parent / name).is_junction()
        )
        for name in sorted(names):
            path = parent / name
            if name.startswith(".") or path.suffix.lower() not in SOURCE_SUFFIXES or path.is_symlink():
                continue
            key = path.relative_to(root).as_posix()
            if ignored.match_file(key):
                continue
            if path.stat().st_size > MAX_SOURCE_BYTES:
                skipped += 1
                continue
            data = path.read_bytes()
            size += len(data)
            if len(sources) >= MAX_FILES or size > MAX_PROJECT_BYTES:
                raise HTTPException(413, "Dự án vượt giới hạn quét. Hãy mở một thư mục con.")
            sources[key] = data
            digest.update(key.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    if not sources:
        raise HTTPException(422, "Thư mục chưa có tệp Python, JavaScript hoặc TypeScript phù hợp.")
    digest.update(str(skipped).encode("ascii"))
    return sources, skipped, digest.hexdigest()


def latest_project() -> dict | None:
    if not LATEST.is_file():
        return None
    return json.loads(LATEST.read_text(encoding="utf-8"))


@app.get("/api/project")
def get_project():
    return latest_project()


def run_index(snapshot: Path, database: Path, log: Path) -> None:
    exe = Path(sys.executable).with_name("cgc.exe" if os.name == "nt" else "cgc")
    if not exe.is_file():
        raise HTTPException(503, "Chưa cài CodeGraphContext vào môi trường của IDE.")
    command = [str(exe), "--database", "kuzudb", "--db-path", str(database), "index", str(snapshot), "--no-progress"]
    env = dict(os.environ, INDEX_SOURCE="false", SCIP_INDEXER="false", PYTHONUTF8="1")
    try:
        with log.open("wb") as output:
            result = subprocess.run(
                command, env=env, cwd=snapshot.parent, stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.STDOUT, timeout=INDEX_TIMEOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Quá thời gian lập chỉ mục. Hãy thử thư mục nhỏ hơn.") from None
    if result.returncode != 0 or not database.is_file():
        LOGGER.warning("CodeGraphContext index failed. Log: %s", log)
        raise HTTPException(502, f"Lập chỉ mục thất bại. Xem log local tại {log.relative_to(BASE_DIR)}.")


@app.post("/api/import")
def import_project(payload: ImportProject):
    if not INDEX_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Một dự án đang được lập chỉ mục.")
    try:
        root = project_root(payload.path)
        sources, skipped, fingerprint = collect_sources(root)
        current = latest_project()
        if current and current["fingerprint"] == fingerprint:
            return current

        run_id = uuid4().hex
        run_dir = STATE_DIR / "scans" / run_id
        snapshot = run_dir / "source"
        for name, data in sources.items():
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        db_path = run_dir / "graph.kuzu"
        run_index(snapshot, db_path, run_dir / "index.log")
        files, edges = extract_graph(db_path, snapshot)
        if not files:
            raise HTTPException(422, "CodeGraphContext chưa lập chỉ mục được tệp nào. Hãy kiểm tra index.log trong .state/scans.")
        project = {
            "root": str(root),
            "name": root.name,
            "fingerprint": fingerprint,
            "scan_id": run_id,
            "files": files,
            "edges": edges,
            "skipped": skipped + len(sources) - len(files),
            "findings": architecture_findings(files, edges),
            "engine": "CodeGraphContext / Kùzu",
        }
        pending = STATE_DIR / (run_id + ".json")
        pending.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        pending.replace(LATEST)
        return project
    except OSError as error:
        LOGGER.warning("Local file error during import: %s", error)
        raise HTTPException(400, "Không đọc hoặc lưu được dữ liệu dự án trên máy.") from None
    except RuntimeError as error:
        LOGGER.warning("Graph error: %s", error)
        raise HTTPException(502, "Không đọc được đồ thị Kùzu. Xem terminal của IDE.") from None
    finally:
        INDEX_LOCK.release()


@app.get("/api/source")
def read_source(path: str):
    project = latest_project()
    if not project or path not in project["files"]:
        raise HTTPException(404, "Tệp chưa có trong chỉ mục.")
    root = (STATE_DIR / "scans" / project["scan_id"] / "source").resolve()
    file = (root / path).resolve()
    if not file.is_relative_to(root) or not file.is_file():
        raise HTTPException(404, "Tệp chưa có trong snapshot.")
    return {"source": file.read_text(encoding="utf-8-sig", errors="replace")}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT)
