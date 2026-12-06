"""Failure handling: LLM/provider, database, vector store and embedding failures never crash the app
or produce fabricated answers."""
import pytest
from sqlalchemy.exc import OperationalError

from app.agent.agent import run_agent_turn
from app.llm.base import LLMError, Turn
from app.llm.gemini import GeminiClient
from app.llm.scripted import ScriptedLLM, call, say
from app.models import ChatMessage, ToolCallLog
from tests.conftest import FROZEN_TODAY, H


class FakeModels:
    def __init__(self, behaviours):
        self.behaviours, self.calls = list(behaviours), 0

    def generate_content(self, **kwargs):
        self.calls += 1
        b = self.behaviours.pop(0)
        if isinstance(b, Exception):
            raise b
        return b


def gemini_with(behaviours) -> tuple[GeminiClient, FakeModels]:
    client = GeminiClient(api_key="test-key", model="gemini-test", timeout_s=1)
    models = FakeModels(behaviours)
    client._client = type("C", (), {"models": models})()
    return client, models


def api_error(code: int):
    from google.genai import errors

    return errors.APIError(code, {"error": {"code": code, "message": "mocked", "status": "MOCK"}})


def test_llm_failure_returns_clear_error_not_fabrication(db, emp):
    """The LLM provider fails mid-turn (mocked LLMError). Expected: error code returned, answer says the service is unavailable, user message still saved, no invented content."""
    llm = ScriptedLLM([LLMError("The Gemini rate limit or quota was exceeded. Please try again shortly.")])
    r = run_agent_turn(db, emp("E004"), "How many sick leaves do I have?", llm=llm, today=FROZEN_TODAY)
    assert r.error["code"] == "llm_unavailable" and "unavailable" in r.answer
    assert "10" not in r.answer  # no balance figure fabricated
    msgs = db.query(ChatMessage).filter_by(conversation_id=r.conversation_id).order_by(ChatMessage.id).all()
    assert [m.role.value for m in msgs] == ["user", "assistant"]


def test_llm_failure_after_tool_call(db, emp):
    """LLM fails after a tool already ran. Expected: tool call still logged, error reported, no answer invented from the tool output."""
    llm = ScriptedLLM([call("get_leave_balance"), LLMError("The language model is unavailable right now (ReadTimeout).")])
    r = run_agent_turn(db, emp("E004"), "balance?", llm=llm, today=FROZEN_TODAY)
    assert r.error and r.tool_calls[0]["tool"] == "get_leave_balance"
    assert db.query(ToolCallLog).filter_by(conversation_id=r.conversation_id).count() == 1


def test_chat_api_reports_llm_failure(client, scripted):
    """POST /api/chat while the provider is down. Expected: HTTP 200 with error.code=llm_unavailable and an honest answer (the UI shows it with a retry button)."""
    scripted([LLMError("The Gemini API key was rejected. Check GEMINI_API_KEY.")])
    body = client.post("/api/chat", headers=H("E004"), json={"message": "hi"}).json()
    assert body["error"]["code"] == "llm_unavailable" and "key was rejected" in body["answer"]


def test_gemini_missing_api_key():
    """GeminiClient with no API key configured. Expected: LLMError telling the user to set GEMINI_API_KEY (no network call)."""
    with pytest.raises(LLMError, match="GEMINI_API_KEY is not configured"):
        GeminiClient(api_key="", model="x").generate("sys", [Turn("user", text="hi")], [])


def test_gemini_rate_limit_retried_then_reported(monkeypatch):
    """Gemini returns HTTP 429 twice (mocked SDK). Expected: one retry, then LLMError about rate limit/quota."""
    monkeypatch.setattr("app.llm.gemini.time.sleep", lambda s: None)
    client, models = gemini_with([api_error(429), api_error(429)])
    with pytest.raises(LLMError, match="rate limit or quota"):
        client.generate("sys", [Turn("user", text="hi")], [])
    assert models.calls == 2


def test_gemini_transient_error_recovers(monkeypatch):
    """Gemini returns 503 once, then a valid answer. Expected: retried transparently and the answer returned."""
    from google.genai import types

    monkeypatch.setattr("app.llm.gemini.time.sleep", lambda s: None)
    ok = types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=[types.Part.from_text(text="Hello Neha")]))])
    client, models = gemini_with([api_error(503), ok])
    resp = client.generate("sys", [Turn("user", text="hi")], [])
    assert resp.text == "Hello Neha" and models.calls == 2


