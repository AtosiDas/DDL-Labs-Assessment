"""Section-aware chunking.

Strategy (see README "RAG approach"):
* Chunks never cross a section boundary, so every chunk has exactly one citable section.
* Within a section, text is split into sentences and packed greedily up to
  `chunk_size` tokens (counted with the embedding model's own tokenizer).
* Consecutive chunks of the same section overlap by up to `overlap` tokens of whole
  sentences, so a rule split across a chunk boundary is still retrievable.
* all-MiniLM-L6-v2 truncates input at 256 word-pieces; 180 tokens of content plus a
  ~15-token contextual header ("<doc title> — <section>") stays safely below that.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from itertools import groupby

from app.rag.types import Segment, TextChunk

TokenCounter = Callable[[str], int]

# Split after . ! ? followed by space + capital/digit, but not after "Rs." / "No." / "e.g." etc.
_ABBREV = r"(?<!\bRs\.)(?<!\bNo\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bSt\.)"
SENTENCE_SPLIT_RE = re.compile(_ABBREV + r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])")


@dataclass
class _Unit:
    text: str
    page: int | None
    tokens: int
    new_paragraph: bool


def approx_token_count(text: str) -> int:
    """Fallback when no tokenizer is available: ~1.3 word-pieces per word."""
    return max(1, round(len(text.split()) * 1.3))


def split_sentences(text: str) -> list[str]:
    if "\n" in text:  # tables / multi-line blocks: keep rows intact
        return [ln for ln in text.split("\n") if ln.strip()]
    return [s.strip() for s in SENTENCE_SPLIT_RE.split(text) if s.strip()]


def _split_long(text: str, limit: int, count: TokenCounter) -> list[str]:
    """Hard-split a single over-long sentence into word windows."""
    words, out, cur = text.split(), [], []
    for w in words:
        cur.append(w)
        if count(" ".join(cur)) > limit and len(cur) > 1:
            cur.pop()
            out.append(" ".join(cur))
            cur = [w]
    if cur:
        out.append(" ".join(cur))
    return out


def _units(segments: list[Segment], limit: int, count: TokenCounter) -> list[_Unit]:
    units: list[_Unit] = []
    for seg in segments:
        first = True
        for sent in split_sentences(seg.text):
            pieces = [sent] if count(sent) <= limit else _split_long(sent, limit, count)
            for piece in pieces:
                units.append(_Unit(piece, seg.page, count(piece), first))
                first = False
    return units


def _join(units: list[_Unit]) -> str:
    out = ""
    for i, u in enumerate(units):
        if i == 0:
            out = u.text
        else:
            out += ("\n" if u.new_paragraph else " ") + u.text
    return out


def chunk_segments(
    segments: list[Segment],
    doc_title: str,
    count_tokens: TokenCounter = approx_token_count,
    chunk_size: int = 180,
    overlap: int = 30,
) -> list[TextChunk]:
    if chunk_size < 20:
        raise ValueError("chunk_size must be >= 20 tokens")
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be >= 0 and smaller than chunk_size")

    chunks: list[TextChunk] = []
    # groupby keeps document order; a section that re-appears later becomes a new group.
    for section, group in groupby(segments, key=lambda s: s.section):
        units = _units(list(group), chunk_size, count_tokens)
        start = 0
        while start < len(units):
            end, total = start, 0
            while end < len(units) and (total + units[end].tokens <= chunk_size or end == start):
                total += units[end].tokens
                end += 1
            window = units[start:end]
            content = _join(window)
            header = f"{doc_title} — {section}" if section else doc_title
            chunks.append(TextChunk(
                chunk_index=len(chunks),
                content=content,
                embed_text=f"{header}\n{content}",
                section=section,
                page=window[0].page,
                token_count=count_tokens(content),
            ))
            if end >= len(units):
                break
            # Overlap: step back over trailing whole sentences totalling <= overlap tokens.
            back, carried = end, 0
            while back - 1 > start and carried + units[back - 1].tokens <= overlap:
                back -= 1
                carried += units[back].tokens
            start = back
    return chunks
