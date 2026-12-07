"""Hybrid retrieval over pgvector + Postgres full-text search.

1. Vector search: top-N chunks by cosine similarity (HNSW index).
2. Keyword search: top-N chunks by ts_rank_cd over a tsvector of section + content (GIN index).
   Catches exact terms ("pro-rated", "carry forward", "Rs. 5,000") that a small embedding
   model blurs, and vocabulary mismatches ("allotted" vs "entitled") partly via stemming.
3. Reciprocal Rank Fusion (k=60) merges both rankings into one order.
4. Answerability gate: the query is answerable only if the best cosine similarity among the
   candidates reaches SIMILARITY_THRESHOLD. Keyword hits alone never make a query answerable
   (an unrelated question can still share words like "office"). For answerable queries, chunks
   are kept if their cosine is within SIMILARITY_FLOOR_MARGIN of the threshold.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.errors import BadRequestError, ServiceUnavailableError
from app.models import Document, DocumentChunk, DocumentStatus
from app.rag.embeddings import Embedder, get_embedder

MAX_QUERY_CHARS = 1000
RRF_K = 60
_WORD_RE = re.compile(r"[a-z0-9]+")


class VectorStoreError(ServiceUnavailableError):
    code = "vector_store_unavailable"


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    document_name: str  # original file name
    document_title: str
    section: str | None
    page: int | None
    content: str
    score: float  # cosine similarity; higher is more relevant
    above_threshold: bool
    vector_rank: int | None = None
    keyword_rank: int | None = None
    rrf_score: float = 0.0
    document_uploaded_at: str | None = None  # metadata: when this version of the document was uploaded

    @property
    def citation(self) -> str:
        parts = [self.document_title]
        if self.section:
            parts.append(self.section)
        if self.page:
            parts.append(f"page {self.page}")
        return ", ".join(parts)

    def to_dict(self) -> dict:
        return {**asdict(self), "citation": self.citation}


def _or_tsquery(query: str) -> str | None:
    """'How many casual leaves?' -> 'how | many | casual | leaves' (to_tsquery stems and drops stopwords)."""
    words = list(dict.fromkeys(w for w in _WORD_RE.findall(query.lower()) if len(w) > 1))
    return " | ".join(words[:30]) if words else None


def search(
    db: Session,
    query: str,
    *,
    top_k: int | None = None,
    threshold: float | None = None,
    include_below_threshold: bool = False,
    hybrid: bool | None = None,
    embedder: Embedder | None = None,
) -> list[RetrievedChunk]:
    settings = get_settings()
    query = (query or "").strip()
    if not query:
        raise BadRequestError("Query must not be empty.")
    if len(query) > MAX_QUERY_CHARS:
        raise BadRequestError(f"Query is longer than {MAX_QUERY_CHARS} characters.")
    top_k = top_k or settings.retrieval_top_k
    if not 1 <= top_k <= 20:
        raise BadRequestError("top_k must be between 1 and 20.")
    threshold = settings.effective_similarity_threshold if threshold is None else threshold
    hybrid = settings.hybrid_search if hybrid is None else hybrid
    n_candidates = max(settings.retrieval_candidates, top_k)

    qvec = (embedder or get_embedder()).embed_query(query)
    distance = DocumentChunk.embedding.cosine_distance(qvec)
    indexed = Document.status == DocumentStatus.INDEXED
    try:
        vec_ids = db.scalars(
            select(DocumentChunk.id).join(Document).where(indexed).order_by(distance).limit(n_candidates)
        ).all()
        kw_ids: list[int] = []
        tsq_text = _or_tsquery(query) if hybrid else None
        if tsq_text:
            tsq = func.to_tsquery("english", tsq_text)
            rank = func.ts_rank_cd(DocumentChunk.search_vector, tsq)
            kw_ids = db.scalars(
                select(DocumentChunk.id).join(Document)
                .where(indexed, DocumentChunk.search_vector.op("@@")(tsq))
                .order_by(rank.desc()).limit(n_candidates)
            ).all()

        vec_rank = {cid: i + 1 for i, cid in enumerate(vec_ids)}
        kw_rank = {cid: i + 1 for i, cid in enumerate(kw_ids)}
        candidate_ids = list(dict.fromkeys([*vec_ids, *kw_ids]))
        if not candidate_ids:
            return []
        rows = db.execute(
            select(DocumentChunk, Document, distance.label("distance"))
            .join(Document).where(DocumentChunk.id.in_(candidate_ids))
        ).all()
    except SQLAlchemyError as exc:  # caller's savepoint / session handles rollback
        raise VectorStoreError(f"Search failed: {exc.__class__.__name__}") from exc

    scored: list[RetrievedChunk] = []
    for chunk, doc, dist in rows:
        vr, kr = vec_rank.get(chunk.id), kw_rank.get(chunk.id)
        rrf = (1 / (RRF_K + vr) if vr else 0.0) + (1 / (RRF_K + kr) if kr else 0.0)
        scored.append(RetrievedChunk(
            chunk_id=chunk.id, document_id=doc.id, document_name=doc.original_name,
            document_title=doc.title, section=chunk.section, page=chunk.page, content=chunk.content,
            score=round(1.0 - float(dist), 4), above_threshold=False,
            vector_rank=vr, keyword_rank=kr, rrf_score=round(rrf, 6),
            document_uploaded_at=doc.uploaded_at.isoformat() if doc.uploaded_at else None,
        ))
    scored.sort(key=lambda r: (r.rrf_score, r.score), reverse=True)

    answerable = max(r.score for r in scored) >= threshold
    floor = threshold - settings.similarity_floor_margin
    results = []
    for r in scored:
        r.above_threshold = answerable and r.score >= floor
        if r.above_threshold or include_below_threshold:
            results.append(r)
        if len(results) >= top_k:
            break
    return results
