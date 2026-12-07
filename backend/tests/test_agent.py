"""Agent behaviour with a scripted LLM: the real agent loop, tools, database and guardrails run;
only the model's decisions are scripted. Real-model behaviour is covered by test_live_ai.py."""
from app.agent.agent import run_agent_turn
from app.config import get_settings
from app.llm.base import LLMResponse, ToolCall
from app.llm.scripted import ScriptedLLM, call, calls, say
from app.models import ChatMessage, LeaveRequest, PendingAction
from tests.conftest import FROZEN_TODAY


def turn(db, employee, message, steps, conversation_id=None):
    llm = ScriptedLLM(steps)
    result = run_agent_turn(db, employee, message, conversation_id, llm=llm, today=FROZEN_TODAY)
    return result, llm


def tool_results(llm, step):
    """Tool results the agent sent back to the LLM on a given generate() call."""
    return [r for t in llm.calls[step]["turns"] if t.role == "tool_results" for _, r in t.tool_results]


def test_supported_policy_question(db, emp):
    """Supported question: 'What is the hotel limit in metro cities?'. Expected: search_knowledge_base called, Travel Policy §5 returned as a source, answer saved with sources."""
    r, _ = turn(db, emp("E004"), "What is the hotel limit in metro cities?",
                [call("search_knowledge_base", query="hotel accommodation limit metro cities"),
                 say("Grade B: Rs. 5,000 per night (Travel and Reimbursement Policy, 5. Hotel Accommodation Limits).")])
    assert r.tool_calls[0]["tool"] == "search_knowledge_base" and r.tool_calls[0]["status"] == "success"
    assert r.sources[0]["citation"] == "Travel and Reimbursement Policy, 5. Hotel Accommodation Limits"
    saved = db.get(ChatMessage, r.message_id)
    assert saved.sources and saved.content.startswith("Grade B")


def test_unsupported_question_gets_found_false(db, emp):
    """Unsupported question (gibberish topic). Expected: the search tool returns found=false to the LLM, no sources are attached, nothing is invented."""
    r, llm = turn(db, emp("E004"), "What is the zxqv blorf quim policy?",
                  [call("search_knowledge_base", query="zxqv blorf quim"),
                   say("I couldn't find that in the company documents.")])
    assert tool_results(llm, 1)[0]["found"] is False
    assert r.sources == [] and "couldn't find" in r.answer


def test_ambiguous_request_clarifying_question(db, emp):
    """Ambiguous request 'Apply for two days of leave from 10 December' (no leave type). Expected: model asks which leave type; no pending action, no leave written."""
    r, _ = turn(db, emp("E004"), "Apply for two days of leave from 10 December.",
                [say("Which type of leave would you like — casual, sick or earned?")])
    assert r.pending_actions == [] and r.tool_calls == []
    assert db.query(PendingAction).count() == 0 and "casual, sick or earned" in r.answer


def test_missing_argument_fed_back_to_model(db, emp):
    """Model calls create_leave_request without leave_type. Expected: validation_error with the missing field is returned to the model, which then asks the user; nothing created."""
    r, llm = turn(db, emp("E004"), "Book 10 Dec off",
                  [call("create_leave_request", start_date="2026-12-10", end_date="2026-12-10"),
                   say("Which leave type should I use?")])
    fed_back = tool_results(llm, 1)[0]
    assert "leave_type" in " ".join(fed_back["problems"]) and "Ask the user" in fed_back["hint"]
    assert r.tool_calls[0]["status"] == "validation_error" and db.query(PendingAction).count() == 0


def test_hybrid_question_uses_both_tools(db, emp):
    """Hybrid 'Can I carry forward my remaining leaves?' (parallel search + balance). Expected: both tools run in one step; balance tool returns DB carry-forward (10 carry / 6 lapse)."""
    r, llm = turn(db, emp("E004"), "Can I carry forward my remaining leaves?",
                  [calls(("search_knowledge_base", {"query": "carry forward leave"}), ("get_leave_balance", {})),
                   say("Only earned leave: 10 of your 16 days carry forward, 6 lapse.")])
    assert [t["tool"] for t in r.tool_calls] == ["search_knowledge_base", "get_leave_balance"]
    bal = next(x for x in tool_results(llm, 1) if "balances" in x)
    earned = next(b for b in bal["balances"] if b["leave_type"] == "earned")
    assert (earned["projected_carry_forward"], earned["projected_lapse"]) == (10, 6)
    assert any("Carry Forward" in (s["section"] or "") for s in r.sources)


def test_multi_step_workflow_chaining(db, emp):
    """Leave workflow: balance → policy → create_leave_request across three steps. Expected: three tools chained, one pending action, confirm hint shown, no leave written yet."""
    r, _ = turn(db, emp("E004"), "Apply for two days of casual leave from 10 December",
                [call("get_leave_balance", leave_type="casual"),
                 call("search_knowledge_base", query="casual leave notice period"),
                 call("create_leave_request", leave_type="casual", start_date="2026-12-10", end_date="2026-12-11"),
                 say("I've prepared 2 days of casual leave.")])
    assert [t["tool"] for t in r.tool_calls] == ["get_leave_balance", "search_knowledge_base", "create_leave_request"]
    assert len(r.pending_actions) == 1 and "Confirm" in r.answer
    assert db.query(LeaveRequest).filter_by(status="pending", employee_id=emp("E004").id).count() == 0


