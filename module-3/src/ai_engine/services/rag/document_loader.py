
from pathlib import Path

from docx import Document
from pypdf import PdfReader


SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}


class DocumentLoaderError(Exception):
    """Raised when a document cannot be loaded."""


class DocumentLoader:
    """Load text content from supported project documents."""

    @staticmethod
    def load(file_path: str | Path) -> str:
        path = Path(file_path)

        if not path.exists() or not path.is_file():
            raise DocumentLoaderError(
                f"Document not found: {path}"
            )

        extension = path.suffix.lower()

        if extension not in SUPPORTED_EXTENSIONS:
            raise DocumentLoaderError(
                f"Unsupported document format: {extension}"
            )

        try:
            if extension in {".txt", ".md"}:
                content = path.read_text(encoding="utf-8-sig")

            elif extension == ".pdf":
                reader = PdfReader(str(path))
                content = "\n".join(
                    page.extract_text() or ""
                    for page in reader.pages
                )

            elif extension == ".docx":
                document = Document(str(path))
                content = "\n".join(
                    paragraph.text
                    for paragraph in document.paragraphs
                    if paragraph.text.strip()
                )

            else:
                raise DocumentLoaderError(
                    f"Unsupported document format: {extension}"
                )

        except DocumentLoaderError:
            raise
        except Exception as exc:
            raise DocumentLoaderError(
                f"Cannot read document: {path.name}"
            ) from exc

        if not content.strip():
            raise DocumentLoaderError(
                f"Document contains no readable text: {path.name}"
            )

        return content.strip()
