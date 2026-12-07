from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, str_enum
from app.models.enums import LeaveType


class LeavePolicyRule(Base):
    """Machine-readable leave rules, mirroring the Leave Policy document.

    The document (retrieved via RAG) is what the assistant *cites*; this table is
    what the backend *computes* with (carry forward, notice, max consecutive days),
    so numbers never come from the LLM. Both are seeded from the same values and a
    consistency test checks they agree.
    """

    __tablename__ = "leave_policy_rules"
    __table_args__ = (
        CheckConstraint("annual_allotment >= 0", name="ck_rule_allotment_nonneg"),
        CheckConstraint("max_carry_forward >= 0", name="ck_rule_cf_nonneg"),
        CheckConstraint("notice_day_type IN ('working', 'calendar')", name="ck_rule_notice_day_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    leave_type: Mapped[LeaveType] = mapped_column(str_enum(LeaveType, "leave_type"), unique=True)
    annual_allotment: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    carry_forward_allowed: Mapped[bool] = mapped_column(Boolean)
    max_carry_forward: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0, server_default="0")
    min_notice_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notice_day_type: Mapped[str] = mapped_column(String(16), default="calendar")
    max_consecutive_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Longer leave needs more notice (earned leave > 5 days -> 21 calendar days).
    long_leave_threshold_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    long_leave_notice_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    policy_reference: Mapped[str] = mapped_column(String(255))  # e.g. "Leave Policy §7.1"
    effective_from: Mapped[date] = mapped_column(Date)
