"""Process-wide LLM client (overridable in tests)."""
from __future__ import annotations

from app.llm.base import LLMClient

_llm: LLMClient | None = None


def get_llm() -> LLMClient:
    global _llm
    if _llm is None:
        from app.llm.gemini import GeminiClient

        _llm = GeminiClient()
    return _llm


def set_llm(llm: LLMClient | None) -> None:
    global _llm
    _llm = llm
