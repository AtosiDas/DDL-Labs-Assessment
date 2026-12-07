"""Employee switcher + the active employee's own profile and leave balance."""
from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentEmployee, DbSession
from app.core.errors import NotFoundError
from app.models import Employee, LeaveType
from app.schemas.employees import EmployeeOut, LeaveBalanceResponse
from app.services.leave_service import LeaveDataError, get_leave_balance_summary

router = APIRouter(prefix="/api", tags=["employees"])


def _employee_out(e: Employee) -> EmployeeOut:
    return EmployeeOut(
        id=e.id, employee_code=e.employee_code, full_name=e.full_name, email=e.email,
        department=e.department, designation=e.designation,
        manager_name=e.manager.full_name if e.manager else None,
        manager_email=e.manager.email if e.manager else None,
        date_of_joining=e.date_of_joining,
    )


@router.get("/employees", response_model=list[EmployeeOut])
def list_employees(db: DbSession):
    """Public directory used by the employee switcher (no leave data here)."""
    emps = db.scalars(
        select(Employee).where(Employee.is_active.is_(True))
        .options(selectinload(Employee.manager)).order_by(Employee.employee_code)
    ).all()
    return [_employee_out(e) for e in emps]


@router.get("/me", response_model=EmployeeOut)
def me(employee: CurrentEmployee):
    return _employee_out(employee)


@router.get("/me/leave-balance", response_model=LeaveBalanceResponse)
def my_leave_balance(
    employee: CurrentEmployee,
    db: DbSession,
    year: int | None = Query(None, ge=2000, le=2100),
    leave_type: LeaveType | None = Query(None),
):
    try:
        balances = get_leave_balance_summary(db, employee.id, year=year, leave_type=leave_type)
    except LeaveDataError as exc:
        raise NotFoundError(str(exc)) from exc
    return LeaveBalanceResponse(employee_code=employee.employee_code, employee_name=employee.full_name,
                                balances=balances)
