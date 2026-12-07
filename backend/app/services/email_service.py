"""Email drafts. Nothing is ever sent — drafts are shown to the user to copy/send themselves.

Recipients are a fixed allow-list resolved server-side (the LLM picks "manager"/"hr"/...,
never a free-form address), so the agent cannot be steered into mailing data elsewhere.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.errors import BadRequestError
from app.models import EmailDraft, Employee, LeaveRequest, Ticket
from app.utils.dates import fmt_date

ROLE_RECIPIENTS = {
    "hr": ("HR Team", "hr@acmecorp.example"),
    "it_support": ("IT Support", "it.support@acmecorp.example"),
    "facilities": ("Facilities Team", "facilities@acmecorp.example"),
}
RECIPIENT_CHOICES = ["manager", *ROLE_RECIPIENTS]


def resolve_recipient(employee: Employee, recipient: str) -> tuple[str, str]:
    if recipient == "manager":
        if employee.manager is None:
            raise BadRequestError("You do not have a reporting manager on record, so I cannot address it to one.")
        return employee.manager.full_name, employee.manager.email
    if recipient in ROLE_RECIPIENTS:
        return ROLE_RECIPIENTS[recipient]
    raise BadRequestError(f"Unknown recipient '{recipient}'. Choose one of: {', '.join(RECIPIENT_CHOICES)}.")


def compose_draft(employee: Employee, recipient: str, subject: str, body: str) -> dict:
    name, email = resolve_recipient(employee, recipient)
    return {
        "to_name": name, "to_email": email, "from_name": employee.full_name, "from_email": employee.email,
        "subject": subject.strip(), "body": body.strip(), "status": "draft (not sent)",
    }


def save_draft(db: Session, employee: Employee, draft: dict, related_type: str | None = None,
               related_id: int | None = None) -> EmailDraft:
    row = EmailDraft(employee_id=employee.id, to_email=draft["to_email"], subject=draft["subject"][:255],
                     body=draft["body"], related_type=related_type, related_id=related_id)
    db.add(row)
    db.flush()
    return row


def leave_notification_draft(employee: Employee, req: LeaveRequest) -> dict:
    days = float(req.num_days)
    span = fmt_date(req.start_date) if req.start_date == req.end_date else \
        f"{fmt_date(req.start_date)} to {fmt_date(req.end_date)}"
    manager_first = employee.manager.full_name.split()[0] if employee.manager else "there"
    body = (
        f"Hi {manager_first},\n\n"
        f"I have applied for {days:g} day(s) of {req.leave_type.value} leave from {span} "
        f"(leave request #{req.id}).\n"
        + (f"Reason: {req.reason}\n" if req.reason else "")
        + "\nPlease review and approve it in the HRMS when you get a chance. "
          "I will make sure my work is handed over before I leave.\n\n"
          f"Thanks,\n{employee.full_name}"
    )
    return compose_draft(employee, "manager", f"Leave request: {span} ({req.leave_type.value} leave)", body)


def ticket_notification_draft(employee: Employee, t: Ticket) -> dict:
    manager_first = employee.manager.full_name.split()[0] if employee.manager else "there"
    body = (
        f"Hi {manager_first},\n\n"
        f"FYI, I have raised {t.category.value} ticket {t.ticket_number} ({t.priority.value} priority): "
        f"\"{t.subject}\".\n\n{t.description}\n\nI will keep you posted on the resolution.\n\n"
        f"Thanks,\n{employee.full_name}"
    )
    return compose_draft(employee, "manager", f"FYI: {t.ticket_number} – {t.subject}", body)
