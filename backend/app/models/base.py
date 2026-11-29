"""Declarative base and shared column types.

Models mirror docs/db/schema.sql (migration 0001). The database owns CHECK constraints and
triggers; models only declare what SQLAlchemy needs to read/write rows plus keys and indexes,
so tests/test_models.py can compare them against the migrated database.
"""

from typing import Any

from sqlalchemy import Numeric
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class Money(TypeDecorator[int]):
    """numeric(12,0) in the database, int in Python (VND has no minor unit)."""

    impl = Numeric(12, 0)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> int | None:
        return None if value is None else int(value)

    def process_result_value(self, value: Any, dialect: Dialect) -> int | None:
        return None if value is None else int(value)
