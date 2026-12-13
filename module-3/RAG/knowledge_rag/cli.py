import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path

from .embedding import Embedder
from .prompt_context import RAG_SYSTEM_INSTRUCTION, render_context
from .retrieval import DEFAULT_MIN_SIMILARITY, MAX_TOP_K, retrieve
from .seed import seed_document, source_files
from .store import ProjectScope, open_collection

BASE = Path(__file__).resolve().parents[1]
LOG = logging.getLogger(__name__)


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Must be a positive integer.")
    return number


def seed(
    args: argparse.Namespace, embedder: Embedder, paths: list[Path],
    *, project: ProjectScope | None = None,
) -> int:
    from filelock import FileLock

    args.db_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(str(args.db_dir / ".seed.lock"), timeout=0):
        collection, write_limit = open_collection(args.db_dir, create=True)
        written = unchanged = failed = chunks = 0
        for path in paths:
            relative = path.relative_to(args.source_dir)
            try:
                count, changed = seed_document(
                    collection, embedder, path, relative, size=args.chunk_size,
                    overlap=args.overlap, batch_size=args.batch_size,
                    write_limit=write_limit, language=args.language, project=project,
                )
            except Exception as error:
                failed += 1
                LOG.error("%s: %s", relative, error)
                continue
            written += int(changed)
            unchanged += int(not changed)
            chunks += count
            LOG.info("%s %s (%d chunks)", "Indexed" if changed else "Unchanged", relative, count)
        LOG.info(
            "Files updated=%d unchanged=%d failed=%d | chunks in successful inputs=%d",
            written, unchanged, failed, chunks,
        )
    return int(failed > 0)


def search(args: argparse.Namespace, embedder: Embedder, *, project: ProjectScope | None = None) -> int:
    if not args.db_dir.is_dir():
        raise ValueError("Chroma directory does not exist. Run seed first.")
    collection, _ = open_collection(args.db_dir)
    code = args.code_file.read_text(encoding="utf-8-sig") if args.code_file else args.code_context
    similarity = args.min_similarity
    if similarity is None:
        # Preserve the original shared-only CLI's ranking without a score cutoff.
        similarity = DEFAULT_MIN_SIMILARITY if project or code.strip() else -1.0
    hits = retrieve(
        collection, embedder, args.text, project=project, code_context=code,
        top_k=args.top_k, min_similarity=similarity,
    )
    if args.prompt_context:
        output = {
            "system_instruction": RAG_SYSTEM_INSTRUCTION,
            "context_message": {"role": "user", "content": render_context(hits)},
        }
    else:
        output = [asdict(hit) for hit in hits]
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed or query shared and project programming knowledge.")
    commands = parser.add_subparsers(dest="command", required=True)
    seed_parser = commands.add_parser("seed", help="Index knowledge files in ChromaDB.")
    search_parser = commands.add_parser("query", help="Retrieve relevant knowledge chunks.")
    for command in (seed_parser, search_parser):
        command.add_argument("--db-dir", type=Path, default=BASE / ".chroma")
        command.add_argument("--device", help="Sentence Transformers device, e.g. cpu or cuda:0.")
        command.add_argument("--offline", action="store_true", help="Load the model from cache only.")
        command.add_argument("--user-id", help="Owner ID for project knowledge.")
        command.add_argument("--project-id", help="Project ID for project knowledge.")
    seed_parser.add_argument("--source-dir", type=Path, help="Source directory (defaults to the shared corpus).")
    seed_parser.add_argument("--language", default="python", help="Programming language metadata.")
    seed_parser.add_argument("--chunk-size", type=positive_int, default=320)
    seed_parser.add_argument("--overlap", type=int, default=48)
    seed_parser.add_argument("--batch-size", type=positive_int, default=16)
    search_parser.add_argument("text", nargs="?", default="")
    code_inputs = search_parser.add_mutually_exclusive_group()
    code_inputs.add_argument("--code-context", default="", help="Code excerpt used for retrieval.")
    code_inputs.add_argument("--code-file", type=Path, help="Read the code excerpt from a UTF-8 file.")
    search_parser.add_argument("--top-k", type=int, choices=range(1, MAX_TOP_K + 1), default=MAX_TOP_K)
    search_parser.add_argument("--min-similarity", type=float, help="Minimum cosine similarity from -1 to 1.")
    search_parser.add_argument("--prompt-context", action="store_true", help="Return delimited context for an LLM.")
    args = parser.parse_args()
    if (args.user_id is None) != (args.project_id is None):
        parser.error("--user-id and --project-id must be provided together.")
    if args.command == "seed" and args.user_id is not None and args.source_dir is None:
        parser.error("--source-dir is required when seeding project knowledge.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    try:
        project = None if args.user_id is None else ProjectScope(args.user_id, args.project_id)
        if args.command == "query":
            return search(args, Embedder(args.device, args.offline), project=project)
        args.source_dir = args.source_dir or BASE / "corpus"
        paths = source_files(args.source_dir)
        if not paths:
            raise ValueError(f"No supported source files found under {args.source_dir}.")
        args.language = args.language.strip().lower()
        if not args.language:
            raise ValueError("Language metadata must not be empty.")
        if not 8 <= args.chunk_size or not 0 <= args.overlap < args.chunk_size // 2:
            raise ValueError("Chunk size must be at least 8 and overlap below half the chunk size.")
        embedder = Embedder(args.device, args.offline)
        if args.chunk_size > embedder.max_tokens:
            raise ValueError(f"Chunk size exceeds the model limit of {embedder.max_tokens} tokens.")
        return seed(args, embedder, paths, project=project)
    except Exception as error:
        LOG.error("%s", error)
        return 1
