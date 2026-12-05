from datetime import date

from pydantic import BaseModel


class EmployeeOut(BaseModel):
    id: int
    employee_code: str
    full_name: str
    email: str
    department: str
    designation: str
    manager_name: str | None
    manager_email: str | None
    date_of_joining: date


class LeaveBalanceOut(BaseModel):
    leave_type: str
    year: int
    allotted: float
    carried_forward_in: float
    used: float
    pending: float
    available: float
    carry_forward_allowed: bool
    max_carry_forward: float
    projected_carry_forward: float
    projected_lapse: float
    policy_reference: str


class LeaveBalanceResponse(BaseModel):
    employee_code: str
    employee_name: str
    balances: list[LeaveBalanceOut]
