"""Human-in-the-loop write actions.

Write tools never touch business tables. They store a PendingAction (validated payload +
summary). Only POST /api/actions/{id}/confirm — a deliberate user click, not the LLM —
executes it, after re-validating under a row lock.
"""
from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.db.base import utcnow
from app.models import (
    ChatMessage, Conversation, Employee, LeaveType, MessageRole, PendingAction, PendingActionStatus, ToolCallStatus,
)
from app.agent.logging import log_tool_call
from app.services import email_service, leave_service, ticket_service
from app.utils.dates import fmt_date

log = logging.getLogger(__name__)
Executor = Callable[[Session, Employee, dict, date], tuple[dict, str]]


def create_pending_action(db: Session, *, conversation_id: str, employee: Employee, action_type: str,
                          payload: dict, summary: str) -> PendingAction:
    pa = PendingAction(
        id=str(uuid.uuid4()), conversation_id=conversation_id, employee_id=employee.id,
        action_type=action_type, payload=payload, summary=summary, status=PendingActionStatus.PENDING,
        expires_at=utcnow() + timedelta(minutes=get_settings().pending_action_ttl_minutes),
    )
    db.add(pa)
    db.flush()
    return pa


def pending_action_to_dict(pa: PendingAction) -> dict:
    return {
        "id": pa.id, "action_type": pa.action_type, "summary": pa.summary, "details": pa.payload,
        "status": pa.status.value, "result": pa.result,
        "expires_at": pa.expires_at.isoformat() if pa.expires_at else None,
        "conversation_id": pa.conversation_id,
    }


# ------------------------------------------------------------------ executors
def _exec_leave(db: Session, employee: Employee, payload: dict, today: date) -> tuple[dict, str]:
    req = leave_service.create_leave_request(db, employee, payload, today)
    bal = leave_service.get_leave_balance_summary(db, employee.id, year=req.start_date.year,
                                                  leave_type=LeaveType(payload["leave_type"]))[0]
    result: dict = {"leave_request": leave_service.leave_request_to_dict(req), "balance_after": bal}
    span = fmt_date(req.start_date) if req.start_date == req.end_date else \
        f"{fmt_date(req.start_date)} – {fmt_date(req.end_date)}"
    msg = (f"✅ Leave request #{req.id} submitted: {float(req.num_days):g} day(s) of {req.leave_type.value} leave, "
           f"{span}. Status: pending manager approval. Your available {req.leave_type.value} balance is now "
           f"{bal['available']:g} day(s).")
    try:  # §7 step 3: notification email draft to the manager (draft only, never sent)
        draft = email_service.leave_notification_draft(employee, req)
        row = email_service.save_draft(db, employee, draft, "leave_request", req.id)
        result["email_draft"] = {**draft, "id": row.id}
        msg += f" A notification email draft to {draft['to_name']} has been prepared (not sent)."
    except AppError as exc:
        result["email_draft_error"] = exc.message
    return result, msg


def _exec_ticket(db: Session, employee: Employee, payload: dict, today: date) -> tuple[dict, str]:
    t = ticket_service.create_ticket(db, employee, payload)
    msg = (f"✅ Ticket {t.ticket_number} created ({t.category.value}, {t.priority.value} priority): "
           f"\"{t.subject}\". Status: open.")
    return {"ticket": ticket_service.ticket_to_dict(t)}, msg


EXECUTORS: dict[str, Executor] = {
    "create_leave_request": _exec_leave,
    "create_ticket": _exec_ticket,
}


# ------------------------------------------------------------------ confirm / cancel
def _load_owned(db: Session, employee: Employee, action_id: str, lock: bool = True) -> PendingAction:
    stmt = select(PendingAction).where(PendingAction.id == action_id)
    pa = db.scalar(stmt.with_for_update() if lock else stmt)
    if pa is None or pa.employee_id != employee.id:  # same error either way: don't reveal others' actions
        raise NotFoundError("This action was not found.")
    return pa


def _add_assistant_message(db: Session, conversation_id: str, text: str, tool_calls: list | None = None) -> None:
    db.add(ChatMessage(conversation_id=conversation_id, role=MessageRole.ASSISTANT, content=text,
                       tool_calls=tool_calls))
    conv = db.get(Conversation, conversation_id)
    if conv is not None:
        conv.updated_at = utcnow()


def confirm_action(db: Session, employee: Employee, action_id: str, today: date) -> dict:
    pa = _load_owned(db, employee, action_id)
    if pa.status != PendingActionStatus.PENDING:
        raise ConflictError(f"This action is already {pa.status.value}.")
    if pa.expires_at <= utcnow():
        pa.status, pa.resolved_at = PendingActionStatus.EXPIRED, utcnow()
        db.commit()
        raise ConflictError("This confirmation has expired. Please ask the assistant again.")

    executor = EXECUTORS.get(pa.action_type)
    if executor is None:
        raise ConflictError(f"Unsupported action type '{pa.action_type}'.")
    started = time.perf_counter()
    try:
        result, message = executor(db, employee, pa.payload, today)
    except AppError as exc:  # business rule failed at execution time (e.g. balance changed)
        db.rollback()
        pa = _load_owned(db, employee, action_id)
        pa.status, pa.resolved_at = PendingActionStatus.FAILED, utcnow()
        pa.result = {"error": exc.message, **exc.details}
        log_tool_call(db, pa.conversation_id, employee.id, f"execute:{pa.action_type}", pa.payload,
                      pa.result, ToolCallStatus.VALIDATION_ERROR, exc.message, started)
        _add_assistant_message(db, pa.conversation_id, f"❌ Could not complete the action: {exc.message}")
        db.commit()
        raise

    pa.status, pa.resolved_at, pa.result = PendingActionStatus.CONFIRMED, utcnow(), result
    log_tool_call(db, pa.conversation_id, employee.id, f"execute:{pa.action_type}", pa.payload, result,
                  ToolCallStatus.SUCCESS, None, started)
    _add_assistant_message(db, pa.conversation_id, message,
                           [{"tool": f"execute:{pa.action_type}", "status": "success", "output": result}])
    db.commit()
    return {"action": pending_action_to_dict(pa), "message": message, "result": result}


def cancel_action(db: Session, employee: Employee, action_id: str) -> dict:
    pa = _load_owned(db, employee, action_id)
    if pa.status != PendingActionStatus.PENDING:
        raise ConflictError(f"This action is already {pa.status.value}.")
    pa.status, pa.resolved_at = PendingActionStatus.CANCELLED, utcnow()
    log_tool_call(db, pa.conversation_id, employee.id, f"cancel:{pa.action_type}", pa.payload,
                  {"cancelled": True}, ToolCallStatus.SUCCESS, None, time.perf_counter())
    message = "Cancelled — nothing was created."
    _add_assistant_message(db, pa.conversation_id, message)
    db.commit()
    return {"action": pending_action_to_dict(pa), "message": message, "result": None}
