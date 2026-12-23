"""Plans, subscriptions and usage metering (Stage 9)."""
import uuid
from datetime import date, datetime

from sqlalchemy import (CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, func, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin
from app.models.identity import UUIDFK


class SubscriptionPlan(Base, IdMixin, TimestampMixin):
    __tablename__ = "subscription_plans"
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    price_cents: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # a missing key means "unlimited"
    limits: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))


class Subscription(Base, IdMixin, TimestampMixin):
    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint("status in ('active','canceled','past_due')", name="status"),
        # at most one active subscription per organization
        Index("uq_subscriptions_one_active", "organization_id", unique=True, postgresql_where=text("status = 'active'")),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("subscription_plans.id"))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    external_customer_id: Mapped[str | None] = mapped_column(String(120))  # stay null until a payment provider exists
    external_subscription_id: Mapped[str | None] = mapped_column(String(120))
    plan: Mapped[SubscriptionPlan] = relationship(lazy="selectin")


class UsageRecord(Base, IdMixin):
    __tablename__ = "usage_records"
    __table_args__ = (Index("ix_usage_org_metric_period", "organization_id", "metric", "period_start"),
                      CheckConstraint("quantity >= 0", name="quantity"))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="SET NULL"))
    metric: Mapped[str] = mapped_column(String(30))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    period_start: Mapped[date] = mapped_column(Date)  # first day of the UTC calendar month
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
