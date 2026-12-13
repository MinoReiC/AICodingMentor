import argparse
import json
import logging
from pathlib import Path

from .embedding import Embedder
from .seed import seed_document, source_files
from .store import GLOBAL_FILTER, open_collection

BASE = Path(__file__).resolve().parents[1]
LOG = logging.getLogger(__name__)


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Must be a positive integer.")
    return number


def seed(args: argparse.Namespace, embedder: Embedder, paths: list[Path]) -> int:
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
                    write_limit=write_limit, language=args.language,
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


def search(args: argparse.Namespace, embedder: Embedder) -> int:
    if not args.db_dir.is_dir():
        raise ValueError("Chroma directory does not exist. Run seed first.")
    collection, _ = open_collection(args.db_dir)
    result = collection.query(
        query_embeddings=embedder.query(args.text), where=GLOBAL_FILTER,
        n_results=args.top_k, include=["documents", "metadatas", "distances"],
    )
    hits = [
        {"chunk_id": chunk_id, "content": text, "distance": distance, "metadata": metadata}
        for chunk_id, text, distance, metadata in zip(
            result["ids"][0], result["documents"][0],
            result["distances"][0], result["metadatas"][0], strict=True,
        )
    ]
    print(json.dumps(hits, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed or query the shared programming knowledge base.")
    commands = parser.add_subparsers(dest="command", required=True)
    seed_parser = commands.add_parser("seed", help="Index shared knowledge files in ChromaDB.")
    search_parser = commands.add_parser("query", help="Retrieve shared knowledge chunks by meaning.")
    for command in (seed_parser, search_parser):
        command.add_argument("--db-dir", type=Path, default=BASE / ".chroma")
        command.add_argument("--device", help="Sentence Transformers device, e.g. cpu or cuda:0.")
        command.add_argument("--offline", action="store_true", help="Load the model from cache only.")
    seed_parser.add_argument("--source-dir", type=Path, default=BASE / "corpus")
    seed_parser.add_argument("--language", default="python", help="Programming language metadata.")
    seed_parser.add_argument("--chunk-size", type=positive_int, default=320)
    seed_parser.add_argument("--overlap", type=int, default=48)
    seed_parser.add_argument("--batch-size", type=positive_int, default=16)
    search_parser.add_argument("text")
    search_parser.add_argument("--top-k", type=int, choices=range(1, 6), default=5)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    try:
        if args.command == "query":
            return search(args, Embedder(args.device, args.offline))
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
        return seed(args, embedder, paths)
    except Exception as error:
        LOG.error("%s", error)
        return 1
