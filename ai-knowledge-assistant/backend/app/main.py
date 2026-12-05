"""FastAPI application entry point."""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_settings
from app.db.session import engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()

app = FastAPI(
    title="AI Knowledge Assistant & Workflow Automation Agent",
    version="0.1.0",
    description="Internal HR / IT / Operations assistant with RAG and controlled tool calling.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["system"])
def health() -> dict:
    """Liveness + dependency check (database and pgvector extension)."""
    status = {"status": "ok", "database": "unknown", "pgvector": "unknown"}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            status["database"] = "ok"
            ext = conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
            status["pgvector"] = ext or "missing"
    except Exception as exc:  # noqa: BLE001 - health endpoint must never raise
        status.update(status="degraded", database=f"error: {exc.__class__.__name__}")
    return status
