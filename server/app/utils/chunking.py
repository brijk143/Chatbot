"""
Splitting a document into pieces small enough to embed.

Two numbers decide everything, both set in .env:

  RAG_CHUNK_CHARS    1200  about 300 tokens. Small enough that the embedding
                           model's 512-token limit never truncates, large
                           enough to hold a complete thought - a chunk that
                           stops mid-sentence retrieves badly, because its
                           vector describes half an idea.

  RAG_CHUNK_OVERLAP   200  the tail of each chunk is repeated at the head of
                           the next, so a sentence lying across a boundary
                           still appears intact in one of them.

Paragraphs come first. The author already decided where one idea ends and
the next begins, and respecting that beats any clever algorithm; we only cut
mid-paragraph when a single paragraph is itself too long to embed.
"""
from dataclasses import dataclass

from app.config import config
from app.utils.document_parsers import ParsedPage


@dataclass
class Chunk:
    content: str
    page: int | None


def chunk_text(pages: list[ParsedPage]) -> list[Chunk]:
    """Turn parsed pages into embeddable chunks, in document order."""
    size = max(200, config.rag.chunk_chars)
    overlap = min(max(0, config.rag.chunk_overlap_chars), size // 2)

    chunks: list[Chunk] = []
    buffer = ""
    buffer_page: int | None = None

    def flush() -> None:
        """Emit what has accumulated, then carry its tail into the next chunk."""
        nonlocal buffer
        text = buffer.strip()
        if text:
            chunks.append(Chunk(content=text, page=buffer_page))
        buffer = buffer[-overlap:] if overlap and len(buffer) > overlap else ""

    for parsed in pages:
        for paragraph in _paragraphs(parsed.text):
            # A PDF with no blank lines can arrive as one enormous paragraph;
            # that gets hard-cut rather than blowing past the embedding limit.
            # Pieces are cut to size-minus-overlap so that a piece PLUS the
            # overlap carried from the previous chunk still fits in `size`.
            for piece in _hard_split(paragraph, size - overlap):
                if buffer and len(buffer) + len(piece) + 2 > size:
                    flush()

                # flush() leaves the overlap tail behind, so the buffer is not
                # empty afterwards. If the piece still will not fit beside that
                # tail, the overlap has to go - staying under `size` matters
                # more than carrying context across this particular boundary.
                if buffer and len(buffer) + len(piece) + 2 > size:
                    buffer = ""

                if not buffer.strip():
                    buffer_page = parsed.page
                buffer = f"{buffer}\n\n{piece}" if buffer else piece

    flush()

    # Anything tiny left over is a page number or a running header, not an
    # idea worth retrieving - and it would only add noise to the index.
    return [c for c in chunks if len(c.content) >= config.rag.min_chunk_chars]


def _paragraphs(text: str) -> list[str]:
    """Split on blank lines, the author's own boundaries."""
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    return [block.strip() for block in normalised.split("\n\n") if block.strip()]


def _hard_split(paragraph: str, size: int) -> list[str]:
    """Last resort for a paragraph that is longer than a whole chunk."""
    size = max(1, size)
    if len(paragraph) <= size:
        return [paragraph]
    return [paragraph[i:i + size] for i in range(0, len(paragraph), size)]
