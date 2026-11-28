"""
Getting plain text out of uploaded files.

Every format ends up as the same thing: a list of ParsedPage, which is text
plus an optional page number. Only PDFs really have pages; for everything
else the page is None and citations just name the file.

The heavy libraries (pypdf, python-docx) are imported inside the functions
that need them, so a missing package produces a clear install instruction
instead of crashing the whole server at startup.
"""
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ParsedPage:
    text: str
    page: int | None    # 1-based, for citations. None when the format has no pages.


class ParseError(Exception):
    """This file cannot be read - the message is shown to the user verbatim."""


# What the upload endpoint will accept, mapped to documents.source_type.
EXTENSIONS = {
    ".pdf": "pdf",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".docx": "docx",
}


def detect_kind(filename: str) -> str:
    """Map a filename to a source_type, or explain what is supported."""
    suffix = Path(filename).suffix.lower()
    kind = EXTENSIONS.get(suffix)
    if kind is None:
        raise ParseError(
            f"'{suffix or filename}' is not supported. "
            "Upload a PDF, DOCX, TXT or Markdown file, or paste text directly."
        )
    return kind


def extract_text(filename: str, raw: bytes) -> list[ParsedPage]:
    """Turn a file's bytes into pages of text. Dispatches on the extension."""
    kind = detect_kind(filename)
    if kind == "pdf":
        return _read_pdf(raw)
    if kind == "docx":
        return _read_docx(raw)
    return _read_plain(raw)


def _read_plain(raw: bytes) -> list[ParsedPage]:
    """TXT and Markdown. Falls back to latin-1, which can decode any byte."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    return [ParsedPage(text=text, page=None)]


def _read_pdf(raw: bytes) -> list[ParsedPage]:
    """
    One ParsedPage per PDF page, so citations can say "page 4".

    A PDF only contains extractable text if it was created from text. A
    scanned document is a sequence of PHOTOGRAPHS of text, and no amount of
    parsing will find words in it - that needs OCR, which is out of scope.
    The caller notices because almost nothing comes back.
    """
    import io

    try:
        from pypdf import PdfReader
    except ImportError as err:
        raise ParseError(
            "Reading PDFs needs pypdf. Install it with:\n"
            "  cd server && .venv/bin/python -m pip install -r requirements.txt"
        ) from err

    try:
        reader = PdfReader(io.BytesIO(raw))
    except Exception as err:
        raise ParseError(f"Could not open this PDF ({err}).") from err

    # Many "encrypted" PDFs are locked with an empty owner password, which
    # is really a print restriction rather than a secret. Try that first.
    if reader.is_encrypted:
        try:
            if reader.decrypt("") == 0:
                raise ParseError("This PDF is password-protected.")
        except ParseError:
            raise
        except Exception as err:
            raise ParseError("This PDF is password-protected.") from err

    pages: list[ParsedPage] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            # One unreadable page should not lose the other ninety-nine.
            text = ""
        if text.strip():
            pages.append(ParsedPage(text=text, page=number))

    if not pages:
        raise ParseError(
            "No extractable text found. If this is a scanned PDF it contains "
            "images of text rather than text itself, which this app cannot read."
        )
    return pages


def _read_docx(raw: bytes) -> list[ParsedPage]:
    """
    Word documents. A .docx has no fixed pages - pagination is decided by
    whatever renders it - so everything comes back as a single page.
    """
    import io

    try:
        import docx
    except ImportError as err:
        raise ParseError(
            "Reading Word files needs python-docx. Install it with:\n"
            "  cd server && .venv/bin/python -m pip install -r requirements.txt"
        ) from err

    try:
        document = docx.Document(io.BytesIO(raw))
    except Exception as err:
        raise ParseError(f"Could not open this Word document ({err}).") from err

    blocks = [p.text for p in document.paragraphs if p.text.strip()]

    # Tables hold a lot of the content in real documents, and python-docx
    # keeps them out of .paragraphs, so they must be collected separately.
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                blocks.append(" | ".join(cells))

    if not blocks:
        raise ParseError("This Word document appears to be empty.")

    return [ParsedPage(text="\n\n".join(blocks), page=None)]
