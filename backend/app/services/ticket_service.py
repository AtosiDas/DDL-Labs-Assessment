"""Ticket business logic."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError
from app.models import Employee, Ticket, TicketCategory, TicketPriority, TicketStatus

OPEN_STATUSES = (TicketStatus.OPEN, TicketStatus.IN_PROGRESS)


class TicketValidationError(BadRequestError):
    code = "ticket_validation_error"


def validate_ticket(db: Session, employee: Employee, category: TicketCategory, priority: TicketPriority,
                    subject: str, description: str) -> dict:
    subject, description = subject.strip(), description.strip()
    dup = db.scalar(select(Ticket).where(
        Ticket.employee_id == employee.id, Ticket.category == category,
        func.lower(Ticket.subject) == subject.lower(), Ticket.status.in_(OPEN_STATUSES),
    ))
    if dup is not None:
        raise TicketValidationError(
            f"You already have an open {category.value} ticket with this subject ({dup.ticket_number})."
        )
    return {"category": category.value, "priority": priority.value, "subject": subject, "description": description}


def create_ticket(db: Session, employee: Employee, payload: dict) -> Ticket:
    validate_ticket(db, employee, TicketCategory(payload["category"]), TicketPriority(payload["priority"]),
                    payload["subject"], payload["description"])
    t = Ticket(employee_id=employee.id, category=TicketCategory(payload["category"]),
               priority=TicketPriority(payload["priority"]), subject=payload["subject"],
               description=payload["description"], status=TicketStatus.OPEN)
    db.add(t)
    db.flush()
    return t


def ticket_to_dict(t: Ticket) -> dict:
    return {
        "id": t.id, "ticket_number": t.ticket_number, "category": t.category.value,
        "priority": t.priority.value, "subject": t.subject, "description": t.description,
        "status": t.status.value, "created_at": t.created_at.isoformat() if t.created_at else None,
    }
