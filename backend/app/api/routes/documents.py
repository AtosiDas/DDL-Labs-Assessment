"""Knowledge-base management: upload, list, inspect chunks, re-index, delete."""
from fastapi import APIRouter, File, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DbSession
from app.config import get_settings
from app.core.errors import NotFoundError, PayloadTooLargeError, UnprocessableError
from app.models import Document, DocumentChunk
from app.rag import ingestion
from app.schemas.documents import DocumentDetail, DocumentOut, IngestResponse

router = APIRouter(prefix="/api/documents", tags=["documents"])


def _to_response(result: ingestion.IngestionResult) -> IngestResponse:
    doc = DocumentOut.model_validate(result.document)
    if result.action == "failed":
        raise UnprocessableError(result.message, details={"document": doc.model_dump(mode="json")})
    return IngestResponse(action=result.action, message=result.message, document=doc)


@router.get("", response_model=list[DocumentOut])
def list_documents(db: DbSession):
    return db.scalars(select(Document).order_by(Document.uploaded_at.desc())).all()


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: int, db: DbSession):
    doc = db.scalar(
        select(Document).where(Document.id == document_id).options(selectinload(Document.chunks))
    )
    if doc is None:
        raise NotFoundError(f"Document {document_id} not found.")
    detail = DocumentDetail.model_validate(doc)
    detail.chunks.sort(key=lambda c: c.chunk_index)
    return detail


@router.post("", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
def upload_document(db: DbSession, file: UploadFile = File(...)):
    """Upload a PDF/DOCX/TXT/MD file. Uploading a file with an existing name re-indexes it
    (new version); the new content is searchable as soon as this call returns."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise PayloadTooLargeError(f"File is larger than the {get_settings().max_upload_mb} MB limit.")
    return _to_response(ingestion.ingest_bytes(db, data, file.filename or ""))


@router.post("/ingest-samples", response_model=list[IngestResponse])
def ingest_samples(db: DbSession, force: bool = Query(False, description="Re-index unchanged files too")):
    results = ingestion.ingest_directory(db, force=force)
    return [IngestResponse(action=r.action, message=r.message, document=DocumentOut.model_validate(r.document))
            for r in results]


@router.post("/{document_id}/reindex", response_model=IngestResponse)
def reindex_document(document_id: int, db: DbSession):
    return _to_response(ingestion.reindex_document(db, document_id))


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, db: DbSession):
    ingestion.delete_document(db, document_id)


@router.get("/stats/summary", tags=["documents"], include_in_schema=True)
def kb_stats(db: DbSession):
    """Quick sanity check of the vector store contents."""
    from sqlalchemy import func

    docs = db.scalar(select(func.count(Document.id))) or 0
    chunks = db.scalar(select(func.count(DocumentChunk.id))) or 0
    by_status = dict(db.execute(select(Document.status, func.count()).group_by(Document.status)).all())
    return {"documents": docs, "chunks": chunks,
            "by_status": {getattr(k, "value", k): v for k, v in by_status.items()}}
