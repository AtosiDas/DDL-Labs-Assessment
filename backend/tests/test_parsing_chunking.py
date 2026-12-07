"""Document parsing and chunking."""
import io

import pytest

from app.config import SAMPLE_DOCS_DIR
from app.rag.chunker import approx_token_count, chunk_segments, split_sentences
from app.rag.parsers import DocumentParseError, parse_document
from app.rag.types import Segment


def _parse(name: str):
    path = SAMPLE_DOCS_DIR / name if (SAMPLE_DOCS_DIR / name).exists() else SAMPLE_DOCS_DIR / "demo_upload" / name
    return parse_document(path.read_bytes(), path.name)


def test_pdf_sections_and_pages():
    """Parse the 3-page Leave Policy PDF. Expected: title found, numbered headings become sections, page numbers 1–3 kept."""
    doc = _parse("Leave_Policy.pdf")
    assert doc.title == "Leave Policy" and doc.file_type == "pdf" and doc.page_count == 3
    sections = {s.section for s in doc.segments}
    assert {"4. Casual Leave", "7. Carry Forward and Encashment", "10. Weekends and Public Holidays"} <= sections
    assert {s.page for s in doc.segments} == {1, 2, 3}


def test_pdf_repeated_header_footer_removed():
    """PDF footers ("Acme Corp … - <title>", "Page N") on multi-page and single-page PDFs. Expected: never part of the extracted text."""
    for name in ("Leave_Policy.pdf", "Onboarding_Guide.pdf", "Work_From_Home_Policy.pdf"):
        doc = _parse(name)
        assert not any("Acme Corp India Pvt. Ltd. -" in s.text or s.text.startswith("Page ") for s in doc.segments), name


def test_docx_headings_and_tables():
    """Parse the DOCX travel policy. Expected: Heading styles become sections and table rows are kept as 'a | b | c' lines."""
    doc = _parse("Travel_and_Reimbursement_Policy.docx")
    assert doc.title == "Travel and Reimbursement Policy"
    hotel = [s for s in doc.segments if s.section == "5. Hotel Accommodation Limits"]
    assert any("Metro cities | Rs. 8,000 per night | Rs. 5,000 per night" in s.text for s in hotel)


def test_markdown_and_txt_sections():
    """Parse the Markdown IT policy and the plain-text Code of Conduct. Expected: '##' headings and underlined headings become sections."""
    md = _parse("IT_Usage_Policy.md")
    assert md.title == "IT Usage and Support Policy"
    assert "7. IT Support and Service Levels" in {s.section for s in md.segments}
    assert any("High | 4 hours | 1 business day" in s.text for s in md.segments)
    txt = _parse("Code_of_Conduct.txt")
    assert txt.title == "Code of Conduct"
    assert "5. Gifts and Hospitality" in {s.section for s in txt.segments}


def test_unsupported_and_empty_files():
    """Unsupported extension, empty text file, corrupt PDF. Expected: DocumentParseError with a clear message (no crash)."""
    with pytest.raises(DocumentParseError, match="Unsupported"):
        parse_document(b"MZ...", "virus.exe")
    with pytest.raises(DocumentParseError, match="No extractable text"):
        parse_document(b"   \n\n  ", "empty.txt")
    with pytest.raises(DocumentParseError, match="Could not read PDF"):
        parse_document(b"this is not a pdf", "broken.pdf")


def test_image_only_pdf_rejected():
    """A PDF with no text layer (e.g. a scan). Expected: rejected as 'no extractable text' instead of indexing nothing."""
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.rect(100, 100, 200, 200, fill=1)
    c.save()
    with pytest.raises(DocumentParseError, match="No extractable text"):
        parse_document(buf.getvalue(), "scan.pdf")


def test_sentence_split_keeps_currency_abbreviation():
    """Sentence splitting on 'Rs. 5,000 per night. Stays…'. Expected: no split after 'Rs.'; split after 'night.'."""
    parts = split_sentences("A room costs Rs. 5,000 per night. Stays with friends get Rs. 1,000 instead.")
    assert parts == ["A room costs Rs. 5,000 per night.", "Stays with friends get Rs. 1,000 instead."]


def test_chunks_respect_size_and_sections():
    """Chunk every sample document (180-token limit). Expected: no chunk over the limit, every chunk has one section, indexes are sequential."""
    for name in ("Leave_Policy.pdf", "Travel_and_Reimbursement_Policy.docx", "IT_Usage_Policy.md",
                 "Code_of_Conduct.txt", "Onboarding_Guide.pdf"):
        doc = _parse(name)
        chunks = chunk_segments(doc.segments, doc.title, chunk_size=180, overlap=30)
        assert chunks, name
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
        assert all(c.token_count <= 180 for c in chunks), name
        assert all(c.section for c in chunks), name
        assert all(c.embed_text.startswith(f"{doc.title} — {c.section}") for c in chunks)


def test_chunk_overlap_within_section():
    """A long section split into several chunks with 30-token overlap. Expected: consecutive chunks share a sentence; no chunk mixes sections."""
    sents = [f"Rule {i} applies to every employee in the company without exception." for i in range(40)]
    segs = [Segment(" ".join(sents), "9. Long Section", 1), Segment("Short other section text.", "10. Other", 2)]
    chunks = chunk_segments(segs, "Doc", count_tokens=approx_token_count, chunk_size=60, overlap=30)
    long = [c for c in chunks if c.section == "9. Long Section"]
    assert len(long) >= 3
    for a, b in zip(long, long[1:]):
        last_sentence = a.content.split(". ")[-1]
        assert last_sentence.rstrip(".") in b.content
    assert chunks[-1].section == "10. Other" and "Rule" not in chunks[-1].content


def test_chunker_rejects_bad_settings():
    """Chunk size below 20 or overlap >= size. Expected: ValueError."""
    segs = [Segment("text", "s", None)]
    with pytest.raises(ValueError):
        chunk_segments(segs, "Doc", chunk_size=10)
    with pytest.raises(ValueError):
        chunk_segments(segs, "Doc", chunk_size=100, overlap=100)
