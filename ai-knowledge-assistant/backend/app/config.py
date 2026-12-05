"""Application settings, loaded from environment variables / the root .env file."""
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> project root is two levels above "app"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
SAMPLE_DOCS_DIR = PROJECT_ROOT / "sample_documents"

# Cosine-similarity cut-offs differ per embedding backend (different score scales).
DEFAULT_THRESHOLDS = {"sentence-transformers": 0.30, "hashing": 0.18}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    database_url: str = "postgresql+psycopg://ddl:ddl_password@localhost:5433/ddl_assistant"

    # LLM
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: int = 30

    # Embeddings
    # "sentence-transformers" (default, real model) | "hashing" (deterministic, tests/offline only)
    embedding_backend: str = "sentence-transformers"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384
    preload_embedding_model: bool = True

    # RAG — see README "RAG approach" for the reasoning behind these values.
    chunk_size_tokens: int = 180
    chunk_overlap_tokens: int = 30
    retrieval_top_k: int = 5
    # Empty -> per-backend default below (calibrated with `python -m app.rag.evaluate`).
    similarity_threshold: float | None = None
    max_upload_mb: int = 10

    # App
    upload_dir: str = "./data/uploads"
    cors_origins: str = "http://localhost:5173"

    @field_validator("similarity_threshold", mode="before")
    @classmethod
    def _blank_threshold_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @property
    def effective_similarity_threshold(self) -> float:
        if self.similarity_threshold is not None:
            return self.similarity_threshold
        return DEFAULT_THRESHOLDS.get(self.embedding_backend, 0.30)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_dir)
        return p if p.is_absolute() else (BACKEND_DIR / p).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
