import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_TEXT = 2000
MAX_SQL = 20000


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_TEXT * 2)


class GenerateIn(BaseModel):
    question: str = Field(min_length=3, max_length=MAX_TEXT)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=10)


class SqlIn(BaseModel):
    sql: str = Field(min_length=1, max_length=MAX_SQL)


class FixIn(SqlIn):
    error: str = Field(min_length=1, max_length=MAX_TEXT)


class UsageOut(BaseModel):
    model: str
    input_tokens: int
    output_tokens: int


class ContextOut(BaseModel):
    tables_in_prompt: int
    total_tables: int
    narrowed: bool


class AIResultOut(BaseModel):
    connection_id: uuid.UUID
    task: str
    sql: str | None
    explanation: str
    assumptions: list[str]
    suggestions: list[str]
    tables_used: list[str]
    is_read_only: bool
    warnings: list[str]
    usage: UsageOut
    context: ContextOut


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: Literal["user", "assistant"]
    task: str
    content: str
    question: str | None
    result: AIResultOut | None
    created_at: datetime
