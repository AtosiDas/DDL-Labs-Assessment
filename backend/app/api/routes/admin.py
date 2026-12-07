"""Admin / activity views across all employees.

No authentication in this demo — in production these routes would sit behind an admin role.
"""
from datetime import timedelta

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import DbSession
from app.db.base import utcnow
from app.models import (
    Conversation, Document, DocumentChunk, Employee, LeaveRequest, LeaveStatus, LeaveType, Ticket, TicketCategory,
    TicketPriority, TicketStatus, ToolCallLog, ToolCallStatus,
)
from app.schemas.chat import ToolCallLogOut
from app.schemas.requests import AdminStats, EmailDraftOut, LeaveRequestOut, TicketOut
from app.services import query_service

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _counts(db, column) -> dict:
    return {getattr(k, "value", k): v for k, v in db.execute(select(column, func.count()).group_by(column)).all()}


@router.get("/stats", response_model=AdminStats)
def stats(db: DbSession):
    """Summary numbers for the admin dashboard header."""
    since = utcnow() - timedelta(hours=24)
    calls_24h = db.scalar(select(func.count(ToolCallLog.id)).where(ToolCallLog.created_at >= since)) or 0
    failed_24h = db.scalar(select(func.count(ToolCallLog.id)).where(
        ToolCallLog.created_at >= since,
        ToolCallLog.status.in_([ToolCallStatus.ERROR, ToolCallStatus.VALIDATION_ERROR]),
    )) or 0
    return AdminStats(
        documents=_counts(db, Document.status),
        chunks=db.scalar(select(func.count(DocumentChunk.id))) or 0,
        leave_requests=_counts(db, LeaveRequest.status),
        tickets=_counts(db, Ticket.status),
        tool_calls={"last_24h": calls_24h, "failed_or_rejected_last_24h": failed_24h,
                    "total": db.scalar(select(func.count(ToolCallLog.id))) or 0},
        employees=db.scalar(select(func.count(Employee.id))) or 0,
        conversations=db.scalar(select(func.count(Conversation.id))) or 0,
    )


@router.get("/leave-requests", response_model=list[LeaveRequestOut])
def all_leave_requests(db: DbSession, status: LeaveStatus | None = Query(None),
                       leave_type: LeaveType | None = Query(None), limit: int = Query(200, ge=1, le=500)):
    return query_service.list_leave_requests(db, status=status, leave_type=leave_type, limit=limit)


@router.get("/tickets", response_model=list[TicketOut])
def all_tickets(db: DbSession, status: TicketStatus | None = Query(None),
                category: TicketCategory | None = Query(None), priority: TicketPriority | None = Query(None),
                limit: int = Query(200, ge=1, le=500)):
    return query_service.list_tickets(db, status=status, category=category, priority=priority, limit=limit)


@router.get("/email-drafts", response_model=list[EmailDraftOut])
def all_email_drafts(db: DbSession, limit: int = Query(100, ge=1, le=500)):
    return query_service.list_email_drafts(db, limit=limit)


@router.get("/tool-calls", response_model=list[ToolCallLogOut])
def tool_call_log(
    db: DbSession,
    limit: int = Query(100, ge=1, le=500),
    tool_name: str | None = Query(None),
    employee_code: str | None = Query(None),
    conversation_id: str | None = Query(None),
    status: ToolCallStatus | None = Query(None),
):
    """Every tool call the agent made: name, input, output, status, duration, timestamp."""
    stmt = select(ToolCallLog, Employee.employee_code).outerjoin(Employee, Employee.id == ToolCallLog.employee_id)
    if tool_name:
        stmt = stmt.where(ToolCallLog.tool_name == tool_name)
    if employee_code:
        stmt = stmt.where(Employee.employee_code == employee_code.upper())
    if conversation_id:
        stmt = stmt.where(ToolCallLog.conversation_id == conversation_id)
    if status is not None:
        stmt = stmt.where(ToolCallLog.status == status)
    rows = db.execute(stmt.order_by(ToolCallLog.id.desc()).limit(limit)).all()
    return [ToolCallLogOut(
        id=log.id, conversation_id=log.conversation_id, employee_id=log.employee_id, employee_code=code,
        tool_name=log.tool_name, input=log.input, output=log.output, status=log.status.value,
        error_message=log.error_message, duration_ms=log.duration_ms, created_at=log.created_at,
    ) for log, code in rows]
