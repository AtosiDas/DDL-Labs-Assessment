"""Ingestion: file bytes -> parse -> chunk -> embed -> pgvector, with safe re-ingestion.

Re-ingestion without restart: the retriever queries the database on every request,
so a committed re-index is visible immediately. The swap is atomic — old chunks are
deleted and new ones inserted in the same transaction — so questions asked during a
re-index see either the old version or the new one, never a half-built index. If
re-indexing an existing document fails, the previous version stays searchable.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import SAMPLE_DOCS_DIR, get_settings
from app.core.errors import NotFoundError, PayloadTooLargeError, UnprocessableError, UnsupportedMediaError
from app.db.base import utcnow
from app.models import Document, DocumentChunk, DocumentStatus
from app.rag.chunker import chunk_segments
from app.rag.embeddings import Embedder, EmbeddingError, get_embedder
from app.rag.parsers import SUPPORTED_TYPES, DocumentParseError, file_type_of, parse_document

log = logging.getLogger(__name__)


@dataclass
class IngestionResult:
    document: Document
    action: str  # "created" | "updated" | "unchanged" | "failed"
    message: str


def safe_filename(name: str) -> str:
    name = Path(name).name  # drop any client-supplied directories
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip(" .")
    return name[:200] or "document"


def validate_upload(filename: str, data: bytes) -> str:
    """Return the normalised file type or raise a 4xx AppError."""
    if not filename:
        raise UnprocessableError("A file name is required.")
    ftype = file_type_of(filename)
    if ftype not in SUPPORTED_TYPES:
        raise UnsupportedMediaError(
            f"Unsupported file type '.{ftype}'. Upload one of: {', '.join(sorted(SUPPORTED_TYPES))}."
        )
    if not data:
        raise UnprocessableError("The uploaded file is empty.")
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise PayloadTooLargeError(f"File is larger than the {get_settings().max_upload_mb} MB limit.")
    return ftype


def ingest_bytes(
    db: Session,
    data: bytes,
    original_name: str,
    *,
    force: bool = False,
    embedder: Embedder | None = None,
) -> IngestionResult:
    settings = get_settings()
    original_name = safe_filename(original_name)
    ftype = validate_upload(original_name, data)
    content_hash = hashlib.sha256(data).hexdigest()

    existing = db.scalar(select(Document).where(Document.original_name == original_name))
    if existing and not force and existing.content_hash == content_hash and existing.status == DocumentStatus.INDEXED:
        return IngestionResult(existing, "unchanged", "Document is unchanged; existing index kept.")

    # Keep the raw file so it can be re-indexed later (e.g. after changing chunk settings).
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    stored = settings.upload_path / f"{content_hash[:12]}_{original_name}"
    stored.write_bytes(data)

    try:
        parsed = parse_document(data, original_name)
        emb = embedder or get_embedder()
        chunks = chunk_segments(
            parsed.segments,
            parsed.title,
            count_tokens=emb.count_tokens,
            chunk_size=settings.chunk_size_tokens,
            overlap=settings.chunk_overlap_tokens,
        )
        vectors = emb.embed_documents([c.embed_text for c in chunks])
    except (DocumentParseError, EmbeddingError) as exc:
        db.rollback()
        return _record_failure(db, existing, original_name, ftype, content_hash, str(stored), exc)

    # Atomic swap of the document's chunks.
    doc = existing or Document(original_name=original_name)
    is_update = existing is not None
    doc.stored_path = str(stored)
    doc.title = parsed.title[:255]
    doc.file_type = ftype
    doc.content_hash = content_hash
    doc.status = DocumentStatus.INDEXED
    doc.chunk_count = len(chunks)
    doc.error_message = None
    doc.uploaded_at = utcnow()
    doc.indexed_at = utcnow()
    if is_update:
        doc.version += 1
        db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    else:
        db.add(doc)
    db.flush()
    db.add_all(
        DocumentChunk(
            document_id=doc.id,
            chunk_index=c.chunk_index,
            content=c.content,
            section=(c.section or None) and c.section[:255],
            page=c.page,
            token_count=c.token_count,
            embedding=v,
        )
        for c, v in zip(chunks, vectors)
    )
    db.commit()
    db.refresh(doc)
    action = "updated" if is_update else "created"
    log.info("Indexed %s (%s): %d chunks, version %d", original_name, action, len(chunks), doc.version)
    return IngestionResult(doc, action, f"Indexed {len(chunks)} chunks.")


def _record_failure(db, existing, original_name, ftype, content_hash, stored_path, exc) -> IngestionResult:
    log.warning("Ingestion failed for %s: %s", original_name, exc)
    if existing is not None and existing.status == DocumentStatus.INDEXED:
        # Keep serving the previous version; just record the error.
        existing.error_message = f"Re-index failed ({exc}); previous version {existing.version} is still active."
        db.commit()
        return IngestionResult(existing, "failed", existing.error_message)
    doc = existing or Document(original_name=original_name)
    doc.stored_path = stored_path
    doc.title = doc.title if existing else Path(original_name).stem
    doc.file_type = ftype
    doc.content_hash = content_hash
    doc.status = DocumentStatus.FAILED
    doc.chunk_count = 0
    doc.error_message = str(exc)
    if existing is None:
        db.add(doc)
    db.commit()
    db.refresh(doc)
    return IngestionResult(doc, "failed", str(exc))


def reindex_document(db: Session, document_id: int) -> IngestionResult:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError(f"Document {document_id} not found.")
    path = Path(doc.stored_path)
    if not path.is_file():
        raise NotFoundError(f"Stored file for document {document_id} is missing; please upload it again.")
    return ingest_bytes(db, path.read_bytes(), doc.original_name, force=True)


def delete_document(db: Session, document_id: int) -> None:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError(f"Document {document_id} not found.")
    stored = Path(doc.stored_path)
    db.delete(doc)  # chunks are removed by ON DELETE CASCADE
    db.commit()
    try:
        stored.unlink(missing_ok=True)
    except OSError as exc:  # the index entry is gone either way
        log.warning("Could not remove stored file %s: %s", stored, exc)


def ingest_directory(db: Session, directory: Path = SAMPLE_DOCS_DIR, *, force: bool = False) -> list[IngestionResult]:
    """Ingest every supported file directly inside `directory` (not sub-folders; README.md skipped)."""
    results = []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.name.lower() == "readme.md":
            continue
        if file_type_of(path.name) not in SUPPORTED_TYPES:
            continue
        results.append(ingest_bytes(db, path.read_bytes(), path.name, force=force))
    return results
