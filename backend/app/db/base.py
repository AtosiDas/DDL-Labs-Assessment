"""Declarative base and shared column helpers."""
import enum
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def TZDateTime() -> DateTime:  # noqa: N802 - reads like a type
    return DateTime(timezone=True)


def str_enum(enum_cls: type[enum.Enum], name: str) -> SAEnum:
    """Store a Python Enum as VARCHAR + CHECK constraint (portable, migration-friendly)."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )
