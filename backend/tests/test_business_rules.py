"""Business rules: date validation, balance deduction, duplicate prevention, confirmation lifecycle."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.agent import actions
from app.core.errors import ConflictError
from app.db.base import utcnow
from app.models import (
    ChatMessage, EmailDraft, LeaveBalance, LeaveRequest, LeaveType, PendingAction, Ticket, TicketCategory,
    TicketPriority,
)
from app.services import leave_service, ticket_service
from app.services.leave_service import LeaveValidationError, plan_leave_request
from tests.conftest import FROZEN_TODAY
from tests.test_tools import run

D = date.fromisoformat


def plan(db, employee, lt, start, end, reason=None):
    return plan_leave_request(db, employee, LeaveType(lt), D(start), D(end), reason, FROZEN_TODAY)


def reasons(exc_info) -> str:
    return " ".join(exc_info.value.reasons)


def balance(db, employee, lt):
    db.expire_all()
    return db.scalar(select(LeaveBalance).where(LeaveBalance.employee_id == employee.id,
                                                 LeaveBalance.leave_type == LeaveType(lt)))


def prepare(db, employee, lt, start, end, reason="test"):
    out, _ = run(db, employee, "create_leave_request", leave_type=lt, start_date=start, end_date=end, reason=reason)
    assert out.status.value == "awaiting_confirmation", out.output
    return out.output["pending_action_id"]


# ------------------------------------------------------------------ date validation
def test_working_days_exclude_weekends_and_holidays(db, emp):
    """Earned leave Thu 24 – Mon 28 Dec 2026 (Christmas on the 25th, weekend 26–27). Expected: 2 working days counted."""
    p = plan(db, emp("E004"), "earned", "2026-12-24", "2026-12-28")
    assert p.num_days == 2 and p.working_dates == ["2026-12-24", "2026-12-28"]
    assert (p.available_before, p.available_after) == (16, 14)


def test_past_dates_rejected(db, emp):
    """Casual leave on Tue 1 Dec 2026 when today is Sat 5 Dec. Expected: rejected — leave cannot be applied for past dates (§9.4)."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E004"), "casual", "2026-12-01", "2026-12-01")
    assert "past dates" in reasons(e)


def test_end_before_start_rejected(db, emp):
    """End date before start date. Expected: rejected with a clear message."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E004"), "casual", "2026-12-11", "2026-12-10")
    assert "before the start date" in reasons(e)


def test_weekend_only_rejected(db, emp):
    """Leave for Sat 12 – Sun 13 Dec. Expected: rejected — no working days in range."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E004"), "casual", "2026-12-12", "2026-12-13")
    assert "weekends or company holidays" in reasons(e)


def test_cross_year_rejected(db, emp):
    """Leave from 31 Dec 2026 to 1 Jan 2027. Expected: rejected — must be split per leave year."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E004"), "earned", "2026-12-31", "2027-01-04")
    assert "two leave years" in reasons(e)


def test_casual_notice_period(db, emp):
    """Casual leave starting Mon 7 Dec (0 working days' notice; policy needs 2). Expected: rejected citing the notice rule."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E004"), "casual", "2026-12-07", "2026-12-07")
    assert "2 working days' notice" in reasons(e)


def test_earned_long_leave_notice(db, emp):
    """6 days of earned leave from Mon 14 Dec (9 days away; >5 days needs 21 days' notice). Expected: rejected citing 21 calendar days."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E004"), "earned", "2026-12-14", "2026-12-21")
    assert "21 calendar days' notice" in reasons(e)


def test_casual_max_consecutive_days(db, emp):
    """4 consecutive casual days (policy max 3). Expected: rejected citing the 3-day limit."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E004"), "casual", "2026-12-14", "2026-12-17")
    assert "at most 3 consecutive" in reasons(e)


def test_sick_leave_no_notice_and_certificate_warning(db, emp):
    """Sick leave Mon 7 – Wed 9 Dec (no notice needed). Expected: accepted, with a medical-certificate warning (>2 days)."""
    p = plan(db, emp("E004"), "sick", "2026-12-07", "2026-12-09")
    assert p.num_days == 3 and any("medical certificate" in w for w in p.warnings)


