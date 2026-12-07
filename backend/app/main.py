"""FastAPI application entry point."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text

from app.api.errors import register_exception_handlers
from app.api.routes import admin, chat, documents, employees, rag, requests
from app.config import get_settings
from app.db.session import SessionLocal, engine
from app.models import DocumentChunk
from app.rag.embeddings import get_embedder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.preload_embedding_model:
        try:  # warm the model so the first question is not slow; never block startup
            get_embedder().embed_query("warm-up")
            log.info("Embedding model ready: %s", get_embedder().name)
        except Exception as exc:  # noqa: BLE001
            log.error("Embedding model not available at startup: %s", exc)
    yield


app = FastAPI(
    title="AI Knowledge Assistant & Workflow Automation Agent",
    version="0.5.0",
    description="Internal HR / IT / Operations assistant with RAG and controlled tool calling.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
register_exception_handlers(app)
app.include_router(employees.router)
app.include_router(documents.router)
app.include_router(rag.router)
app.include_router(chat.router)
app.include_router(admin.router)
app.include_router(requests.router)


@app.get("/api/health", tags=["system"])
def health() -> dict:
    """Liveness + dependency check: database, pgvector, vector store contents, embedding model."""
    status = {"status": "ok", "database": "unknown", "pgvector": "unknown",
              "indexed_chunks": None, "embedding_backend": settings.embedding_backend,
              "embedding_model": settings.embedding_model}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            status["database"] = "ok"
            ext = conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
            status["pgvector"] = ext or "missing"
        with SessionLocal() as db:
            status["indexed_chunks"] = db.scalar(select(func.count(DocumentChunk.id)))
    except Exception as exc:  # noqa: BLE001 - health endpoint must never raise
        status.update(status="degraded", database=f"error: {exc.__class__.__name__}")
    return status
