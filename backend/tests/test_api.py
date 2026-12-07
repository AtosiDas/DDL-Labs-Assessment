"""API endpoints, including invalid input and uniform error responses."""
import json

from app.config import get_settings
from app.llm.scripted import call, say
from tests.conftest import H


def err(resp) -> dict:
    body = resp.json()
    assert set(body) == {"error"} and {"code", "message", "details"} <= set(body["error"]), body
    return body["error"]


def test_health(client):
    """GET /api/health. Expected: 200 with database ok, pgvector version and indexed chunk count."""
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and r["database"] == "ok" and r["pgvector"] not in ("missing", "unknown")
    assert r["indexed_chunks"] > 0


def test_employees_and_me(client):
    """GET /api/employees and /api/me as E004. Expected: 6 employees with managers; /me returns Neha Gupta."""
    emps = client.get("/api/employees").json()
    assert len(emps) == 6 and {e["employee_code"] for e in emps} >= {"E004", "E005", "E006"}
    me = client.get("/api/me", headers=H("E004")).json()
    assert me["full_name"] == "Neha Gupta" and me["manager_name"] == "Arjun Mehta"


def test_missing_and_unknown_employee(client):
    """Employee-scoped endpoint without X-Employee-Id, and with an unknown code. Expected: 401 unauthorized and 404 not_found in the uniform error shape."""
    r = client.get("/api/me/leave-balance")
    assert r.status_code == 401 and err(r)["code"] == "unauthorized"
    r = client.get("/api/me", headers=H("E999"))
    assert r.status_code == 404 and err(r)["code"] == "not_found"


def test_leave_balance_endpoint(client):
    """GET /api/me/leave-balance?leave_type=earned as E004. Expected: one row — 16 available, 10 carry forward, 6 lapse."""
    r = client.get("/api/me/leave-balance?leave_type=earned", headers=H("E004")).json()
    assert len(r["balances"]) == 1
    b = r["balances"][0]
    assert (b["available"], b["projected_carry_forward"], b["projected_lapse"]) == (16, 10, 6)


def test_invalid_query_parameters(client):
    """Invalid filters: leave_type=vacation, status=maybe, year=1800. Expected: 422 validation_error naming the field."""
    for url in ("/api/me/leave-balance?leave_type=vacation", "/api/me/leave-requests?status=maybe",
                "/api/me/leave-balance?year=1800"):
        r = client.get(url, headers=H("E004"))
        assert r.status_code == 422 and err(r)["code"] == "validation_error", url


