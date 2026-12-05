from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, Numeric, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TZDateTime, str_enum, utcnow
from app.models.employee import Employee
from app.models.enums import LeaveStatus, LeaveType


class LeaveBalance(Base):
    """Per-employee, per-type, per-year balance.

    available = allotted + carried_forward - used - pending
    `pending` reserves days for requests awaiting approval so an employee
    cannot over-book; it moves to `used` on approval or is released on
    rejection/cancellation.
    """

    __tablename__ = "leave_balances"
    __table_args__ = (
        UniqueConstraint("employee_id", "leave_type", "year", name="uq_leave_balance_emp_type_year"),
        CheckConstraint("allotted >= 0", name="ck_leave_balance_allotted_nonneg"),
        CheckConstraint("carried_forward >= 0", name="ck_leave_balance_cf_nonneg"),
        CheckConstraint("used >= 0", name="ck_leave_balance_used_nonneg"),
        CheckConstraint("pending >= 0", name="ck_leave_balance_pending_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    leave_type: Mapped[LeaveType] = mapped_column(str_enum(LeaveType, "leave_type"))
    year: Mapped[int] = mapped_column(Integer)
    allotted: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    carried_forward: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0, server_default="0")
    used: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0, server_default="0")
    pending: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0, server_default="0")

    employee: Mapped[Employee] = relationship()

    @property
    def available(self) -> Decimal:
        return self.allotted + self.carried_forward - self.used - self.pending


class LeaveRequest(Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_leave_request_dates"),
        CheckConstraint("num_days > 0", name="ck_leave_request_days_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    leave_type: Mapped[LeaveType] = mapped_column(str_enum(LeaveType, "leave_type"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    num_days: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[LeaveStatus] = mapped_column(
        str_enum(LeaveStatus, "leave_status"), default=LeaveStatus.PENDING, index=True
    )
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    decided_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), nullable=True
    )

    employee: Mapped[Employee] = relationship(foreign_keys=[employee_id])
