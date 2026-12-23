"""Data access for plans, subscriptions and usage."""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import Subscription, SubscriptionPlan, UsageRecord
from app.models.identity import OrganizationMember
from app.models.tenancy import DatabaseConnection, OrganizationInvitation


def month_start(d: date | None = None) -> date:
    d = d or datetime.now(timezone.utc).date()
    return d.replace(day=1)


class BillingRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def plans(self) -> list[SubscriptionPlan]:
        return list((await self.s.execute(select(SubscriptionPlan).order_by(SubscriptionPlan.sort_order))).scalars())

    async def plan_by_code(self, code: str) -> SubscriptionPlan | None:
        return (await self.s.execute(select(SubscriptionPlan).where(SubscriptionPlan.code == code))).scalar_one_or_none()

    async def active(self, org_id: uuid.UUID) -> Subscription | None:
        q = select(Subscription).where(Subscription.organization_id == org_id, Subscription.status == "active")
        return (await self.s.execute(q)).scalar_one_or_none()

    async def start(self, org_id: uuid.UUID, plan: SubscriptionPlan) -> Subscription:
        sub = Subscription(organization_id=org_id, plan_id=plan.id, plan=plan)
        self.s.add(sub)
        await self.s.flush()
        return sub

    async def cancel(self, sub: Subscription) -> None:
        sub.status = "canceled"
        sub.current_period_end = datetime.now(timezone.utc)
        await self.s.flush()  # the partial unique index allows one active row, so the old one must go first

    # ---- usage ----
    def add_usage(self, *, org_id: uuid.UUID, user_id: uuid.UUID | None, metric: str, quantity: int) -> None:
        self.s.add(UsageRecord(organization_id=org_id, user_id=user_id, metric=metric, quantity=quantity, period_start=month_start()))

    async def used(self, org_id: uuid.UUID, metric: str, period: date | None = None) -> int:
        q = select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
            UsageRecord.organization_id == org_id, UsageRecord.metric == metric, UsageRecord.period_start == (period or month_start()))
        return int((await self.s.execute(q)).scalar_one())

    async def usage_by_metric(self, org_id: uuid.UUID, period: date | None = None) -> dict[str, int]:
        q = select(UsageRecord.metric, func.sum(UsageRecord.quantity)).where(
            UsageRecord.organization_id == org_id, UsageRecord.period_start == (period or month_start())).group_by(UsageRecord.metric)
        return {m: int(n) for m, n in (await self.s.execute(q)).all()}

    # ---- counts that plan limits apply to ----
    async def connection_count(self, org_id: uuid.UUID) -> int:
        q = select(func.count()).select_from(DatabaseConnection).where(DatabaseConnection.organization_id == org_id)
        return int((await self.s.execute(q)).scalar_one())

    async def member_count(self, org_id: uuid.UUID) -> int:
        q = select(func.count()).select_from(OrganizationMember).where(
            OrganizationMember.organization_id == org_id, OrganizationMember.status == "active")
        return int((await self.s.execute(q)).scalar_one())

    async def pending_invites(self, org_id: uuid.UUID) -> int:
        q = select(func.count()).select_from(OrganizationInvitation).where(
            OrganizationInvitation.organization_id == org_id, OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None), OrganizationInvitation.expires_at > func.now())
        return int((await self.s.execute(q)).scalar_one())
