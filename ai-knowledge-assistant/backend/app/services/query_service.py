"""Read-side queries shared by the My Requests (employee-scoped) and Admin (all employees) views."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    EmailDraft, Employee, LeaveRequest, LeaveStatus, LeaveType, Ticket, TicketCategory, TicketPriority, TicketStatus,
)
from app.schemas.requests import EmailDraftOut, LeaveRequestOut, TicketOut


def _leave_out(r: LeaveRequest) -> LeaveRequestOut:
    return LeaveRequestOut(
        id=r.id, employee_code=r.employee.employee_code, employee_name=r.employee.full_name,
        leave_type=r.leave_type.value, start_date=r.start_date, end_date=r.end_date, num_days=float(r.num_days),
        reason=r.reason, status=r.status.value, created_at=r.created_at, decided_at=r.decided_at,
    )


def _ticket_out(t: Ticket) -> TicketOut:
    return TicketOut(
        id=t.id, ticket_number=t.ticket_number, employee_code=t.employee.employee_code,
        employee_name=t.employee.full_name, category=t.category.value, priority=t.priority.value,
        subject=t.subject, description=t.description, status=t.status.value,
        created_at=t.created_at, updated_at=t.updated_at,
    )


def list_leave_requests(db: Session, *, employee_id: int | None = None, status: LeaveStatus | None = None,
                        leave_type: LeaveType | None = None, limit: int = 200) -> list[LeaveRequestOut]:
    stmt = select(LeaveRequest).options(joinedload(LeaveRequest.employee))
    if employee_id is not None:
        stmt = stmt.where(LeaveRequest.employee_id == employee_id)
    if status is not None:
        stmt = stmt.where(LeaveRequest.status == status)
    if leave_type is not None:
        stmt = stmt.where(LeaveRequest.leave_type == leave_type)
    rows = db.scalars(stmt.order_by(LeaveRequest.created_at.desc(), LeaveRequest.id.desc()).limit(limit)).all()
    return [_leave_out(r) for r in rows]


def list_tickets(db: Session, *, employee_id: int | None = None, status: TicketStatus | None = None,
                 category: TicketCategory | None = None, priority: TicketPriority | None = None,
                 limit: int = 200) -> list[TicketOut]:
    stmt = select(Ticket).options(joinedload(Ticket.employee))
    if employee_id is not None:
        stmt = stmt.where(Ticket.employee_id == employee_id)
    if status is not None:
        stmt = stmt.where(Ticket.status == status)
    if category is not None:
        stmt = stmt.where(Ticket.category == category)
    if priority is not None:
        stmt = stmt.where(Ticket.priority == priority)
    rows = db.scalars(stmt.order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(limit)).all()
    return [_ticket_out(t) for t in rows]


def list_email_drafts(db: Session, *, employee_id: int | None = None, limit: int = 100) -> list[EmailDraftOut]:
    stmt = select(EmailDraft, Employee.employee_code).join(Employee, Employee.id == EmailDraft.employee_id)
    if employee_id is not None:
        stmt = stmt.where(EmailDraft.employee_id == employee_id)
    rows = db.execute(stmt.order_by(EmailDraft.id.desc()).limit(limit)).all()
    return [EmailDraftOut(id=d.id, employee_code=code, to_email=d.to_email, subject=d.subject, body=d.body,
                          related_type=d.related_type, related_id=d.related_id, created_at=d.created_at)
            for d, code in rows]
