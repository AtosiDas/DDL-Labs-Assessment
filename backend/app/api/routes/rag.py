"""Retrieval-only endpoint for checking RAG quality (no LLM involved)."""
from fastapi import APIRouter

from app.api.deps import DbSession
from app.config import get_settings
from app.rag import retriever
from app.schemas.documents import SearchRequest, SearchResponse

router = APIRouter(prefix="/api/rag", tags=["rag"])


@router.post("/search", response_model=SearchResponse)
def search(req: SearchRequest, db: DbSession):
    s = get_settings()
    top_k = req.top_k or s.retrieval_top_k
    threshold = s.effective_similarity_threshold if req.threshold is None else req.threshold
    results = retriever.search(
        db, req.query, top_k=top_k, threshold=threshold, include_below_threshold=req.include_below_threshold
    )
    return SearchResponse(
        query=req.query,
        top_k=top_k,
        threshold=threshold,
        answerable=any(r.above_threshold for r in results),
        results=[r.to_dict() for r in results],
    )
