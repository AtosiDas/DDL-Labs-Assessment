"""Shared FastAPI dependencies.

Active-user scoping: there is no real login in this demo, so the frontend sends the
selected employee in the `X-Employee-Id` header (numeric id or code such as "E004").
Every employee-scoped endpoint and tool resolves the employee ONLY from this header —
never from request bodies or LLM output — so one employee cannot read another's data.
"""
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnauthorizedError
from app.db.session import get_db
from app.models import Employee

DbSession = Annotated[Session, Depends(get_db)]


def get_current_employee(
    db: DbSession,
    x_employee_id: Annotated[str | None, Header(description="Active employee: id or code, e.g. E004")] = None,
) -> Employee:
    if not x_employee_id or not x_employee_id.strip():
        raise UnauthorizedError("Missing X-Employee-Id header: select an employee first.")
    key = x_employee_id.strip()
    if key.isdigit():
        emp = db.get(Employee, int(key))
    else:
        emp = db.scalar(select(Employee).where(Employee.employee_code == key.upper()))
    if emp is None or not emp.is_active:
        raise NotFoundError(f"Employee '{key}' not found.")
    return emp


CurrentEmployee = Annotated[Employee, Depends(get_current_employee)]
