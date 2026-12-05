"""Chat with the agent, confirm/cancel pending actions, read own conversations."""
from fastapi import APIRouter, Query
from sqlalchemy import select

from app.agent import actions
from app.agent.agent import run_agent_turn
from app.api.deps import CurrentEmployee, DbSession
from app.core.errors import NotFoundError
from app.models import Conversation, PendingAction, PendingActionStatus
from app.schemas.chat import (
    ActionResponse, ChatRequest, ChatResponse, ConversationDetail, ConversationOut, MessageOut,
)
from app.utils.dates import today_local

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, employee: CurrentEmployee, db: DbSession):
    """Send a message to the agent. Returns the answer, cited sources, the tools it called, and any
    write actions waiting for confirmation. If the LLM provider fails, `error` is set and `answer`
    explains it — the API never returns a fabricated answer."""
    r = run_agent_turn(db, employee, req.message, req.conversation_id)
    return ChatResponse(
        conversation_id=r.conversation_id, message_id=r.message_id, answer=r.answer, sources=r.sources,
        tool_calls=r.tool_calls, pending_actions=r.pending_actions, email_drafts=r.email_drafts, error=r.error,
    )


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
