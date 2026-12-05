"""Leave business logic. All leave numbers shown to users are computed here from
database values (balances + leave_policy_rules) — never by the LLM."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LeaveBalance, LeavePolicyRule, LeaveType


class LeaveDataError(Exception):
    """Raised when required leave data is missing for an employee."""


@dataclass
class LeaveTypeSummary:
    leave_type: str
    year: int
    allotted: float
    carried_forward_in: float  # carried in from last year
    used: float
    pending: float  # reserved by requests awaiting approval
    available: float  # allotted + carried_forward_in - used - pending
    # Carry-forward projection for year end (from leave_policy_rules)
    carry_forward_allowed: bool
    max_carry_forward: float
    projected_carry_forward: float  # min(available, max) if allowed, else 0
    projected_lapse: float  # available - projected_carry_forward
    policy_reference: str


def _f(d: Decimal) -> float:
    return float(d)


def get_rules(db: Session) -> dict[LeaveType, LeavePolicyRule]:
    return {r.leave_type: r for r in db.scalars(select(LeavePolicyRule)).all()}


def get_leave_balance_summary(
    db: Session,
    employee_id: int,
    year: int | None = None,
    leave_type: LeaveType | None = None,
) -> list[dict]:
    """Balance per leave type for ONE employee, with the year-end carry-forward projection.

    The projection assumes the current available balance stays unused until 31 Dec;
    pending requests are treated as days that will be used.
    """
    year = year or date.today().year
    stmt = select(LeaveBalance).where(LeaveBalance.employee_id == employee_id, LeaveBalance.year == year)
    if leave_type is not None:
        stmt = stmt.where(LeaveBalance.leave_type == leave_type)
    balances = db.scalars(stmt.order_by(LeaveBalance.leave_type)).all()
    if not balances:
        raise LeaveDataError(f"No leave balance found for employee {employee_id} in {year}.")

    rules = get_rules(db)
    out: list[dict] = []
    for b in balances:
        rule = rules.get(b.leave_type)
        if rule is None:
            raise LeaveDataError(f"No leave policy rule configured for '{b.leave_type.value}'.")
        available = b.available
        if rule.carry_forward_allowed:
            projected_cf = max(Decimal("0"), min(available, rule.max_carry_forward))
        else:
            projected_cf = Decimal("0")
        out.append(asdict(LeaveTypeSummary(
            leave_type=b.leave_type.value,
            year=b.year,
            allotted=_f(b.allotted),
            carried_forward_in=_f(b.carried_forward),
            used=_f(b.used),
            pending=_f(b.pending),
            available=_f(available),
            carry_forward_allowed=rule.carry_forward_allowed,
            max_carry_forward=_f(rule.max_carry_forward),
            projected_carry_forward=_f(projected_cf),
            projected_lapse=_f(max(Decimal("0"), available - projected_cf)),
            policy_reference=rule.policy_reference,
        )))
    return out
