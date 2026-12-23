import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

MAX_SQL = 20_000


class QueryIn(BaseModel):
    sql: str = Field(min_length=1, max_length=MAX_SQL)
    source: Literal["manual", "ai"] = "manual"  # a label for history only; not security relevant
    question: str | None = Field(default=None, max_length=2000)


class IssueOut(BaseModel):
    code: str
    message: str


class ValidateOut(BaseModel):
    valid: bool
    kind: str | None
    errors: list[IssueOut]
    warnings: list[str]
    tables: list[str]


class ColumnOut(BaseModel):
    name: str
    type: str


class QueryResultOut(BaseModel):
    connection_id: uuid.UUID
    columns: list[ColumnOut]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    truncated_reason: str | None
    max_rows: int
    duration_ms: int
    warnings: list[str]
