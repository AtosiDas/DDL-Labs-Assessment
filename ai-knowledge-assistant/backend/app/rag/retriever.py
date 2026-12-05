"""Vector retrieval over pgvector (cosine similarity, HNSW index)."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.errors import BadRequestError, ServiceUnavailableError
from app.models import Document, DocumentChunk, DocumentStatus
from app.rag.embeddings import Embedder, get_embedder

MAX_QUERY_CHARS = 1000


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
    score: float  # cosine similarity in [-1, 1]; higher is more relevant
    above_threshold: bool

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


def search(
    db: Session,
    query: str,
    *,
    top_k: int | None = None,
    threshold: float | None = None,
    include_below_threshold: bool = False,
    embedder: Embedder | None = None,
) -> list[RetrievedChunk]:
    """Top-k chunks by cosine similarity. Chunks below `threshold` are dropped unless
    `include_below_threshold` is set (used by the debug endpoint / evaluation)."""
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

    qvec = (embedder or get_embedder()).embed_query(query)
    distance = DocumentChunk.embedding.cosine_distance(qvec).label("distance")
    stmt = (
        select(DocumentChunk, Document, distance)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.status == DocumentStatus.INDEXED)
        .order_by(distance)
        .limit(top_k)
    )
    try:
        rows = db.execute(stmt).all()
    except SQLAlchemyError as exc:
        db.rollback()
        raise VectorStoreError(f"Vector search failed: {exc.__class__.__name__}") from exc

    results = []
    for chunk, doc, dist in rows:
        score = round(1.0 - float(dist), 4)
        ok = score >= threshold
        if ok or include_below_threshold:
            results.append(RetrievedChunk(
                chunk_id=chunk.id, document_id=doc.id, document_name=doc.original_name,
                document_title=doc.title, section=chunk.section, page=chunk.page,
                content=chunk.content, score=score, above_threshold=ok,
            ))
    return results
