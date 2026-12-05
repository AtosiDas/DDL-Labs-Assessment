"""Embedding backends.

* SentenceTransformerEmbedder — the real model (all-MiniLM-L6-v2, 384-d, runs locally on CPU).
* HashingEmbedder — deterministic feature-hashing of words/bigrams. Lexical only; used by the
  automated tests and for offline plumbing checks. Never use it for the demo.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from typing import Protocol

from app.config import get_settings
from app.core.errors import ServiceUnavailableError

log = logging.getLogger(__name__)


class EmbeddingError(ServiceUnavailableError):
    code = "embedding_unavailable"


class Embedder(Protocol):
    dim: int
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...
    def count_tokens(self, text: str) -> int: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str, expected_dim: int):
        self.name = model_name
        self.dim = expected_dim
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    try:
                        from sentence_transformers import SentenceTransformer

                        log.info("Loading embedding model %s ...", self.name)
                        model = SentenceTransformer(self.name, device="cpu")
                    except Exception as exc:  # network, missing package, corrupt cache ...
                        raise EmbeddingError(f"Could not load embedding model '{self.name}': {exc}") from exc
                    get_dim = getattr(model, "get_embedding_dimension", None) or \
                        model.get_sentence_embedding_dimension  # renamed in sentence-transformers 6
                    actual = get_dim()
                    if actual != self.dim:
                        raise EmbeddingError(
                            f"Model '{self.name}' produces {actual}-d vectors but EMBEDDING_DIM={self.dim}. "
                            "Change the model or the column dimension (migration) to match."
                        )
                    self._model = model
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load()
        try:
            vecs = model.encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
        except Exception as exc:
            raise EmbeddingError(f"Embedding failed: {exc}") from exc
        return [v.tolist() for v in vecs]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    def count_tokens(self, text: str) -> int:
        return len(self._load().tokenizer.tokenize(text))


class HashingEmbedder:
    _TOKEN_RE = re.compile(r"[a-z0-9]+")
    _STOP = frozenset("a an the of to and or in on for is are be by with as at from that this it my i".split())

    def __init__(self, dim: int = 384):
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _features(self, text: str) -> list[str]:
        words = [w for w in self._TOKEN_RE.findall(text.lower()) if w not in self._STOP]
        return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for f in self._features(text):
            h = int.from_bytes(hashlib.md5(f.encode()).digest()[:8], "little")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def count_tokens(self, text: str) -> int:
        return max(1, round(len(text.split()) * 1.3))


_embedder: Embedder | None = None
_embedder_lock = threading.Lock()


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        with _embedder_lock:
            if _embedder is None:
                s = get_settings()
                if s.embedding_backend == "hashing":
                    log.warning("Using HashingEmbedder (lexical, for tests/offline only).")
                    _embedder = HashingEmbedder(s.embedding_dim)
                elif s.embedding_backend == "sentence-transformers":
                    _embedder = SentenceTransformerEmbedder(s.embedding_model, s.embedding_dim)
                else:
                    raise EmbeddingError(f"Unknown EMBEDDING_BACKEND '{s.embedding_backend}'.")
    return _embedder


def set_embedder(embedder: Embedder | None) -> None:
    """Override the process-wide embedder (used by tests)."""
    global _embedder
    _embedder = embedder
