"""Import every model so Base.metadata is complete (used by Alembic)."""
from app.models.chat import ChatMessage, Conversation, PendingAction, ToolCallLog
from app.models.document import Document, DocumentChunk
from app.models.employee import Employee, PublicHoliday
from app.models.enums import (
    DocumentStatus,
    LeaveStatus,
    LeaveType,
    MessageRole,
    PendingActionStatus,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    ToolCallStatus,
)
from app.models.leave import LeaveBalance, LeaveRequest
from app.models.ticket import EmailDraft, Ticket

__all__ = [
    "ChatMessage", "Conversation", "PendingAction", "ToolCallLog",
    "Document", "DocumentChunk", "Employee", "PublicHoliday",
    "LeaveBalance", "LeaveRequest", "EmailDraft", "Ticket",
    "DocumentStatus", "LeaveStatus", "LeaveType", "MessageRole", "PendingActionStatus",
    "TicketCategory", "TicketPriority", "TicketStatus", "ToolCallStatus",
]
