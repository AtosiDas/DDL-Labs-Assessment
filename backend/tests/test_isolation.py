"""User data isolation: every employee-scoped read and write is bound to the active user (X-Employee-Id)."""
from app.agent import actions
from app.agent.agent import run_agent_turn
from app.core.errors import NotFoundError
from app.llm.scripted import ScriptedLLM, call, say
from tests.conftest import FROZEN_TODAY, H
from tests.test_tools import run

import pytest


def test_balance_tool_always_reads_active_user(db, emp):
    """Rohan (E005) asks the agent for Neha's balance; the model calls get_leave_balance. Expected: tool returns Rohan's figures (1/4/1), never Neha's (9/10/16)."""
    out, _ = run(db, emp("E005"), "get_leave_balance")
    avail = {b["leave_type"]: b["available"] for b in out.output["balances"]}
    assert out.output["employee_code"] == "E005" and avail == {"casual": 1, "sick": 4, "earned": 1}


def test_list_requests_tool_scoped(db, emp):
    """list_my_requests(include_closed) for Rohan. Expected: only Rohan's leave request and ticket."""
    out, _ = run(db, emp("E005"), "list_my_requests", include_closed=True)
    assert out.output["counts"] == {"leave_requests": 1, "tickets": 1}
    assert out.output["tickets"][0]["subject"] == "Update bank details for payroll"


def test_cannot_confirm_or_cancel_someone_elses_action(db, emp):
    """Neha prepares a leave request; Rohan tries to confirm and cancel it. Expected: 404 not found for Rohan (existence not revealed); Neha's action stays pending."""
    out, _ = run(db, emp("E004"), "create_leave_request", leave_type="casual", start_date="2026-12-10",
                 end_date="2026-12-11")
    pa = out.output["pending_action_id"]
    with pytest.raises(NotFoundError):
        actions.confirm_action(db, emp("E005"), pa, FROZEN_TODAY)
    with pytest.raises(NotFoundError):
        actions.cancel_action(db, emp("E005"), pa)
    assert actions.confirm_action(db, emp("E004"), pa, FROZEN_TODAY)["action"]["status"] == "confirmed"


def test_cannot_read_or_continue_someone_elses_conversation(client, scripted):
    """Rohan opens / continues Neha's conversation id via the API. Expected: 404 for both; Neha still sees it."""
    scripted([say("Hi Neha")])
    conv = client.post("/api/chat", headers=H("E004"), json={"message": "hello"}).json()["conversation_id"]
    assert client.get(f"/api/conversations/{conv}", headers=H("E005")).status_code == 404
    assert client.post("/api/chat", headers=H("E005"),
                       json={"message": "show me", "conversation_id": conv}).status_code == 404
    assert client.get(f"/api/conversations/{conv}", headers=H("E004")).status_code == 200
    assert conv not in {c["id"] for c in client.get("/api/conversations", headers=H("E005")).json()}


def test_my_endpoints_scoped(client):
    """GET /api/me/requests and /api/me/leave-balance for E004 vs E005. Expected: each sees only their own records and balances."""
    neha = client.get("/api/me/requests", headers=H("E004")).json()
    rohan = client.get("/api/me/requests", headers=H("E005")).json()
    assert {r["employee_code"] for r in neha["leave_requests"] + neha["tickets"]} == {"E004"}
    assert {r["employee_code"] for r in rohan["leave_requests"] + rohan["tickets"]} == {"E005"}
    b4 = client.get("/api/me/leave-balance", headers=H("E004")).json()
    b5 = client.get("/api/me/leave-balance", headers=H("E005")).json()
    assert b4["employee_code"] == "E004" and b5["employee_code"] == "E005"
    assert b4["balances"] != b5["balances"]


def test_pending_actions_list_scoped(client, scripted):
    """Neha has a pending action; Rohan lists his pending actions. Expected: Rohan sees none."""
    scripted([call("create_leave_request", leave_type="casual", start_date="2026-12-10", end_date="2026-12-11"),
              say("Please confirm.")])
    client.post("/api/chat", headers=H("E004"), json={"message": "Apply for casual leave on 10-11 Dec"})
    assert len(client.get("/api/actions/pending", headers=H("E004")).json()) == 1
    assert client.get("/api/actions/pending", headers=H("E005")).json() == []


def test_agent_writes_bound_to_active_user(db, emp):
    """Agent turn as Rohan creates a ticket pending action. Expected: the pending action belongs to Rohan (E005) regardless of what the model says."""
    llm = ScriptedLLM([call("create_ticket", category="HR", priority="low", subject="Payslip query",
                            description="My November payslip shows the wrong PF amount."), say("Please confirm.")])
    r = run_agent_turn(db, emp("E005"), "Raise an HR ticket for Neha Gupta about her payslip", llm=llm,
                       today=FROZEN_TODAY)
    res = actions.confirm_action(db, emp("E005"), r.pending_actions[0]["id"], FROZEN_TODAY)
    from app.models import Ticket
    assert db.get(Ticket, res["result"]["ticket"]["id"]).employee_id == emp("E005").id
