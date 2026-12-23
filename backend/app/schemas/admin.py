import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


# ---- analytics ----
class Totals(BaseModel):
    queries: int
    succeeded: int
    failed: int  # database error or timeout
    blocked: int  # rejected by validation
    success_rate: float | None  # succeeded / queries, None when there were none
    avg_duration_ms: int | None  # successful queries only
    ai_generated: int  # queries that came from the AI assistant


class DayPoint(BaseModel):
    day: date
    success: int
    error: int
    timeout: int
    blocked: int


class NamedCount(BaseModel):
    name: str
    count: int


class AnalyticsOut(BaseModel):
    days: int
    totals: Totals
    daily: list[DayPoint]
    by_source: list[NamedCount]
    by_connection: list[NamedCount]
    top_users: list[NamedCount] | None  # only for people allowed to see the whole organization's history


class UsageMetric(BaseModel):
    metric: str
    label: str
    this_month: int
    last_month: int


class UsageOut(BaseModel):
    month: date
    metrics: list[UsageMetric]


class MonitorItem(BaseModel):
    id: uuid.UUID
    created_at: datetime
    user_name: str
    connection_name: str
    status: str
    error_code: str | None
    duration_ms: int | None
    sql_text: str  # truncated


class MonitorOut(BaseModel):
    days: int
    slowest: list[MonitorItem]
    failing: list[MonitorItem]


# ---- audit / security ----
class AuditItem(BaseModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    actor_id: uuid.UUID | None
    actor_name: str | None
    resource_type: str | None
    resource_id: str | None
    ip: str | None
    user_agent: str | None
    request_id: str | None
    metadata: dict[str, Any]


class AuditPage(BaseModel):
    items: list[AuditItem]
    next_cursor: str | None


class SecurityItem(BaseModel):
    id: uuid.UUID
    created_at: datetime
    type: str
    severity: str
    user_id: uuid.UUID | None
    user_name: str | None
    details: dict[str, Any]


class SecurityPage(BaseModel):
    items: list[SecurityItem]
    next_cursor: str | None


# ---- platform admin ----
class PlatformOrg(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    owner_email: str
    created_at: datetime
    plan: str
    members: int
    connections: int
    queries_this_month: int
    ai_this_month: int


class PlatformOrgPage(BaseModel):
    items: list[PlatformOrg]
    total: int


class PlatformUser(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    email_verified: bool
    is_super_admin: bool
    organizations: int
    last_login_at: datetime | None
    created_at: datetime


class PlatformUserPage(BaseModel):
    items: list[PlatformUser]
    total: int


class UserActiveIn(BaseModel):
    is_active: bool


class PlatformSummary(BaseModel):
    organizations: int
    users: int
    active_users_30d: int
    queries_this_month: int
    ai_requests_this_month: int
    ai_tokens_this_month: int
    plans: list[NamedCount]
