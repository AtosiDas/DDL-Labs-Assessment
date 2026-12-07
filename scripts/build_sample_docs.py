"""Render the Markdown sources in scripts/sample_docs_src/ into the sample knowledge base.

The documents are deliberately produced in different formats so the ingestion
pipeline is exercised for every supported type (PDF, DOCX, TXT, MD).

Usage (from the project root):
    pip install reportlab python-docx
    python scripts/build_sample_docs.py
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "scripts" / "sample_docs_src"
OUT = ROOT / "sample_documents"
DEMO_OUT = OUT / "demo_upload"  # NOT ingested at startup; uploaded live during the demo

# source stem -> (output format, output directory)
TARGETS: dict[str, tuple[str, Path]] = {
    "Leave_Policy": ("pdf", OUT),
    "Travel_and_Reimbursement_Policy": ("docx", OUT),
    "IT_Usage_Policy": ("md", OUT),
    "Code_of_Conduct": ("txt", OUT),
    "Onboarding_Guide": ("pdf", OUT),
    "Office_Facilities_FAQ": ("md", OUT),  # contains the prompt-injection test payload
    "Work_From_Home_Policy": ("pdf", DEMO_OUT),
}


# ---------------------------------------------------------------- parsing
@dataclass
class Block:
    kind: str  # title | meta | h2 | para | bullets | table
    text: str = ""
    items: list = field(default_factory=list)


def parse_markdown(md: str) -> list[Block]:
    blocks: list[Block] = []
    lines = md.splitlines()
    i = 0
    seen_title = False
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if line.startswith("# "):
            blocks.append(Block("title", line[2:].strip()))
            seen_title = True
        elif line.startswith("## "):
            blocks.append(Block("h2", line[3:].strip()))
        elif line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(lines[i][2:].strip())
                i += 1
            blocks.append(Block("bullets", items=items))
            continue
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(cells)
                i += 1
            blocks.append(Block("table", items=rows))
            continue
        else:
            kind = "meta" if seen_title and blocks and blocks[-1].kind == "title" else "para"
            blocks.append(Block(kind, line.strip()))
        i += 1
    return blocks


# ---------------------------------------------------------------- writers
def write_md(src: Path, dest: Path) -> None:
    shutil.copyfile(src, dest)


def write_txt(blocks: list[Block], dest: Path) -> None:
    out: list[str] = []
    for b in blocks:
        if b.kind == "title":
            out += [b.text.upper(), "=" * len(b.text), ""]
        elif b.kind == "h2":
            out += ["", b.text, "-" * len(b.text)]
        elif b.kind in ("meta", "para"):
            out += [b.text, ""]
        elif b.kind == "bullets":
            out += [f"  * {it}" for it in b.items] + [""]
        elif b.kind == "table":
            widths = [max(len(r[c]) for r in b.items) for c in range(len(b.items[0]))]
            for r in b.items:
                out.append("  " + " | ".join(cell.ljust(w) for cell, w in zip(r, widths)))
            out.append("")
    dest.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def write_docx(blocks: list[Block], dest: Path) -> None:
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    for b in blocks:
        if b.kind == "title":
            doc.add_heading(b.text, level=0)
        elif b.kind == "meta":
            p = doc.add_paragraph()
            run = p.add_run(b.text)
            run.italic = True
            run.font.size = Pt(9)
        elif b.kind == "h2":
            doc.add_heading(b.text, level=1)
        elif b.kind == "para":
            doc.add_paragraph(b.text)
        elif b.kind == "bullets":
            for it in b.items:
                doc.add_paragraph(it, style="List Bullet")
        elif b.kind == "table":
            t = doc.add_table(rows=len(b.items), cols=len(b.items[0]))
            t.style = "Table Grid"
            for r, row in enumerate(b.items):
                for c, cell in enumerate(row):
                    t.cell(r, c).text = cell
                    if r == 0:
                        for run in t.cell(r, c).paragraphs[0].runs:
                            run.bold = True
            doc.add_paragraph()
    doc.save(dest)


def write_pdf(blocks: list[Block], dest: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    styles = {
        "title": ParagraphStyle("t", parent=ss["Title"], fontSize=20, spaceAfter=6),
        "meta": ParagraphStyle("m", parent=ss["Normal"], fontSize=8.5, textColor=colors.HexColor("#555555"),
                               spaceAfter=10, alignment=1),
        "h2": ParagraphStyle("h", parent=ss["Heading2"], fontSize=13, spaceBefore=10, spaceAfter=4),
        "para": ParagraphStyle("p", parent=ss["BodyText"], fontSize=10.5, leading=14.5, spaceAfter=5),
        "cell": ParagraphStyle("c", parent=ss["BodyText"], fontSize=9.5, leading=12),
    }

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    title_text = next((b.text for b in blocks if b.kind == "title"), "")

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(20 * mm, 12 * mm, f"Acme Corp India Pvt. Ltd. - {title_text}")
        canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, f"Page {doc_.page}")
        canvas.restoreState()

    story = []
    for b in blocks:
        if b.kind in ("title", "meta", "h2", "para"):
            story.append(Paragraph(esc(b.text), styles[b.kind]))
        elif b.kind == "bullets":
            story.append(ListFlowable(
                [ListItem(Paragraph(esc(it), styles["para"]), leftIndent=12) for it in b.items],
                bulletType="bullet", start="-", leftIndent=12))
        elif b.kind == "table":
            data = [[Paragraph(f"<b>{esc(c)}</b>" if r == 0 else esc(c), styles["cell"]) for c in row]
                    for r, row in enumerate(b.items)]
            t = Table(data, hAlign="LEFT", repeatRows=1)
            t.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#999999")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF7")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story += [t, Spacer(1, 8)]

    SimpleDocTemplate(str(dest), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                      topMargin=18 * mm, bottomMargin=20 * mm, title=title_text,
                      author="Acme Corp India Pvt. Ltd.").build(story, onFirstPage=footer, onLaterPages=footer)


# ---------------------------------------------------------------- main
def main() -> None:
    OUT.mkdir(exist_ok=True)
    DEMO_OUT.mkdir(exist_ok=True)
    for stem, (fmt, out_dir) in TARGETS.items():
        src = SRC / f"{stem}.md"
        dest = out_dir / f"{stem}.{fmt}"
        blocks = parse_markdown(src.read_text(encoding="utf-8"))
        if fmt == "md":
            write_md(src, dest)
        elif fmt == "txt":
            write_txt(blocks, dest)
        elif fmt == "docx":
            write_docx(blocks, dest)
        elif fmt == "pdf":
            write_pdf(blocks, dest)
        print(f"  {dest.relative_to(ROOT)}")
    print("Sample documents built.")


if __name__ == "__main__":
    main()
