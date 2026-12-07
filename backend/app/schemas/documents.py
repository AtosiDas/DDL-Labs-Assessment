from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_name: str
    title: str
    file_type: str
    status: str
    chunk_count: int
    version: int
    error_message: str | None
    uploaded_at: datetime
    indexed_at: datetime | None


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    chunk_index: int
    section: str | None
    page: int | None
    token_count: int
    content: str


class DocumentDetail(DocumentOut):
    chunks: list[ChunkOut] = []


class IngestResponse(BaseModel):
    action: str = Field(description="created | updated | unchanged | failed")
    message: str
    document: DocumentOut


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    threshold: float | None = Field(default=None, ge=-1.0, le=1.0)
    include_below_threshold: bool = Field(
        default=False, description="Debug: also return top-k chunks scoring below the threshold"
    )


class RetrievedChunkOut(BaseModel):
    chunk_id: int
    document_id: int
    document_name: str
    document_title: str
    section: str | None
    page: int | None
    content: str
    score: float
    above_threshold: bool
    vector_rank: int | None = None
    keyword_rank: int | None = None
    rrf_score: float = 0.0
    document_uploaded_at: str | None = None
    citation: str


class SearchResponse(BaseModel):
    query: str
    top_k: int
    threshold: float
    answerable: bool = Field(description="True if at least one chunk scored above the threshold")
    results: list[RetrievedChunkOut]
