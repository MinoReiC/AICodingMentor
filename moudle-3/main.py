"""Read a PoC diagnosis request and save its guidance JSON under output/."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import mkstemp

from pydantic import ValidationError

from app.ai import AIServiceError
from app.diagnosis import diagnose
from app.schemas import DiagnoseRequest


REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_REQUEST = REPO_ROOT / "test-data" / "requests" / "repon.json"


def save_response(request_file):
    request = DiagnoseRequest.model_validate_json(request_file.read_text(encoding="utf-8-sig"))
    response = asyncio.run(diagnose(request))
    output_folder = REPO_ROOT / "output"
    output_folder.mkdir(exist_ok=True)
    output_path = output_folder / f"{request.request_id}.json"

    descriptor, temporary_name = mkstemp(dir=output_folder, suffix=".tmp")
    temporary_path = Path(temporary_name)
    try:
        with open(descriptor, mode="w", encoding="utf-8") as temporary_file:
            json.dump(response.model_dump(), temporary_file, ensure_ascii=False, indent=2)
            temporary_file.write("\n")
        temporary_path.replace(output_path)
    finally:
        temporary_path.unlink(missing_ok=True)

    return output_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request_file", nargs="?", type=Path, default=DEFAULT_REQUEST)
    arguments = parser.parse_args()

    try:
        output_path = save_response(arguments.request_file)
    except ValidationError as error:
        location = ".".join(map(str, error.errors()[0]["loc"])) or "request"
        parser.exit(1, f"Lỗi: JSON đầu vào không hợp lệ tại {location}.\n")
    except (AIServiceError, OSError, ValueError) as error:
        parser.exit(1, f"Lỗi: {error}\n")

    print(output_path.relative_to(REPO_ROOT))


if __name__ == "__main__":
    main()
