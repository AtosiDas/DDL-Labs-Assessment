"""Leave business logic. All leave numbers shown to users are computed here from
database values (balances, leave_policy_rules, public_holidays) — never by the LLM."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError
from app.models import Employee, LeaveBalance, LeavePolicyRule, LeaveRequest, LeaveStatus, LeaveType, PublicHoliday
from app.utils.dates import fmt_date, today_local, working_days

MAX_REQUEST_SPAN_DAYS = 60


class LeaveDataError(Exception):
    """Raised when required leave data is missing for an employee."""


class LeaveValidationError(BadRequestError):
    code = "leave_validation_error"

    def __init__(self, reasons: list[str]):
        super().__init__(" ".join(reasons), details={"reasons": reasons})
        self.reasons = reasons


# ------------------------------------------------------------------ balances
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
    year = year or today_local().year
    stmt = select(LeaveBalance).where(LeaveBalance.employee_id == employee_id, LeaveBalance.year == year)
    if leave_type is not None:
        stmt = stmt.where(LeaveBalance.leave_type == leave_type)
    balances = db.scalars(stmt.order_by(LeaveBalance.leave_type)).all()
    if not balances:
        raise LeaveDataError(f"No leave balance found for this employee in {year}.")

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


# ------------------------------------------------------------------ requests
@dataclass
class LeavePlan:
    """A fully validated leave request, not yet written to the database."""

    leave_type: str
    start_date: str
    end_date: str
    num_days: float
    working_dates: list[str]
    reason: str | None
    year: int
    available_before: float
    available_after: float
    notice_rule: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def holidays_between(db: Session, start: date, end: date) -> list[date]:
    return list(db.scalars(
        select(PublicHoliday.holiday_date).where(PublicHoliday.holiday_date.between(start, end))
    ).all())


def plan_leave_request(
    db: Session,
    employee: Employee,
    leave_type: LeaveType,
    start: date,
    end: date,
    reason: str | None,
    today: date,
    *,
    lock: bool = False,
) -> LeavePlan:
    """Validate a leave request against the business rules. Raises LeaveValidationError with
    every problem found (not just the first), so the user can fix them in one go."""
    lt = leave_type.value
    if end < start:
        raise LeaveValidationError([f"The end date ({fmt_date(end)}) is before the start date ({fmt_date(start)})."])
    if start < today:
        raise LeaveValidationError([
            f"Leave cannot be applied for past dates (start {fmt_date(start)}, today is {fmt_date(today)}). "
            "Leave already taken must be regularised through an HR ticket (Leave Policy §9.4)."
        ])
    if start.year != end.year:
        raise LeaveValidationError(["Leave that spans two leave years must be requested separately for each year."])
    if (end - start).days > MAX_REQUEST_SPAN_DAYS:
        raise LeaveValidationError([f"A single request cannot span more than {MAX_REQUEST_SPAN_DAYS} days."])

    rule = get_rules(db).get(leave_type)
    if rule is None:
        raise LeaveValidationError([f"No leave rule is configured for {lt} leave."])

    hols = holidays_between(db, today, end)
    days = working_days(start, end, hols)
    n = len(days)
    if n == 0:
        raise LeaveValidationError(["The selected dates fall entirely on weekends or company holidays — no leave needed."])

    reasons: list[str] = []
    # Notice period (Leave Policy §3/§4.3/§6.2)
    required = rule.min_notice_days
    if rule.long_leave_threshold_days and rule.long_leave_notice_days and n > rule.long_leave_threshold_days:
        required = rule.long_leave_notice_days
    if rule.notice_day_type == "working":
        notice = len(working_days(today + timedelta(days=1), start - timedelta(days=1), hols))
    else:
        notice = (start - today).days
    notice_rule = f"{required} {rule.notice_day_type} day(s) notice ({rule.policy_reference})"
    if notice < required:
        reasons.append(
            f"{lt.capitalize()} leave of {n} day(s) needs at least {required} {rule.notice_day_type} days' notice, "
            f"but only {notice} {rule.notice_day_type} day(s) remain before {fmt_date(start)} ({rule.policy_reference})."
        )
    if rule.max_consecutive_days and n > rule.max_consecutive_days:
        reasons.append(
            f"{lt.capitalize()} leave can be taken for at most {rule.max_consecutive_days} consecutive working days; "
            f"this request is {n} days ({rule.policy_reference})."
        )

    # Balance (Leave Policy §9.6) — row lock on confirm to prevent double-booking races
    stmt = select(LeaveBalance).where(
        LeaveBalance.employee_id == employee.id, LeaveBalance.leave_type == leave_type,
        LeaveBalance.year == start.year,
    )
    balance = db.scalar(stmt.with_for_update() if lock else stmt)
    available = Decimal("0")
    if balance is None:
        reasons.append(f"No {lt} leave balance exists for {start.year} yet.")
    else:
        available = balance.available
        if Decimal(n) > available:
            reasons.append(f"Insufficient {lt} leave balance: {n} working day(s) requested but only "
                           f"{_f(available):g} available.")

    # Duplicate / overlapping requests (Leave Policy §9.5)
    overlapping = db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id == employee.id,
        LeaveRequest.status.in_([LeaveStatus.PENDING, LeaveStatus.APPROVED]),
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
    )).all()
    for r in overlapping:
        reasons.append(f"These dates overlap your existing {r.status.value} request #{r.id} "
                       f"({fmt_date(r.start_date)} – {fmt_date(r.end_date)}).")

    if reasons:
        raise LeaveValidationError(reasons)

    warnings = []
    if leave_type == LeaveType.SICK and n > 2:
        warnings.append("A medical certificate is required for sick leave of more than 2 consecutive days (§5.3).")
    return LeavePlan(
        leave_type=lt, start_date=start.isoformat(), end_date=end.isoformat(), num_days=float(n),
        working_dates=[d.isoformat() for d in days], reason=reason, year=start.year,
        available_before=_f(available), available_after=_f(available - Decimal(n)),
        notice_rule=notice_rule, warnings=warnings,
    )


def create_leave_request(db: Session, employee: Employee, payload: dict, today: date) -> LeaveRequest:
    """Write a previously planned request. Re-validates under a row lock because balances,
    other requests or the date may have changed since the plan was confirmed."""
    plan = plan_leave_request(
        db, employee, LeaveType(payload["leave_type"]), date.fromisoformat(payload["start_date"]),
        date.fromisoformat(payload["end_date"]), payload.get("reason"), today, lock=True,
    )
    balance = db.scalar(select(LeaveBalance).where(
        LeaveBalance.employee_id == employee.id, LeaveBalance.leave_type == LeaveType(plan.leave_type),
        LeaveBalance.year == plan.year,
    ).with_for_update())
    req = LeaveRequest(
        employee_id=employee.id, leave_type=LeaveType(plan.leave_type),
        start_date=date.fromisoformat(plan.start_date), end_date=date.fromisoformat(plan.end_date),
        num_days=Decimal(str(plan.num_days)), reason=plan.reason, status=LeaveStatus.PENDING,
    )
    db.add(req)
    balance.pending += Decimal(str(plan.num_days))  # reserve the days until the manager decides
    db.flush()
    return req


def leave_request_to_dict(r: LeaveRequest) -> dict:
    return {
        "id": r.id, "leave_type": r.leave_type.value, "start_date": r.start_date.isoformat(),
        "end_date": r.end_date.isoformat(), "num_days": float(r.num_days), "reason": r.reason,
        "status": r.status.value, "created_at": r.created_at.isoformat() if r.created_at else None,
    }
