"""Chat with the agent (plain JSON or SSE streaming), confirm/cancel pending actions,
read own conversations."""
import json
import logging
import queue
import threading

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.agent import actions
from app.agent.agent import AgentResult, run_agent_turn
from app.api.deps import CurrentEmployee, DbSession
from app.config import get_settings
from app.core.errors import AppError, NotFoundError
from app.db.session import SessionLocal
from app.models import Conversation, Employee, PendingAction, PendingActionStatus
from app.schemas.chat import (
    ActionResponse, ChatRequest, ChatResponse, ConversationDetail, ConversationOut, MessageOut,
)
from app.utils.dates import today_local

router = APIRouter(prefix="/api", tags=["chat"])
log = logging.getLogger(__name__)


def _to_response(r: AgentResult) -> ChatResponse:
    return ChatResponse(
        conversation_id=r.conversation_id, message_id=r.message_id, answer=r.answer, sources=r.sources,
        tool_calls=r.tool_calls, pending_actions=r.pending_actions, email_drafts=r.email_drafts, error=r.error,
    )


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, employee: CurrentEmployee, db: DbSession):
    """Send a message to the agent. Returns the answer, cited sources, the tools it called, and any
    write actions waiting for confirmation. If the LLM provider fails, `error` is set and `answer`
    explains it — the API never returns a fabricated answer."""
    return _to_response(run_agent_turn(db, employee, req.message, req.conversation_id))


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/chat/stream")
def chat_stream(req: ChatRequest, employee: CurrentEmployee):
    """Same as POST /api/chat, but streamed as Server-Sent Events so the UI can show progress:

    * `conversation` {conversation_id}
    * `tool_start`   {tool, input}          — the agent decided to call a tool
    * `tool_end`     {tool, status, summary} — result of that call
    * `token`        {text}                 — answer text, in word-sized chunks
    * `done`         {…full ChatResponse…}  — final payload (sources, pending actions, …)
    * `error`        {code, message, status} — request-level failure (e.g. unknown conversation)

    Tool events are emitted in real time as the agent works; the answer text is generated in
    full (so it can be checked and stored) and then streamed in chunks.
    """
    employee_id = employee.id
    events: queue.Queue = queue.Queue()
    end = object()

    def worker() -> None:
        with SessionLocal() as db:  # the request's session must not be shared across threads
            try:
                emp = db.get(Employee, employee_id)
                result = run_agent_turn(db, emp, req.message, req.conversation_id,
                                        on_event=lambda e, d: events.put((e, d)))
                events.put(("done", _to_response(result).model_dump(mode="json")))
            except AppError as exc:
                db.rollback()
                events.put(("error", {"code": exc.code, "message": exc.message, "status": exc.status_code}))
            except Exception:  # noqa: BLE001
                db.rollback()
                log.exception("Streaming chat failed")
                events.put(("error", {"code": "internal_error", "message": "Something went wrong on our side.",
                                      "status": 500}))
            finally:
                events.put(end)

    threading.Thread(target=worker, daemon=True, name="agent-stream").start()
    s = get_settings()
    max_wait = s.llm_timeout_seconds * (s.agent_max_steps + 1) + 30

    def stream():
        while True:
            try:
                item = events.get(timeout=max_wait)
            except queue.Empty:
                yield _sse("error", {"code": "timeout", "message": "The assistant took too long to respond.",
                                     "status": 504})
                return
            if item is end:
                return
            yield _sse(*item)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/actions/{action_id}/confirm", response_model=ActionResponse)
def confirm(action_id: str, employee: CurrentEmployee, db: DbSession):
    """Human-in-the-loop: execute a pending write action (leave request / ticket). Only the
    employee who owns the action can confirm it; it is re-validated before writing."""
    return actions.confirm_action(db, employee, action_id, today_local())


@router.post("/actions/{action_id}/cancel", response_model=ActionResponse)
def cancel(action_id: str, employee: CurrentEmployee, db: DbSession):
    return actions.cancel_action(db, employee, action_id)


@router.get("/actions/pending", response_model=list[dict])
def my_pending_actions(employee: CurrentEmployee, db: DbSession):
    rows = db.scalars(select(PendingAction).where(
        PendingAction.employee_id == employee.id, PendingAction.status == PendingActionStatus.PENDING,
    ).order_by(PendingAction.created_at.desc())).all()
    return [actions.pending_action_to_dict(p) for p in rows]


@router.get("/conversations", response_model=list[ConversationOut])
def my_conversations(employee: CurrentEmployee, db: DbSession, limit: int = Query(20, ge=1, le=100)):
    return db.scalars(select(Conversation).where(Conversation.employee_id == employee.id)
                      .order_by(Conversation.updated_at.desc()).limit(limit)).all()


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: str, employee: CurrentEmployee, db: DbSession):
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.employee_id != employee.id:
        raise NotFoundError("Conversation not found.")
    pending = db.scalars(select(PendingAction).where(PendingAction.conversation_id == conv.id)
                         .order_by(PendingAction.created_at)).all()
    return ConversationDetail(
        id=conv.id, title=conv.title, created_at=conv.created_at, updated_at=conv.updated_at,
        messages=[MessageOut(id=m.id, role=m.role.value, content=m.content, sources=m.sources,
                             tool_calls=m.tool_calls, created_at=m.created_at) for m in conv.messages],
        pending_actions=[actions.pending_action_to_dict(p) for p in pending],
    )