def test_insufficient_balance(db, emp):
    """Rohan (1 casual day left) requests 3 casual days. Expected: rejected — 3 requested but only 1 available."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E005"), "casual", "2026-12-14", "2026-12-16")
    assert "only 1 available" in reasons(e)


def test_all_problems_reported_together(db, emp):
    """Rohan requests 4 casual days starting Monday (notice + max-days + balance all violated). Expected: all three reasons returned at once."""
    with pytest.raises(LeaveValidationError) as e:
        plan(db, emp("E005"), "casual", "2026-12-07", "2026-12-10")
    assert len(e.value.reasons) == 3


# ------------------------------------------------------------------ confirmation lifecycle & deduction
def test_confirm_writes_request_reserves_balance_and_drafts_email(db, emp):
    """Neha confirms 2 casual days (10–11 Dec). Expected: LeaveRequest #pending created, 2 days reserved (available 9 → 7), manager email draft saved, confirmation message in chat."""
    neha = emp("E004")
    pa_id = prepare(db, neha, "casual", "2026-12-10", "2026-12-11", "Family function")
    assert balance(db, neha, "casual").available == 9  # nothing reserved before confirmation
    res = actions.confirm_action(db, neha, pa_id, FROZEN_TODAY)
    req = db.get(LeaveRequest, res["result"]["leave_request"]["id"])
    assert req.status.value == "pending" and float(req.num_days) == 2
    b = balance(db, neha, "casual")
    assert (float(b.pending), float(b.available)) == (2, 7)
    draft = db.scalar(select(EmailDraft).where(EmailDraft.related_id == req.id))
    assert draft.to_email == "arjun.mehta@acmecorp.example" and draft.related_type == "leave_request"
    assert db.get(PendingAction, pa_id).status.value == "confirmed"
    assert db.scalars(select(ChatMessage).where(ChatMessage.conversation_id == res["action"]["conversation_id"])
                      ).all()[-1].content.startswith("✅ Leave request")


def test_duplicate_request_prevented(db, emp):
    """After confirming 10–11 Dec, Neha asks for sick leave on 11 Dec. Expected: rejected — overlaps her pending request."""
    neha = emp("E004")
    actions.confirm_action(db, neha, prepare(db, neha, "casual", "2026-12-10", "2026-12-11"), FROZEN_TODAY)
    with pytest.raises(LeaveValidationError) as e:
        plan(db, neha, "sick", "2026-12-11", "2026-12-11")
    assert "overlap" in reasons(e)


def test_double_booking_race_revalidated_at_confirm(db, emp):
    """Rohan prepares two 1-day casual requests while he has 1 day left (each valid alone), then confirms both. Expected: first succeeds, second fails re-validation (insufficient balance) and is marked failed."""
    rohan = emp("E005")
    a = prepare(db, rohan, "casual", "2026-12-14", "2026-12-14")
    b = prepare(db, rohan, "casual", "2026-12-15", "2026-12-15")
    actions.confirm_action(db, rohan, a, FROZEN_TODAY)
    with pytest.raises(LeaveValidationError):
        actions.confirm_action(db, rohan, b, FROZEN_TODAY)
    db.expire_all()
    assert db.get(PendingAction, b).status.value == "failed"
    assert float(balance(db, rohan, "casual").available) == 0


def test_cancel_writes_nothing(db, emp):
    """Neha cancels a prepared leave request. Expected: status cancelled, no LeaveRequest written, balance unchanged."""
    neha = emp("E004")
    before = db.query(LeaveRequest).count()
    pa_id = prepare(db, neha, "casual", "2026-12-10", "2026-12-11")
    res = actions.cancel_action(db, neha, pa_id)
    assert res["action"]["status"] == "cancelled" and db.query(LeaveRequest).count() == before
    assert float(balance(db, neha, "casual").available) == 9


def test_double_confirm_and_confirm_after_cancel(db, emp):
    """Confirm the same action twice; confirm a cancelled action. Expected: 409 conflict both times; only one request written."""
    neha = emp("E004")
    a = prepare(db, neha, "casual", "2026-12-10", "2026-12-11")
    actions.confirm_action(db, neha, a, FROZEN_TODAY)
    with pytest.raises(ConflictError, match="already confirmed"):
        actions.confirm_action(db, neha, a, FROZEN_TODAY)
    b = prepare(db, neha, "earned", "2026-12-28", "2026-12-28")
    actions.cancel_action(db, neha, b)
    with pytest.raises(ConflictError, match="already cancelled"):
        actions.confirm_action(db, neha, b, FROZEN_TODAY)
    assert db.query(LeaveRequest).filter_by(employee_id=neha.id, status="pending").count() == 1


