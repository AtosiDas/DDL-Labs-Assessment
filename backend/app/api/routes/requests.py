"""My Requests: the active employee's own leave requests, tickets and email drafts.

Every query is filtered by the employee resolved from X-Employee-Id — there is no
parameter that lets a caller ask for someone else's records.
"""
from fastapi import APIRouter, Query
from sqlalchemy import select

from app.agent.actions import pending_action_to_dict
from app.api.deps import CurrentEmployee, DbSession
from app.models import LeaveStatus, LeaveType, PendingAction, PendingActionStatus, TicketCategory, TicketStatus
from app.schemas.requests import EmailDraftOut, LeaveRequestOut, MyRequestsSummary, TicketOut
from app.services import query_service

router = APIRouter(prefix="/api/me", tags=["my requests"])


@router.get("/requests", response_model=MyRequestsSummary)
def my_requests(employee: CurrentEmployee, db: DbSession):
    """Everything for the My Requests page in one call."""
    pending = db.scalars(select(PendingAction).where(
        PendingAction.employee_id == employee.id, PendingAction.status == PendingActionStatus.PENDING,
    ).order_by(PendingAction.created_at.desc())).all()
    return MyRequestsSummary(
        leave_requests=query_service.list_leave_requests(db, employee_id=employee.id),
        tickets=query_service.list_tickets(db, employee_id=employee.id),
        email_drafts=query_service.list_email_drafts(db, employee_id=employee.id),
        pending_actions=[pending_action_to_dict(p) for p in pending],
    )


@router.get("/leave-requests", response_model=list[LeaveRequestOut])
def my_leave_requests(employee: CurrentEmployee, db: DbSession,
                      status: LeaveStatus | None = Query(None), leave_type: LeaveType | None = Query(None)):
    return query_service.list_leave_requests(db, employee_id=employee.id, status=status, leave_type=leave_type)


@router.get("/tickets", response_model=list[TicketOut])
def my_tickets(employee: CurrentEmployee, db: DbSession,
               status: TicketStatus | None = Query(None), category: TicketCategory | None = Query(None)):
    return query_service.list_tickets(db, employee_id=employee.id, status=status, category=category)


@router.get("/email-drafts", response_model=list[EmailDraftOut])
def my_email_drafts(employee: CurrentEmployee, db: DbSession):
    return query_service.list_email_drafts(db, employee_id=employee.id)
