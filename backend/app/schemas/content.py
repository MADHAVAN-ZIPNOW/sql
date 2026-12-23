import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.query import MAX_SQL, QueryResultOut

Visibility = Literal["private", "shared", "org"]
ChartType = Literal["bar", "line", "area", "pie", "number", "table"]


# ---------- history ----------
class HistoryOut(BaseModel):
    id: uuid.UUID
    connection_id: uuid.UUID
    connection_name: str
    user_id: uuid.UUID
    user_name: str
    user_email: str
    question: str | None
    sql_text: str
    source: str
    status: str
    error_code: str | None
    duration_ms: int | None
    row_count: int | None
    created_at: datetime


class HistoryPage(BaseModel):
    items: list[HistoryOut]
    total: int
    limit: int
    offset: int


# ---------- saved queries ----------
def _clean_tags(v: list[str]) -> list[str]:
    out: list[str] = []
    for t in v:
        t = t.strip().lower()
        if t and t not in out:
            out.append(t)
    if any(len(t) > 40 for t in out):
        raise ValueError("Tags are limited to 40 characters")
    return out


class SavedQueryCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    sql: str = Field(min_length=1, max_length=MAX_SQL)
    connection_id: uuid.UUID
    folder_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=10)
    visibility: Visibility = "private"
    _t = field_validator("tags")(_clean_tags)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Title is required")
        return v


class SavedQueryUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    sql: str | None = Field(default=None, min_length=1, max_length=MAX_SQL)
    connection_id: uuid.UUID | None = None
    folder_id: uuid.UUID | None = None
    move_to_root: bool = False  # folder_id=None means "unchanged", so moving out of a folder is explicit
    tags: list[str] | None = Field(default=None, max_length=10)
    visibility: Visibility | None = None

    @field_validator("tags")
    @classmethod
    def _t(cls, v):
        return None if v is None else _clean_tags(v)


class SavedQueryOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    sql: str
    connection_id: uuid.UUID
    folder_id: uuid.UUID | None
    tags: list[str]
    visibility: str
    author_id: uuid.UUID
    author_name: str
    is_owner: bool
    can_edit: bool
    created_at: datetime
    updated_at: datetime


class ShareIn(BaseModel):
    user_id: uuid.UUID
    can_edit: bool = False


class SharesIn(BaseModel):
    shares: list[ShareIn] = Field(max_length=50)


class ShareOut(BaseModel):
    user_id: uuid.UUID
    user_name: str
    user_email: str
    can_edit: bool


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None


class FolderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None
    move_to_root: bool = False


class FolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None
    owner_id: uuid.UUID


# ---------- dashboards ----------
class ChartConfig(BaseModel):
    """What to plot: `x` is the category/label column, `y` the value columns."""
    model_config = ConfigDict(extra="forbid")
    x: str | None = Field(default=None, max_length=200)
    y: list[str] = Field(default_factory=list, max_length=6)
    stacked: bool = False


class DashboardIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class DashboardUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class WidgetIn(BaseModel):
    saved_query_id: uuid.UUID
    title: str = Field(min_length=1, max_length=120)
    chart_type: ChartType
    chart_config: ChartConfig = Field(default_factory=ChartConfig)


class WidgetUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    chart_type: ChartType | None = None
    chart_config: ChartConfig | None = None
    position: int | None = Field(default=None, ge=0, le=1000)


class WidgetOut(BaseModel):
    id: uuid.UUID
    saved_query_id: uuid.UUID
    saved_query_title: str
    connection_id: uuid.UUID
    title: str
    chart_type: str
    chart_config: ChartConfig
    position: int


class DashboardSummary(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    owner_id: uuid.UUID
    owner_name: str
    is_owner: bool
    widget_count: int
    updated_at: datetime


class DashboardOut(DashboardSummary):
    widgets: list[WidgetOut]


class WidgetData(BaseModel):
    widget_id: uuid.UUID
    status: Literal["ok", "error"]
    result: QueryResultOut | None = None
    error: str | None = None
