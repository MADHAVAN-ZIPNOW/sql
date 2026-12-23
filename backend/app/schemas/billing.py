import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class PlanOut(BaseModel):
    code: str
    name: str
    price_cents: int
    limits: dict[str, int]  # a missing key means unlimited


class UsageLine(BaseModel):
    key: str  # a limit key, e.g. queries_per_month
    label: str
    used: int
    limit: int | None  # None = unlimited


class SubscriptionOut(BaseModel):
    plan: PlanOut
    status: str
    period_start: datetime
    usage: list[UsageLine]
    payment_provider: str | None = None  # None until a billing provider is integrated


class ChangePlanIn(BaseModel):
    plan_code: str = Field(min_length=1, max_length=30)
