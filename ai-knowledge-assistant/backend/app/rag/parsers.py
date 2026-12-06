"""Document parsers: PDF, DOCX, TXT, Markdown -> list of Segments (paragraph + section + page).

Each parser keeps track of the current section heading so every chunk can be cited
as "<document>, <section>, page N".
"""
from __future__ import annotations

import io
import re
import unicodedata
from collections import Counter
from pathlib import Path

from app.rag.types import ParsedDocument, Segment

SUPPORTED_TYPES = {"pdf", "docx", "txt", "md"}
INTRO_SECTION = "Introduction"

# "4. Casual Leave" / "10. Weekends and Public Holidays" — numbered top-level headings.
NUMBERED_HEADING_RE = re.compile(r"^(\d{1,2})\.\s+([A-Z][^.:;]{1,80})$")
# "4.1 Every employee ..." — numbered clause; always starts a new paragraph.
CLAUSE_RE = re.compile(r"^\d{1,2}\.\d{1,2}\s")
BULLET_RE = re.compile(r"^\s*[-•*]\s+")
PAGE_NUMBER_RE = re.compile(r"^(page\s*)?\d{1,3}(\s*(of|/)\s*\d{1,3})?$", re.IGNORECASE)
# Footer text with the page number on the same line ("Acme Corp - Leave Policy Page 2"); pypdf >= 7
# extracts footers like this, pypdf 6 as two separate lines.
TRAILING_PAGE_RE = re.compile(r"\bpage\s*\d{1,3}(\s*(of|/)\s*\d{1,3})?$", re.IGNORECASE)
MD_TABLE_SEPARATOR_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")


class DocumentParseError(Exception):
    pass


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\x00", "").replace("­", "")  # nulls, soft hyphens
    text = re.sub(r"[ \t ]+", " ", text)
    return text.strip()


def _is_heading(line: str) -> bool:
    return bool(NUMBERED_HEADING_RE.match(line)) and len(line.split()) <= 10


def _title_from_filename(name: str) -> str:
    return re.sub(r"[_\-]+", " ", Path(name).stem).strip()


_SMALL_WORDS = {"a", "an", "and", "as", "at", "for", "in", "of", "on", "or", "the", "to"}


def _smart_title(text: str) -> str:
    words = text.lower().split()
    return " ".join(w if (i and w in _SMALL_WORDS) else w.capitalize() for i, w in enumerate(words))


def _md_table_row(line: str) -> str:
    return " | ".join(c.strip() for c in line.strip().strip("|").split("|"))