def test_document_upload_validation(client):
    """Upload an .exe, an empty .txt, a corrupt .pdf and an oversized file. Expected: 415, 422, 422 (document marked failed), 413."""
    r = client.post("/api/documents", files={"file": ("tool.exe", b"MZ\x00", "application/octet-stream")})
    assert r.status_code == 415 and err(r)["code"] == "unsupported_file_type"
    r = client.post("/api/documents", files={"file": ("empty.txt", b"", "text/plain")})
    assert r.status_code == 422
    r = client.post("/api/documents", files={"file": ("broken.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 422 and err(r)["details"]["document"]["status"] == "failed"
    client.delete(f"/api/documents/{err(r)['details']['document']['id']}")
    s = get_settings()
    old, s.max_upload_mb = s.max_upload_mb, 0
    try:
        r = client.post("/api/documents", files={"file": ("big.txt", b"x" * 10, "text/plain")})
        assert r.status_code == 413
    finally:
        s.max_upload_mb = old


def test_document_upload_list_detail_delete(client):
    """Upload a Markdown file, list it, view its chunks, re-index, delete. Expected: 201 created → listed as indexed → chunks with sections → v2 → 204 → 404."""
    r = client.post("/api/documents", files={"file": ("Pet_Policy.md", b"# Pet Policy\n\n## 1. Rules\n\nDogs are "
                                                                     b"allowed in the office on Fridays.\n", "text/markdown")})
    assert r.status_code == 201 and r.json()["action"] == "created"
    doc_id = r.json()["document"]["id"]
    assert any(d["id"] == doc_id and d["status"] == "indexed" for d in client.get("/api/documents").json())
    detail = client.get(f"/api/documents/{doc_id}").json()
    assert any(c["section"] == "1. Rules" and "Dogs are allowed" in c["content"] for c in detail["chunks"])
    assert client.post(f"/api/documents/{doc_id}/reindex").json()["document"]["version"] == 2
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/documents/{doc_id}").status_code == 404


def test_rag_search_endpoint(client):
    """POST /api/rag/search for hotel limits; and with an empty query. Expected: Travel Policy §5 cited; empty query → 422."""
    r = client.post("/api/rag/search", json={"query": "hotel accommodation limit metro cities", "top_k": 3}).json()
    assert r["answerable"] and r["results"][0]["citation"] == "Travel and Reimbursement Policy, 5. Hotel Accommodation Limits"
    assert client.post("/api/rag/search", json={"query": ""}).status_code == 422


def test_chat_endpoint_contract(client, scripted):
    """POST /api/chat (scripted LLM calls get_leave_balance). Expected: answer, conversation_id, tool_calls with status/summary, error=null."""
    scripted([call("get_leave_balance"), say("You have 9 casual, 10 sick and 16 earned days.")])
    r = client.post("/api/chat", headers=H("E004"), json={"message": "How many leaves do I have left?"})
    body = r.json()
    assert r.status_code == 200 and body["error"] is None and body["conversation_id"]
    assert body["tool_calls"][0]["tool"] == "get_leave_balance" and body["tool_calls"][0]["status"] == "success"
    assert "casual: 9 available" in body["tool_calls"][0]["summary"]


def test_chat_invalid_input(client):
    """POST /api/chat with empty message, 2001-char message, missing body, no employee. Expected: 422, 422, 422, 401."""
    assert client.post("/api/chat", headers=H("E004"), json={"message": ""}).status_code == 422
    assert client.post("/api/chat", headers=H("E004"), json={"message": "x" * 2001}).status_code == 422
    assert client.post("/api/chat", headers=H("E004")).status_code == 422
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401


def test_confirm_and_cancel_endpoints(client, scripted):
    """Chat prepares a leave request → POST confirm; confirm again; confirm unknown id. Expected: 200 with ✅ message, then 409 conflict, then 404."""
    scripted([call("create_leave_request", leave_type="casual", start_date="2026-12-10", end_date="2026-12-11"),
              say("Prepared — please confirm.")])
    pa = client.post("/api/chat", headers=H("E004"), json={"message": "Apply for casual leave on 10-11 Dec"}).json()["pending_actions"][0]
    r = client.post(f"/api/actions/{pa['id']}/confirm", headers=H("E004"))
    assert r.status_code == 200 and r.json()["message"].startswith("✅")
    r = client.post(f"/api/actions/{pa['id']}/confirm", headers=H("E004"))
    assert r.status_code == 409 and err(r)["code"] == "conflict"
    assert client.post("/api/actions/nope/cancel", headers=H("E004")).status_code == 404


def test_my_requests_and_admin_endpoints(client):
    """GET /api/me/requests, /api/admin/stats, /api/admin/leave-requests?status=pending, /api/admin/tickets?category=IT. Expected: seeded data returned with correct filters."""
    mine = client.get("/api/me/requests", headers=H("E004")).json()
    assert {len(mine["leave_requests"]), len(mine["tickets"])} == {2, 1}
    stats = client.get("/api/admin/stats").json()
    assert stats["employees"] == 6 and stats["leave_requests"]["pending"] == 2
    pending = client.get("/api/admin/leave-requests?status=pending").json()
    assert {p["employee_code"] for p in pending} == {"E002", "E003"}
    assert {t["category"] for t in client.get("/api/admin/tickets?category=IT").json()} == {"IT"}


def test_tool_call_log_endpoint(client, scripted):
    """Chat with one tool call, then GET /api/admin/tool-calls?employee_code=E004. Expected: the call listed with input, output, status and duration."""
    scripted([call("get_employee_profile"), say("You are in IT.")])
    client.post("/api/chat", headers=H("E004"), json={"message": "Which department am I in?"})
    log = client.get("/api/admin/tool-calls?employee_code=E004").json()
    assert log[0]["tool_name"] == "get_employee_profile" and log[0]["status"] == "success"
    assert log[0]["output"]["department"] == "IT" and log[0]["duration_ms"] is not None


def test_streaming_chat_events(client, scripted):
    """POST /api/chat/stream. Expected: SSE events in order conversation → tool_start → tool_end → token… → done (with full payload)."""
    scripted([call("get_leave_balance"), say("You have 9 casual days.")])
    events = []
    with client.stream("POST", "/api/chat/stream", headers=H("E004"), json={"message": "balance?"}) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        ev = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                events.append((ev, json.loads(line[6:])))
    names = [e for e, _ in events]
    assert names[:3] == ["conversation", "tool_start", "tool_end"] and names[-1] == "done"
    assert "".join(d["text"] for e, d in events if e == "token") == "You have 9 casual days."
    assert events[-1][1]["tool_calls"][0]["tool"] == "get_leave_balance"
