from datetime import date, datetime

from pydantic import BaseModel


class LeaveRequestOut(BaseModel):
    id: int
    employee_code: str
    employee_name: str
    leave_type: str
    start_date: date
    end_date: date
    num_days: float
    reason: str | None
    status: str
    created_at: datetime
    decided_at: datetime | None


class TicketOut(BaseModel):
    id: int
    ticket_number: str
    employee_code: str
    employee_name: str
    category: str
    priority: str
    subject: str
    description: str
    status: str
    created_at: datetime
    updated_at: datetime


class EmailDraftOut(BaseModel):
    id: int
    employee_code: str
    to_email: str
    subject: str
    body: str
    related_type: str | None
    related_id: int | None
    created_at: datetime


class MyRequestsSummary(BaseModel):
    leave_requests: list[LeaveRequestOut]
    tickets: list[TicketOut]
    email_drafts: list[EmailDraftOut]
    pending_actions: list[dict]


class AdminStats(BaseModel):
    documents: dict
    chunks: int
    leave_requests: dict
    tickets: dict
    tool_calls: dict
    employees: int
    conversations: int
