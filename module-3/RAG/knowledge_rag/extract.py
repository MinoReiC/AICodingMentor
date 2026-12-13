import re
import unicodedata
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

SUPPORTED_SUFFIXES = {".pdf", ".docx", ".md", ".txt"}
MAX_FILE_BYTES = 20 * 1024 * 1024
MARKDOWN_SOURCE = re.compile(r"^\[source\]:[ \t]+(https?://\S+)[ \t]*$", re.MULTILINE)


@dataclass(frozen=True)
class Section:
    text: str
    heading: str = ""
    page: int | None = None


@dataclass(frozen=True)
class Extracted:
    title: str
    sections: list[Section]
    empty_pages: tuple[int, ...] = ()
    source_url: str = ""


def clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = text.replace("\x00", "").replace("\u00a0", " ")
    return re.sub(r"\n{4,}", "\n\n\n", text).strip("\n")


def _pdf(data: bytes, fallback_title: str) -> Extracted:
    import pymupdf

    sections, empty_pages = [], []
    with pymupdf.open(stream=data, filetype="pdf") as document:
        if document.needs_pass:
            raise ValueError("PDF is password-protected.")
        title = (document.metadata.get("title") or "").strip() or fallback_title
        for page in document:
            number = page.number + 1
            text = clean(page.get_text("text", sort=True))
            if text.strip():
                sections.append(Section(text, page=number))
            else:
                empty_pages.append(number)
    return Extracted(title, sections, tuple(empty_pages))


def _docx(data: bytes, fallback_title: str) -> Extracted:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    def table_lines(table: Table):
        for row in table.rows:
            # A merged cell can appear at several grid positions in the same row.
            cells = {cell._tc: cell for cell in row.cells}
            yield " | ".join(
                " / ".join(block.text.strip() for block in cell.iter_inner_content()
                           if isinstance(block, Paragraph) and block.text.strip())
                for cell in cells.values()
            )
            for cell in cells.values():
                for nested in cell.tables:
                    yield from table_lines(nested)

    document = Document(BytesIO(data))
    title = (document.core_properties.title or "").strip()
    sections, blocks = [], []
    heading = ""
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            blocks.append("\n".join(table_lines(block)))
            continue
        if not block.text.strip():
            continue
        style = block.style.name if block.style else ""
        if style == "Title" and not title:
            title = block.text.strip()
        if style == "Title" or re.fullmatch(r"Heading \d+", style):
            if blocks:
                sections.append(Section(clean("\n\n".join(blocks)), heading))
            heading, blocks = block.text.strip(), []
        blocks.append(block.text)
    if blocks:
        sections.append(Section(clean("\n\n".join(blocks)), heading))
    return Extracted(title or fallback_title, sections)


def extract(path: Path, data: bytes) -> Extracted:
    """Extract from the same byte snapshot used for revision tracking."""
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported format: {suffix!r}")
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("File must be between 1 byte and 20 MiB.")
    fallback_title = path.stem.replace("-", " ").replace("_", " ")
    if suffix == ".pdf":
        document = _pdf(data, fallback_title)
    elif suffix == ".docx":
        document = _docx(data, fallback_title)
    else:
        content = clean(data.decode("utf-8-sig"))
        first_line = content.split("\n", 1)[0]
        title = first_line[2:].strip() if first_line.startswith("# ") else fallback_title
        source = MARKDOWN_SOURCE.search(content) if suffix == ".md" else None
        if source:
            content = MARKDOWN_SOURCE.sub("", content).rstrip()
        document = Extracted(
            title or fallback_title, [Section(content)], source_url=source.group(1) if source else "",
        )
    if not any(section.text.strip() for section in document.sections):
        if suffix == ".pdf":
            raise ValueError("PDF has no extractable text. Apply OCR before seeding a scan.")
        raise ValueError("Document has no extractable text.")
    return document
