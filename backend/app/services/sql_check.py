"""Adapter used by the AI service: runs the real validator on generated SQL and reports it as advisory flags.

There is a single definition of "safe SQL" (`sql_validator`); the execution endpoint enforces it, this only surfaces it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.services.sql_validator import validate


@dataclass
class SqlCheck:
    parsed: bool
    read_only: bool
    tables: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def check_sql(sql: str, engine: str, known: set[tuple[str, str]], default_schema: str | None = None) -> SqlCheck:
    v = validate(sql, engine, known, default_schema, advise=False)
    return SqlCheck(parsed=v.parsed, read_only=v.ok, tables=v.tables, warnings=v.messages)
