"""Admin / activity views (no auth in this demo — would sit behind an admin role in production)."""
from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DbSession
from app.models import Employee, ToolCallLog
from app.schemas.chat import ToolCallLogOut

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/tool-calls", response_model=list[ToolCallLogOut])
def tool_call_log(
    db: DbSession,
    limit: int = Query(100, ge=1, le=500),
    tool_name: str | None = Query(None),
    employee_code: str | None = Query(None),
    conversation_id: str | None = Query(None),
):
    """Every tool call the agent made: name, input, output, status, duration, timestamp."""
    stmt = select(ToolCallLog, Employee.employee_code).outerjoin(Employee, Employee.id == ToolCallLog.employee_id)
    if tool_name:
        stmt = stmt.where(ToolCallLog.tool_name == tool_name)
    if employee_code:
        stmt = stmt.where(Employee.employee_code == employee_code.upper())
    if conversation_id:
        stmt = stmt.where(ToolCallLog.conversation_id == conversation_id)
    rows = db.execute(stmt.order_by(ToolCallLog.id.desc()).limit(limit)).all()
    return [ToolCallLogOut(
        id=log.id, conversation_id=log.conversation_id, employee_id=log.employee_id, employee_code=code,
        tool_name=log.tool_name, input=log.input, output=log.output, status=log.status.value,
        error_message=log.error_message, duration_ms=log.duration_ms, created_at=log.created_at,
    ) for log, code in rows]
