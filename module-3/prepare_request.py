"""Build a Module 3 request from a pasted log or a text file."""

import argparse
import sys
from pathlib import Path
from typing import get_args
from uuid import uuid4

from app.schemas import DiagnoseRequest, HintLevel

MODULE_DIR = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log_file", nargs="?", type=Path, help="Read a UTF-8 file, or read stdin if omitted.")
    parser.add_argument("--message", default="", help="Optional question from the user.")
    parser.add_argument("--hint-level", choices=get_args(HintLevel), default="Level 3")
    args = parser.parse_args()

    try:
        if args.log_file is None:
            terminal_log = sys.stdin.buffer.read().decode("utf-8-sig")
        else:
            terminal_log = args.log_file.read_text(encoding="utf-8-sig")
        if not terminal_log.strip():
            parser.exit(1, "Lỗi: Cần có nội dung log.\n")

        request = DiagnoseRequest(
            request_id=str(uuid4()),
            session_id=str(uuid4()),
            hint_level=args.hint_level,
            message=args.message,
            terminal_log=terminal_log,
            use_user_docs=False,
        )
        output_dir = MODULE_DIR / "output" / "requests"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_file = output_dir / f"{request.request_id}.json"
        output_file.write_text(request.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf-8")
    except (OSError, UnicodeError) as error:
        parser.exit(1, f"Lỗi: {error}\n")

    print(output_file)


if __name__ == "__main__":
    main()
