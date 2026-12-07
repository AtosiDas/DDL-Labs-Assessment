"""Audit log of every tool call (name, input, output, status, timing) — shown in the Admin view."""
from __future__ import annotations

import json
import time

from sqlalchemy.orm import Session

from app.models import ToolCallLog, ToolCallStatus

MAX_LOGGED_CHARS = 20_000


def _jsonable(value):
    """Make sure the value is JSON-serialisable and not huge."""
    text = json.dumps(value, default=str)
    if len(text) > MAX_LOGGED_CHARS:
        return {"truncated": True, "preview": text[:MAX_LOGGED_CHARS]}
    return json.loads(text)


def log_tool_call(db: Session, conversation_id: str | None, employee_id: int | None, tool_name: str,
                  tool_input, output, status: ToolCallStatus, error: str | None, started: float) -> ToolCallLog:
    row = ToolCallLog(
        conversation_id=conversation_id, employee_id=employee_id, tool_name=tool_name,
        input=_jsonable(tool_input), output=_jsonable(output), status=status, error_message=error,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    db.add(row)
    db.flush()
    return row
