"""Plan limits, usage metering and the (provider-less) subscription stub."""
from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.models.billing import SubscriptionPlan
from app.repositories.billing import BillingRepository
from app.schemas.billing import ChangePlanIn, PlanOut, SubscriptionOut, UsageLine
from app.services.audit import AuditService

# metric recorded in usage_records -> the plan limit that caps it
METRIC_LIMIT = {"query_executed": "queries_per_month", "ai_request": "ai_requests_per_month"}
LABELS = {"queries_per_month": "Queries this month", "ai_requests_per_month": "AI requests this month",
          "max_connections": "Database connections", "max_members": "Members (incl. pending invitations)"}


class QuotaExceeded(AppError):
    status_code, code = 402, "QUOTA_EXCEEDED"  # not 429: that code means "slow down", this one means "change plan or wait"


class PaymentRequired(AppError):
    status_code, code = 402, "PAYMENT_REQUIRED"


def plan_out(p: SubscriptionPlan) -> PlanOut:
    return PlanOut(code=p.code, name=p.name, price_cents=p.price_cents, limits={k: int(v) for k, v in (p.limits or {}).items()})


class BillingService:
    def __init__(self, db: AsyncSession, audit: AuditService | None = None):
        self.db, self.audit, self.repo = db, audit, BillingRepository(db)

    async def start(self, org_id: uuid.UUID, plan_code: str = "free") -> None:
        """Every new organization starts on Free unless the caller says otherwise."""
        free = await self.repo.plan_by_code(plan_code)
        if free is not None:
            await self.repo.start(org_id, free)

    async def plan_for(self, org_id: uuid.UUID) -> SubscriptionPlan:
        sub = await self.repo.active(org_id)
        if sub is not None:
            return sub.plan
        free = await self.repo.plan_by_code("free")  # an organization without a row is treated as Free, never as unlimited
        if free is None:
            raise AppError("Billing plans are not configured")
        return free

    async def limit(self, org_id: uuid.UUID, key: str) -> int | None:
        v = (await self.plan_for(org_id)).limits.get(key)
        return None if v is None else int(v)

    # ---- metering ----
    async def enforce(self, org_id: uuid.UUID, metric: str) -> None:
        key = METRIC_LIMIT[metric]
        limit = await self.limit(org_id, key)
        if limit is None:
            return
        used = await self.repo.used(org_id, metric)
        if used >= limit:
            plan = await self.plan_for(org_id)
            raise QuotaExceeded(f"Your {plan.name} plan allows {limit} per month and you have used {used}. Upgrade your plan or wait for next month.",
                                {"limit_key": key, "limit": limit, "used": used, "plan": plan.code})

    def record(self, org_id: uuid.UUID, user_id: uuid.UUID | None, metric: str, quantity: int = 1) -> None:
        if quantity > 0:
            self.repo.add_usage(org_id=org_id, user_id=user_id, metric=metric, quantity=quantity)

    async def enforce_count(self, org_id: uuid.UUID, key: str, current: int, noun: str) -> None:
        limit = await self.limit(org_id, key)
        if limit is not None and current >= limit:
            plan = await self.plan_for(org_id)
            raise QuotaExceeded(f"Your {plan.name} plan allows {limit} {noun}. Upgrade your plan to add more.",
                                {"limit_key": key, "limit": limit, "used": current, "plan": plan.code})

    async def enforce_connections(self, org_id: uuid.UUID) -> None:
        await self.enforce_count(org_id, "max_connections", await self.repo.connection_count(org_id), "database connections")

    async def members_total(self, org_id: uuid.UUID) -> int:
        return await self.repo.member_count(org_id) + await self.repo.pending_invites(org_id)

    async def enforce_members(self, org_id: uuid.UUID, *, extra_seat: bool = True) -> None:
        await self.enforce_count(org_id, "max_members", await self.members_total(org_id) - (0 if extra_seat else 1), "members")

    # ---- subscription API ----
    async def plans(self) -> list[PlanOut]:
        return [plan_out(p) for p in await self.repo.plans()]

    async def current(self, org_id: uuid.UUID) -> SubscriptionOut:
        sub = await self.repo.active(org_id)
        plan = await self.plan_for(org_id)
        used = await self.repo.usage_by_metric(org_id)
        counts = {"max_connections": await self.repo.connection_count(org_id), "max_members": await self.members_total(org_id)}
        values = {"queries_per_month": used.get("query_executed", 0), "ai_requests_per_month": used.get("ai_request", 0), **counts}
        lines = [UsageLine(key=k, label=LABELS[k], used=values[k], limit=(int(plan.limits[k]) if k in plan.limits else None)) for k in LABELS]
        from datetime import datetime, timezone
        return SubscriptionOut(plan=plan_out(plan), status=sub.status if sub else "active",
                               period_start=sub.current_period_start if sub else datetime.now(timezone.utc), usage=lines)

    async def change_plan(self, org_id: uuid.UUID, actor, body: ChangePlanIn) -> SubscriptionOut:
        target = await self.repo.plan_by_code(body.plan_code)
        if target is None:
            raise NotFound("Plan not found")
        cur = await self.plan_for(org_id)
        if target.code == cur.code:
            raise Conflict("You are already on this plan")
        if target.price_cents > cur.price_cents and not get_settings().billing_allow_unpaid_upgrades:
            # No payment provider is integrated yet: refuse paid upgrades instead of granting them for free.
            raise PaymentRequired("Paid plans need a payment method, and online payments are not available yet. Contact sales.")
        for key, noun, n in (("max_connections", "database connections", await self.repo.connection_count(org_id)),
                             ("max_members", "members", await self.members_total(org_id))):
            lim = target.limits.get(key)
            if lim is not None and n > int(lim):  # never leave an organization over its own limit
                raise Conflict(f"You have {n} {noun} but the {target.name} plan allows {lim}. Remove some first.",
                               {"limit_key": key, "limit": int(lim), "used": n})
        sub = await self.repo.active(org_id)
        if sub is not None:
            await self.repo.cancel(sub)
        await self.repo.start(org_id, target)
        if self.audit:
            await self.audit.log("subscription.change", actor_id=actor.id, org_id=org_id, resource_type="subscription",
                                 meta={"from": cur.code, "to": target.code})
        return await self.current(org_id)