def test_gemini_bad_key_and_empty_response():
    """Gemini returns 401, and separately an empty response with no candidates. Expected: LLMError 'key was rejected' / 'no answer' — never an empty or fake answer."""
    from google.genai import types

    client, _ = gemini_with([api_error(401)])
    with pytest.raises(LLMError, match="key was rejected"):
        client.generate("sys", [Turn("user", text="hi")], [])
    client, _ = gemini_with([types.GenerateContentResponse(candidates=[])])
    with pytest.raises(LLMError, match="no answer"):
        client.generate("sys", [Turn("user", text="hi")], [])


def test_gemini_parses_function_calls():
    """Gemini response containing a function call part. Expected: parsed into a ToolCall with name and args (model message kept for the next turn)."""
    from google.genai import types

    resp = types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[
        types.Part.from_function_call(name="get_leave_balance", args={"leave_type": "casual"})]))])
    client, _ = gemini_with([resp])
    out = client.generate("sys", [Turn("user", text="balance?")], [])
    assert out.tool_calls[0].name == "get_leave_balance" and out.tool_calls[0].args == {"leave_type": "casual"}
    assert out.raw is not None


def test_database_error_inside_tool(db, emp, monkeypatch):
    """The database fails while get_leave_balance runs (mocked OperationalError). Expected: tool returns an error result (not fake numbers), chat turn completes and is saved."""
    def boom(*a, **k):
        raise OperationalError("SELECT", {}, Exception("connection lost"))
    monkeypatch.setattr("app.services.leave_service.get_leave_balance_summary", boom)
    llm = ScriptedLLM([call("get_leave_balance"), say("The database is temporarily unavailable.")])
    r = run_agent_turn(db, emp("E004"), "balance?", llm=llm, today=FROZEN_TODAY)
    out = r.tool_calls[0]
    assert out["status"] == "error" and "database is temporarily unavailable" in out["output"]["error"]
    assert db.get(ChatMessage, r.message_id) is not None


def test_vector_store_error_inside_search(db, emp, monkeypatch):
    """Vector search fails (mocked VectorStoreError). Expected: search tool returns an error telling the model the system is unavailable; no sources; no crash."""
    from app.rag.retriever import VectorStoreError

    def boom(*a, **k):
        raise VectorStoreError("Search failed: OperationalError")
    monkeypatch.setattr("app.rag.retriever.search", boom)
    llm = ScriptedLLM([call("search_knowledge_base", query="hotel limit"), say("Search is unavailable right now.")])
    r = run_agent_turn(db, emp("E004"), "hotel limit?", llm=llm, today=FROZEN_TODAY)
    assert r.tool_calls[0]["status"] == "error" and r.sources == []
    assert "temporarily unavailable" in r.tool_calls[0]["output"]["hint"]


def test_embedding_failure_on_upload(client, monkeypatch):
    """Embedding model unavailable during upload. Expected: 422 with the document recorded as failed (visible in the Documents page), not a 500."""
    from app.rag import ingestion
    from app.rag.embeddings import EmbeddingError

    class Broken:
        dim, name = 384, "broken"
        def count_tokens(self, t): return len(t.split())
        def embed_documents(self, t): raise EmbeddingError("Could not load embedding model")
        def embed_query(self, t): raise EmbeddingError("Could not load embedding model")
    monkeypatch.setattr(ingestion, "get_embedder", lambda: Broken())
    r = client.post("/api/documents", files={"file": ("Notice.md", b"# Notice\n\n## 1. A\n\nText here.\n", "text/markdown")})
    assert r.status_code == 422
    doc = r.json()["error"]["details"]["document"]
    assert doc["status"] == "failed" and "embedding model" in doc["error_message"]
    client.delete(f"/api/documents/{doc['id']}")


def test_unhandled_error_returns_500_json(client, monkeypatch):
    """An unexpected exception inside an endpoint. Expected: 500 with the uniform JSON error body, no stack trace leaked."""
    def boom(*a, **k):
        raise RuntimeError("secret internal detail")
    monkeypatch.setattr("app.api.routes.chat.run_agent_turn", boom)
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/chat", headers=H("E004"), json={"message": "hi"})
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"
    assert "secret internal detail" not in r.text
