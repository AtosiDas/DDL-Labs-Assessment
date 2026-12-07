"""Seed sample employees, balances, holidays, leave requests and tickets.

Usage (from backend/):
    python -m app.seed          # seed only if the database is empty
    python -m app.seed --reset  # wipe business data and re-seed

Balances follow the sample Leave Policy (docs/sample_documents):
    casual 12 / year (no carry forward), sick 10 / year (no carry forward),
    earned 18 / year (carry forward up to 10). Joiners in their first year get
    pro-rated allotments.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import (
    ChatMessage,
    Conversation,
    EmailDraft,
    Employee,
    LeaveBalance,
    LeavePolicyRule,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    PendingAction,
    PublicHoliday,
    Ticket,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    ToolCallLog,
)
from app.utils.dates import add_working_days, working_days


# Company holiday calendar (kept in sync with the Leave Policy document).
HOLIDAYS: list[tuple[date, str]] = [
    (date(2026, 1, 1), "New Year's Day"),
    (date(2026, 1, 26), "Republic Day"),
    (date(2026, 3, 4), "Holi"),
    (date(2026, 5, 1), "May Day"),
    (date(2026, 8, 15), "Independence Day"),
    (date(2026, 10, 2), "Gandhi Jayanti"),
    (date(2026, 10, 20), "Vijaya Dashami"),
    (date(2026, 11, 9), "Diwali"),
    (date(2026, 12, 25), "Christmas"),
    (date(2027, 1, 1), "New Year's Day"),
    (date(2027, 1, 26), "Republic Day"),
]

# Machine-readable leave rules — must match Leave Policy (HR-POL-001 v3.2).
LEAVE_RULES = [
    dict(leave_type=LeaveType.CASUAL, annual_allotment=Decimal("12"), carry_forward_allowed=False,
         max_carry_forward=Decimal("0"), min_notice_days=2, notice_day_type="working",
         max_consecutive_days=3, policy_reference="Leave Policy §4, §7.3"),
    dict(leave_type=LeaveType.SICK, annual_allotment=Decimal("10"), carry_forward_allowed=False,
         max_carry_forward=Decimal("0"), min_notice_days=0, notice_day_type="calendar",
         max_consecutive_days=None, policy_reference="Leave Policy §5, §7.3"),
    dict(leave_type=LeaveType.EARNED, annual_allotment=Decimal("18"), carry_forward_allowed=True,
         max_carry_forward=Decimal("10"), min_notice_days=7, notice_day_type="calendar",
         max_consecutive_days=None, long_leave_threshold_days=5, long_leave_notice_days=21,
         policy_reference="Leave Policy §6, §7.1-7.2"),
]

# code, name, email, department, designation, manager_code, date_of_joining
EMPLOYEES = [
    ("E001", "Rajesh Kumar", "rajesh.kumar@acmecorp.example", "Operations",
     "Head of Operations", None, date(2015, 4, 1)),
    ("E002", "Priya Sharma", "priya.sharma@acmecorp.example", "HR",
     "HR Manager", "E001", date(2018, 7, 16)),
    ("E003", "Arjun Mehta", "arjun.mehta@acmecorp.example", "IT",
     "IT Manager", "E001", date(2017, 1, 9)),
    ("E004", "Neha Gupta", "neha.gupta@acmecorp.example", "IT",
     "Senior Software Engineer", "E003", date(2021, 3, 1)),
    ("E005", "Rohan Das", "rohan.das@acmecorp.example", "HR",
     "HR Executive", "E002", date(2022, 11, 14)),
    ("E006", "Sneha Iyer", "sneha.iyer@acmecorp.example", "Operations",
     "Operations Analyst", "E001", None),  # joins 1 Aug of the seeded year (pro-rated)
]

# code -> {leave_type: (allotted, carried_forward, used)}
# `pending` is derived from the pending leave requests seeded below.
BALANCES: dict[str, dict[LeaveType, tuple[float, float, float]]] = {
    "E001": {LeaveType.CASUAL: (12, 0, 9), LeaveType.SICK: (10, 0, 2), LeaveType.EARNED: (18, 8, 10)},
    "E002": {LeaveType.CASUAL: (12, 0, 4), LeaveType.SICK: (10, 0, 1), LeaveType.EARNED: (18, 5, 6)},
    "E003": {LeaveType.CASUAL: (12, 0, 7), LeaveType.SICK: (10, 0, 3), LeaveType.EARNED: (18, 10, 12)},
    "E004": {LeaveType.CASUAL: (12, 0, 3), LeaveType.SICK: (10, 0, 0), LeaveType.EARNED: (18, 2, 4)},
    # Rohan: almost no leave left -> demo for "insufficient balance" rejection.
    "E005": {LeaveType.CASUAL: (12, 0, 11), LeaveType.SICK: (10, 0, 6), LeaveType.EARNED: (18, 0, 17)},
    # Sneha joined 1 Aug: pro-rated (5 of 12 months) -> casual 5, sick 4, earned 7.5
    "E006": {LeaveType.CASUAL: (5, 0, 1), LeaveType.SICK: (4, 0, 0), LeaveType.EARNED: (7.5, 0, 0)},
}


def _holiday_dates() -> list[date]:
    return [d for d, _ in HOLIDAYS]


def _past_range(today: date, days_ago: int, length: int) -> tuple[date, date]:
    hols = _holiday_dates()
    start = add_working_days(today - timedelta(days=days_ago), 1, hols)
    return start, add_working_days(start, length, hols)


def _future_range(today: date, days_ahead: int, length: int) -> tuple[date, date]:
    hols = _holiday_dates()
    start = add_working_days(today + timedelta(days=days_ahead), 1, hols)
    return start, add_working_days(start, length, hols)


def reset(db: Session) -> None:
    """Wipe business data (documents/chunks are kept) and restart ID sequences."""
    tables = ", ".join(m.__tablename__ for m in (
        ToolCallLog, PendingAction, ChatMessage, Conversation, EmailDraft,
        Ticket, LeaveRequest, LeaveBalance, LeavePolicyRule, PublicHoliday, Employee))
    db.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    db.commit()


def seed(db: Session, today: date | None = None) -> None:
    """Insert sample data. `today` anchors the leave year and relative request dates
    (tests pass a fixed date so results are deterministic)."""
    today = today or date.today()
    year = today.year
    db.add_all(PublicHoliday(holiday_date=d, name=n) for d, n in HOLIDAYS)
    db.add_all(LeavePolicyRule(effective_from=date(2026, 1, 1), **r) for r in LEAVE_RULES)

    by_code: dict[str, Employee] = {}
    for code, name, email, dept, title, _mgr, doj in EMPLOYEES:
        emp = Employee(employee_code=code, full_name=name, email=email, department=dept,
                       designation=title, date_of_joining=doj or date(year, 8, 1))
        db.add(emp)
        by_code[code] = emp
    db.flush()
    for code, *_rest, mgr, _doj in EMPLOYEES:
        if mgr:
            by_code[code].manager_id = by_code[mgr].id

    balances: dict[tuple[str, LeaveType], LeaveBalance] = {}
    for code, per_type in BALANCES.items():
        for lt, (allotted, cf, used) in per_type.items():
            b = LeaveBalance(employee_id=by_code[code].id, leave_type=lt, year=year,
                             allotted=Decimal(str(allotted)), carried_forward=Decimal(str(cf)),
                             used=Decimal(str(used)), pending=Decimal("0"))
            db.add(b)
            balances[(code, lt)] = b

    hols = _holiday_dates()

    def leave(code: str, lt: LeaveType, rng: tuple[date, date], status: LeaveStatus, reason: str) -> None:
        start, end = rng
        n = Decimal(len(working_days(start, end, hols)))
        db.add(LeaveRequest(employee_id=by_code[code].id, leave_type=lt, start_date=start,
                            end_date=end, num_days=n, reason=reason, status=status))
        if status == LeaveStatus.PENDING:
            balances[(code, lt)].pending += n

    # Historical (already counted in `used`) and pending (reserved in `pending`).
    leave("E004", LeaveType.CASUAL, _past_range(today, 70, 2), LeaveStatus.APPROVED, "Family function")
    leave("E004", LeaveType.EARNED, _past_range(today, 150, 4), LeaveStatus.APPROVED, "Vacation")
    leave("E002", LeaveType.EARNED, _future_range(today, 12, 3), LeaveStatus.PENDING, "Year-end trip")
    leave("E003", LeaveType.CASUAL, _future_range(today, 9, 1), LeaveStatus.PENDING, "Personal errand")
    leave("E005", LeaveType.SICK, _past_range(today, 40, 2), LeaveStatus.APPROVED, "Fever")
    leave("E001", LeaveType.CASUAL, _past_range(today, 20, 1), LeaveStatus.REJECTED, "Overlaps quarter close")

    db.add_all([
        Ticket(employee_id=by_code["E004"].id, category=TicketCategory.IT, priority=TicketPriority.MEDIUM,
               subject="VPN disconnects every 30 minutes",
               description="Corporate VPN drops roughly every 30 minutes when working from home.",
               status=TicketStatus.OPEN),
        Ticket(employee_id=by_code["E005"].id, category=TicketCategory.HR, priority=TicketPriority.LOW,
               subject="Update bank details for payroll",
               description="Please update my salary account to the new branch.",
               status=TicketStatus.RESOLVED),
        Ticket(employee_id=by_code["E006"].id, category=TicketCategory.OPERATIONS, priority=TicketPriority.HIGH,
               subject="Access card not working at Gate 2",
               description="My access card is rejected at the Gate 2 turnstile since Monday.",
               status=TicketStatus.IN_PROGRESS),
        Ticket(employee_id=by_code["E003"].id, category=TicketCategory.IT, priority=TicketPriority.LOW,
               subject="Request second monitor",
               description="Requesting a second 24-inch monitor for my workstation.",
               status=TicketStatus.OPEN),
    ])
    db.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed sample data")
    parser.add_argument("--reset", action="store_true", help="wipe business data first")
    args = parser.parse_args()

    with SessionLocal() as db:
        if args.reset:
            reset(db)
            print("Existing business data removed.")
        elif db.scalar(select(Employee.id).limit(1)) is not None:
            print("Database already seeded — use --reset to re-seed.")
            return 0
        seed(db)
        count = len(db.scalars(select(Employee)).all())
        print(f"Seeded {count} employees, leave rules, balances for {date.today().year}, holidays, leave requests and tickets.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
