"""The agent loop: user message -> (LLM <-> tools)* -> grounded answer.

* Context retention: the last AGENT_HISTORY_MESSAGES chat messages are replayed to the LLM,
  so follow-ups ("and how many of those can I carry forward?") work.
* Chaining: the LLM may call several tools per step and take up to AGENT_MAX_STEPS steps.
* Failure handling: an LLM/provider failure returns a clear error message (never a
  fabricated answer); the user's message and any tool calls already made are still saved.
"""
from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.prompts import build_system_prompt
from app.agent.tools import TOOLS, ToolContext, execute_tool, tool_schemas
from app.config import get_settings
from app.core.errors import BadRequestError, NotFoundError
from app.db.base import utcnow
from app.llm.base import LLMClient, LLMError, Turn
from app.llm.factory import get_llm
from app.models import ChatMessage, Conversation, Employee, MessageRole
from app.utils.dates import today_local

log = logging.getLogger(__name__)
MAX_MESSAGE_CHARS = 2000
MAX_CALLS_PER_STEP = 6
EventSink = Callable[[str, dict], None]  # (event_name, payload) — used for SSE streaming
CONFIRM_HINT = "Please review the details above and press **Confirm** to proceed, or **Cancel**."


@dataclass
class AgentResult:
    conversation_id: str
    message_id: int
    answer: str
    sources: list[dict] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    pending_actions: list[dict] = field(default_factory=list)
    email_drafts: list[dict] = field(default_factory=list)
    error: dict | None = None


def get_or_create_conversation(db: Session, employee: Employee, conversation_id: str | None,
                               first_message: str) -> Conversation:
    if conversation_id:
        conv = db.get(Conversation, conversation_id)
        if conv is None or conv.employee_id != employee.id:  # no access to other employees' chats
            raise NotFoundError("Conversation not found.")
        return conv
    conv = Conversation(id=str(uuid.uuid4()), employee_id=employee.id, title=first_message[:80])
    db.add(conv)
    db.flush()
    return conv


def _history(db: Session, conversation_id: str, limit: int) -> list[Turn]:
    msgs = db.scalars(
        select(ChatMessage).where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.id.desc()).limit(limit)
    ).all()
    return [Turn("user" if m.role == MessageRole.USER else "assistant", text=m.content) for m in reversed(msgs)]


def _summarise_output(output: dict) -> str:
    if "error" in output:
        return f"error: {output['error']}"
    if "found" in output:
        return f"{len(output.get('results', []))} passage(s) found" if output["found"] else "no relevant passages"
    if output.get("status") == "awaiting_user_confirmation":
        return "awaiting user confirmation"
    if "balances" in output:
        return ", ".join(f"{b['leave_type']}: {b['available']:g} available" for b in output["balances"])
    if "counts" in output:
        return f"{output['counts']['leave_requests']} leave request(s), {output['counts']['tickets']} ticket(s)"
    if "draft" in output:
        return f"draft to {output['draft']['to_email']}"
    return "ok"


def run_agent_turn(
    db: Session,
    employee: Employee,
    message: str,
    conversation_id: str | None = None,
    *,
    llm: LLMClient | None = None,
    today: date | None = None,
    on_event: EventSink | None = None,
) -> AgentResult:
    """Run one user turn. If `on_event` is given, progress is reported as it happens:
    conversation -> (tool_start, tool_end)* -> token* (answer text in chunks)."""
    settings = get_settings()

    def emit(event: str, payload: dict) -> None:
        if on_event is not None:
            try:
                on_event(event, payload)
            except Exception:  # noqa: BLE001 - a broken listener must not break the turn
                log.exception("Event listener failed")

    message = (message or "").strip()
    if not message:
        raise BadRequestError("Message must not be empty.")
    if len(message) > MAX_MESSAGE_CHARS:
        raise BadRequestError(f"Message is longer than {MAX_MESSAGE_CHARS} characters.")
    today = today or today_local()
    llm = llm or get_llm()

    conv = get_or_create_conversation(db, employee, conversation_id, message)
    emit("conversation", {"conversation_id": conv.id})
    turns = _history(db, conv.id, settings.agent_history_messages)
    db.add(ChatMessage(conversation_id=conv.id, role=MessageRole.USER, content=message))
    db.flush()
    turns.append(Turn("user", text=message))

    ctx = ToolContext(db=db, employee=employee, conversation_id=conv.id, today=today,
                      user_messages=[t.text or "" for t in turns if t.role == "user"])
    system = build_system_prompt(employee, today)
    schemas = tool_schemas()
    trace: list[dict] = []
    error: dict | None = None
    answer: str | None = None

    try:
        for _step in range(settings.agent_max_steps):
            resp = llm.generate(system, turns, schemas)
            if not resp.tool_calls:
                answer = resp.text
                break
            calls = resp.tool_calls[:MAX_CALLS_PER_STEP]
            turns.append(Turn("assistant_tool_calls", tool_calls=calls, raw=resp.raw))
            results = []
            for call in calls:
                emit("tool_start", {"tool": call.name, "input": call.args})
                outcome = execute_tool(ctx, call)
                results.append((call, outcome.output))
                trace.append({
                    "tool": call.name, "input": call.args, "status": outcome.status.value,
                    "summary": _summarise_output(outcome.output),
                    "output": outcome.output if call.name != "search_knowledge_base" else
                    {k: v for k, v in outcome.output.items() if k != "results"} |
                    {"citations": [r["citation"] for r in outcome.output.get("results", [])]},
                })
                emit("tool_end", {"tool": call.name, "status": outcome.status.value,
                                  "summary": trace[-1]["summary"]})
            turns.append(Turn("tool_results", tool_results=results))
        else:
            answer = ("I could not finish this request within the allowed number of steps. "
                      "Please try rephrasing it or splitting it into smaller requests.")
    except LLMError as exc:
        log.warning("LLM failure: %s", exc.message)
        error = {"code": exc.code, "message": exc.message}
        answer = ("Sorry — the AI service is unavailable right now, so I can't answer reliably. "
                  f"({exc.message}) Please try again in a moment.")

    if not answer:
        answer = "I'm sorry, I couldn't produce an answer. Please try rephrasing your question."
    open_actions = [a for a in ctx.pending_actions if a["status"] == "pending"]
    if open_actions and error is None and "confirm" not in answer.lower():
        answer = f"{answer}\n\n{CONFIRM_HINT}"

    msg = ChatMessage(
        conversation_id=conv.id, role=MessageRole.ASSISTANT, content=answer,
        sources=ctx.sources or None,
        tool_calls=(trace + [{"tool": "pending_actions", "ids": [a["id"] for a in open_actions]}]
                    if open_actions else trace) or None,
    )
    db.add(msg)
    conv.updated_at = utcnow()
    db.commit()
    for piece in re.findall(r"\S+\s*", answer):  # answer text in word-sized chunks
        emit("token", {"text": piece})
    return AgentResult(
        conversation_id=conv.id, message_id=msg.id, answer=answer, sources=ctx.sources, tool_calls=trace,
        pending_actions=open_actions, email_drafts=ctx.email_drafts, error=error,
    )


__all__ = ["run_agent_turn", "AgentResult", "TOOLS"]