def test_expired_action_cannot_be_confirmed(db, emp):
    """Confirm an action after its 15-minute expiry. Expected: 409 'expired', status expired, nothing written."""
    neha = emp("E004")
    pa_id = prepare(db, neha, "casual", "2026-12-10", "2026-12-11")
    db.get(PendingAction, pa_id).expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    with pytest.raises(ConflictError, match="expired"):
        actions.confirm_action(db, neha, pa_id, FROZEN_TODAY)
    db.expire_all()
    assert db.get(PendingAction, pa_id).status.value == "expired"
    assert float(balance(db, neha, "casual").pending) == 0


# ------------------------------------------------------------------ carry forward (DB-computed)
def test_carry_forward_projection_from_db(db, emp):
    """Carry-forward computed from balances + leave_policy_rules. Expected: Neha earned 16 → 10 carry / 6 lapse; Rohan earned 1 → 1/0; casual & sick never carry; Sneha pro-rated earned 7.5."""
    def summary(code):
        return {b["leave_type"]: b for b in leave_service.get_leave_balance_summary(db, emp(code).id, year=2026)}
    neha, rohan, sneha = summary("E004"), summary("E005"), summary("E006")
    assert (neha["earned"]["projected_carry_forward"], neha["earned"]["projected_lapse"]) == (10, 6)
    assert (rohan["earned"]["projected_carry_forward"], rohan["earned"]["projected_lapse"]) == (1, 0)
    assert neha["casual"]["projected_carry_forward"] == 0 and not neha["sick"]["carry_forward_allowed"]
    assert (sneha["casual"]["allotted"], sneha["sick"]["allotted"], sneha["earned"]["allotted"]) == (5, 4, 7.5)


# ------------------------------------------------------------------ tickets
def test_ticket_confirm_creates_ticket(db, emp):
    """Confirm a prepared IT ticket. Expected: Ticket row created with category IT, priority high, status open and a TKT-number."""
    neha = emp("E004")
    out, _ = run(db, neha, "create_ticket", category="IT", priority="high", subject="Laptop not charging",
                 description="My laptop stopped charging and I cannot work.")
    res = actions.confirm_action(db, neha, out.output["pending_action_id"], FROZEN_TODAY)
    t = db.get(Ticket, res["result"]["ticket"]["id"])
    assert (t.category.value, t.priority.value, t.status.value) == ("IT", "high", "open")
    assert res["result"]["ticket"]["ticket_number"].startswith("TKT-")


def test_duplicate_open_ticket_prevented(db, emp):
    """Neha raises another IT ticket with the same subject as her open one ('VPN disconnects every 30 minutes'). Expected: rejected as duplicate."""
    with pytest.raises(ticket_service.TicketValidationError, match="already have an open"):
        ticket_service.validate_ticket(db, emp("E004"), TicketCategory.IT, TicketPriority.HIGH,
                                       "vpn disconnects every 30 minutes", "Still happening.")


# ------------------------------------------------------------------ rules table vs policy document
def test_db_leave_rules_match_policy_document(db):
    """The leave_policy_rules table (used for calculations) against the Leave Policy PDF (used for citations). Expected: every allotment, carry-forward limit, notice period and max-days value appears in the document text."""
    from app.config import SAMPLE_DOCS_DIR
    from app.models import LeavePolicyRule
    from app.rag.parsers import parse_document

    path = SAMPLE_DOCS_DIR / "Leave_Policy.pdf"
    text = " ".join(s.text for s in parse_document(path.read_bytes(), path.name).segments)
    rules = {r.leave_type.value: r for r in db.scalars(select(LeavePolicyRule)).all()}
    n = lambda d: f"{float(d):g}"  # noqa: E731
    assert f"entitled to {n(rules['casual'].annual_allotment)} days of casual leave" in text
    assert f"entitled to {n(rules['sick'].annual_allotment)} days of sick leave" in text
    assert f"entitled to {n(rules['earned'].annual_allotment)} days of earned leave" in text
    assert f"maximum of {n(rules['earned'].max_carry_forward)} days of unused earned leave is carried forward" in text
    assert not rules["casual"].carry_forward_allowed and not rules["sick"].carry_forward_allowed
    assert "Casual leave and sick leave cannot be carried forward" in text
    assert f"at least {rules['casual'].min_notice_days} working days before" in text
    assert f"at least {rules['earned'].min_notice_days} calendar days before" in text
    assert (f"more than {rules['earned'].long_leave_threshold_days} consecutive working days must be applied for "
            f"at least {rules['earned'].long_leave_notice_days} calendar days") in text
    assert f"maximum of {rules['casual'].max_consecutive_days} consecutive working days" in text