# ---------------------------------------------------------------- PDF
def parse_pdf(data: bytes, filename: str) -> ParsedDocument:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise DocumentParseError("Encrypted PDFs are not supported.")
        pages = [(page.extract_text() or "") for page in reader.pages]
    except DocumentParseError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise DocumentParseError(f"Could not read PDF: {exc}") from exc

    page_lines = [[clean_text(ln) for ln in p.splitlines() if clean_text(ln)] for p in pages]

    # Repeated header/footer lines: short lines that appear on at least half the pages. Digits are
    # ignored when comparing, so "… Page 1" / "… Page 2" count as the same line.
    def _key(line: str) -> str:
        return re.sub(r"\d+", "#", line)

    boilerplate: set[str] = set()
    if len(page_lines) > 1:
        counts = Counter(_key(ln) for lines in page_lines for ln in set(lines))
        boilerplate = {k for k, c in counts.items() if c >= max(2, len(page_lines) // 2) and len(k) < 120}

    title = (reader.metadata.title if reader.metadata and reader.metadata.title else None) or None
    segments: list[Segment] = []
    section = INTRO_SECTION
    for page_no, lines in enumerate(page_lines, start=1):
        para: list[str] = []

        def flush() -> None:
            if para:
                segments.append(Segment(" ".join(para), section, page_no))
                para.clear()

        # Footer/header next to a "Page N" line at the edge of the page (also catches single-page
        # PDFs, where the repeated-line check above cannot work).
        edge = {0, 1, len(lines) - 2, len(lines) - 1}
        skip: set[int] = set()
        for j, ln in enumerate(lines):
            if j in edge and len(ln) < 120 and TRAILING_PAGE_RE.search(ln) and not _is_heading(ln):
                skip.add(j)  # footer and page number on one line
            if PAGE_NUMBER_RE.match(ln):
                skip.add(j)
                for k in (j - 1, j + 1):
                    if (0 <= k < len(lines) and k in edge and len(lines[k]) < 100
                            and not lines[k].endswith(".") and not _is_heading(lines[k])):
                        skip.add(k)

        for idx, ln in enumerate(lines):
            if _key(ln) in boilerplate or idx in skip:
                continue
            if _is_heading(ln):
                flush()
                section = ln
                continue
            if CLAUSE_RE.match(ln) or BULLET_RE.match(ln):
                flush()
            para.append(ln)
        flush()  # paragraphs do not span pages, so each segment has one page number

    if title is None and segments and segments[0].section == INTRO_SECTION:
        title = segments[0].text.split("  ")[0][:120]
    return ParsedDocument(title=title or _title_from_filename(filename), file_type="pdf",
                          segments=segments, page_count=len(pages))


# ---------------------------------------------------------------- DOCX
def parse_docx(data: bytes, filename: str) -> ParsedDocument:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises several unrelated types for bad files
        raise DocumentParseError(f"Could not read DOCX: {exc}") from exc

    title: str | None = document.core_properties.title or None
    section = INTRO_SECTION
    segments: list[Segment] = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, document)
            text = clean_text(p.text)
            if not text:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            if style == "Title":
                title = title or text
                segments.append(Segment(text, section, None))
            elif style.startswith("Heading") or _is_heading(text):
                section = text
            else:
                segments.append(Segment(text, section, None))
        elif tag == "tbl":
            table = Table(child, document)
            rows = [" | ".join(clean_text(c.text) for c in row.cells) for row in table.rows]
            rows = [r for r in rows if r.replace("|", "").strip()]
            if rows:
                segments.append(Segment("\n".join(rows), section, None))
    return ParsedDocument(title=title or _title_from_filename(filename), file_type="docx", segments=segments)


# ---------------------------------------------------------------- Markdown
def parse_markdown(text: str, filename: str) -> ParsedDocument:
    title: str | None = None
    section = INTRO_SECTION
    segments: list[Segment] = []
    para: list[str] = []
    in_table = False

    def flush() -> None:
        nonlocal in_table
        if para:
            segments.append(Segment(("\n" if in_table else " ").join(para), section, None))
            para.clear()
        in_table = False

    for raw in text.splitlines():
        line = clean_text(raw)
        if not line:
            flush()
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            flush()
            level, heading = len(m.group(1)), m.group(2).strip()
            if level == 1 and title is None:
                title = heading
                segments.append(Segment(heading, section, None))
            else:
                section = heading
            continue
        if line.startswith("|"):
            if MD_TABLE_SEPARATOR_RE.match(line):
                continue
            if not in_table:
                flush()
                in_table = True
            para.append(_md_table_row(line))
            continue
        if in_table:
            flush()
        if CLAUSE_RE.match(line) or BULLET_RE.match(line):
            flush()
        para.append(line)
    flush()
    return ParsedDocument(title=title or _title_from_filename(filename), file_type="md", segments=segments)


# ---------------------------------------------------------------- Plain text
def parse_txt(text: str, filename: str) -> ParsedDocument:
    lines = [clean_text(ln) for ln in text.splitlines()]
    title: str | None = None
    section = INTRO_SECTION
    segments: list[Segment] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            segments.append(Segment(" ".join(para), section, None))
            para.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        underline = bool(re.fullmatch(r"[=\-]{3,}", nxt))
        if line and underline:  # "Heading\n-------" or "TITLE\n====="
            flush()
            if nxt.startswith("=") and title is None:
                title = _smart_title(line) if line.isupper() else line
                segments.append(Segment(title, section, None))
            else:
                section = line
            i += 2
            continue
        if not line:
            flush()
        elif _is_heading(line):
            flush()
            section = line
        else:
            if CLAUSE_RE.match(line) or BULLET_RE.match(line):
                flush()
            para.append(line)
        i += 1
    flush()
    return ParsedDocument(title=title or _title_from_filename(filename), file_type="txt", segments=segments)


# ---------------------------------------------------------------- dispatcher
def file_type_of(filename: str) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    return "md" if ext == "markdown" else ext


def parse_document(data: bytes, filename: str) -> ParsedDocument:
    ftype = file_type_of(filename)
    if ftype not in SUPPORTED_TYPES:
        raise DocumentParseError(f"Unsupported file type '.{ftype}'. Supported: {sorted(SUPPORTED_TYPES)}")
    if ftype == "pdf":
        parsed = parse_pdf(data, filename)
    elif ftype == "docx":
        parsed = parse_docx(data, filename)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        parsed = parse_markdown(text, filename) if ftype == "md" else parse_txt(text, filename)

    parsed.segments = [s for s in parsed.segments if s.text.strip()]
    if not parsed.segments:
        raise DocumentParseError("No extractable text found (is this a scanned/image-only document?).")
    return parsed