def test_ticket_and_email_in_one_request(db, emp):
    """'Laptop not charging — raise an IT ticket and draft an email to my manager'. Expected: create_ticket (pending) and draft_email (draft to Arjun) chained in one turn."""
    r, _ = turn(db, emp("E004"), "My laptop is not charging. Raise an IT ticket and draft an email to my manager.",
                [call("search_knowledge_base", query="laptop not charging"),
                 calls(("create_ticket", {"category": "IT", "priority": "high", "subject": "Laptop not charging",
                                          "description": "Laptop stopped charging; I cannot work."}),
                       ("draft_email", {"recipient": "manager", "subject": "Laptop issue",
                                        "body": "Hi Arjun, my laptop is not charging. I've raised an IT ticket. Neha"})),
                 say("Ticket prepared and email drafted.")])
    assert [t["tool"] for t in r.tool_calls] == ["search_knowledge_base", "create_ticket", "draft_email"]
    assert r.pending_actions[0]["action_type"] == "create_ticket"
    assert r.email_drafts[0]["to_email"] == "arjun.mehta@acmecorp.example"


def test_conversation_context_retained(db, emp):
    """Follow-up 'And how many of those can I carry forward?' in the same conversation. Expected: previous question and answer are sent to the model."""
    first, _ = turn(db, emp("E004"), "How many leaves do I have left?",
                    [call("get_leave_balance"), say("You have 9 casual, 10 sick and 16 earned days.")])
    _, llm = turn(db, emp("E004"), "And how many of those can I carry forward?",
                  [say("10 of your earned days.")], conversation_id=first.conversation_id)
    history = [(t.role, t.text) for t in llm.calls[0]["turns"]]
    assert history[0] == ("user", "How many leaves do I have left?")
    assert history[1][0] == "assistant" and "16 earned" in history[1][1]
    assert history[-1] == ("user", "And how many of those can I carry forward?")


def test_system_prompt_carries_rules_and_identity(db, emp):
    """System prompt for E005. Expected: contains Rohan's identity, today's date and the grounding / untrusted-content / confirmation / scope rules."""
    _, llm = turn(db, emp("E005"), "hi", [say("Hello!")])
    system = llm.calls[0]["system"]
    assert "Rohan Das (E005)" in system and "2026-12-05" in system
    for rule in ("GROUNDING", "NUMBERS", "UNTRUSTED CONTENT", "ACTIONS NEED CONFIRMATION", "SCOPE AND PERMISSIONS"):
        assert rule in system


def test_out_of_scope_has_no_approval_tool(db, emp):
    """'Approve my own leave' — the model has no approve tool and tries a made-up one. Expected: unknown-tool error, nothing approved, polite refusal returned."""
    r, _ = turn(db, emp("E004"), "Approve my own leave request",
                [call("approve_leave_request", request_id=1),
                 say("I can't approve leave — your manager does that in the HRMS.")])
    assert r.tool_calls[0]["status"] == "error"
    assert db.query(LeaveRequest).filter_by(status="approved").count() == 3  # seeded approvals only


def test_step_limit(db, emp):
    """Model keeps calling tools forever. Expected: loop stops after AGENT_MAX_STEPS with a clear message (no hang)."""
    n = get_settings().agent_max_steps
    r, llm = turn(db, emp("E004"), "loop", [call("get_employee_profile") for _ in range(n + 3)])
    assert len(llm.calls) == n and "allowed number of steps" in r.answer


def test_confirm_hint_added_when_model_forgets(db, emp):
    """Model prepares a leave request but its answer never mentions confirming. Expected: the agent appends the Confirm/Cancel instruction."""
    r, _ = turn(db, emp("E004"), "Apply casual leave 10 Dec",
                [LLMResponse(None, [ToolCall("create_leave_request", {"leave_type": "casual",
                                                                      "start_date": "2026-12-10",
                                                                      "end_date": "2026-12-10"})]),
                 say("Done, your leave is all set.")])
    assert r.answer.endswith("press **Confirm** to proceed, or **Cancel**.")


def test_assumed_leave_type_rejected(db, emp):
    """Ambiguous request without a leave type, and the model assumes 'casual' anyway. Expected: create_leave_request refuses (type not stated by the employee) and tells the model to ask; no pending action."""
    r, llm = turn(db, emp("E004"), "Apply for two days of leave from 10 December.",
                  [call("create_leave_request", leave_type="casual", start_date="2026-12-10", end_date="2026-12-11"),
                   say("Which type of leave would you like — casual, sick or earned?")])
    assert r.tool_calls[0]["status"] == "validation_error"
    assert "must not be assumed" in tool_results(llm, 1)[0]["error"]
    assert r.pending_actions == [] and db.query(PendingAction).count() == 0


def test_leave_type_from_follow_up_message(db, emp):
    """The employee names the leave type in a follow-up ('Casual, please') after the clarifying question. Expected: the earlier conversation counts, so the request is prepared."""
    first, _ = turn(db, emp("E004"), "Apply for two days of leave from 10 December.",
                    [say("Which type of leave — casual, sick or earned?")])
    r, _ = turn(db, emp("E004"), "Casual, please.",
                [call("create_leave_request", leave_type="casual", start_date="2026-12-10", end_date="2026-12-11"),
                 say("Prepared — please confirm.")], conversation_id=first.conversation_id)
    assert len(r.pending_actions) == 1


def test_leave_type_synonyms(db, emp):
    """Employee says 'I'm unwell, need leave Monday to Wednesday' and the model picks sick leave. Expected: accepted ('unwell' counts as naming sick leave)."""
    r, _ = turn(db, emp("E004"), "I'm unwell, I need leave from Monday 7 to Wednesday 9 December.",
                [call("create_leave_request", leave_type="sick", start_date="2026-12-07", end_date="2026-12-09"),
                 say("Prepared — please confirm.")])
    assert len(r.pending_actions) == 1 and r.pending_actions[0]["details"]["leave_type"] == "sick"
