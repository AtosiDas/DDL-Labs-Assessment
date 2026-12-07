from dataclasses import dataclass


@dataclass
class Segment:
    """A paragraph-level piece of text with its location in the source document."""

    text: str
    section: str | None
    page: int | None  # 1-based; None for formats without pages (DOCX/TXT/MD)


@dataclass
class ParsedDocument:
    title: str
    file_type: str
    segments: list[Segment]
    page_count: int | None = None


@dataclass
class TextChunk:
    chunk_index: int
    content: str  # what is stored and shown as the cited passage
    embed_text: str  # content prefixed with document title + section (contextual header)
    section: str | None
    page: int | None
    token_count: int
