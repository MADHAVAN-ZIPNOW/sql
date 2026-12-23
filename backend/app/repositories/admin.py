"""Read-side queries for analytics, the audit viewer and platform administration."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import Subscription, SubscriptionPlan, UsageRecord
from app.models.content import QueryHistory
from app.models.identity import (AuditLog, Organization, OrganizationMember, RefreshToken, SecurityEvent, User, UserRole,
                                 Role)
from app.models.tenancy import DatabaseConnection
from app.repositories.billing import month_start


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


class AnalyticsRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    def _h(self, org_id: uuid.UUID, days: int):
        return and_(QueryHistory.organization_id == org_id, QueryHistory.created_at >= _since(days))

    async def totals(self, org_id: uuid.UUID, days: int):
        h = QueryHistory
        q = select(func.count(), func.count().filter(h.status == "success"), func.count().filter(h.status.in_(["error", "timeout"])),
                   func.count().filter(h.status == "blocked"), func.avg(h.duration_ms).filter(h.status == "success"),
                   func.count().filter(h.source == "ai")).where(self._h(org_id, days))
        return (await self.s.execute(q)).one()

    async def daily(self, org_id: uuid.UUID, days: int) -> dict[date, dict[str, int]]:
        h = QueryHistory
        day = func.date_trunc("day", h.created_at.op("AT TIME ZONE")("UTC")).label("d")
        q = select(day, h.status, func.count()).where(self._h(org_id, days)).group_by(day, h.status)
        out: dict[date, dict[str, int]] = {}
        for d, st, n in (await self.s.execute(q)).all():
            out.setdefault(d.date(), {})[st] = int(n)
        return out

    async def by_source(self, org_id: uuid.UUID, days: int) -> list[tuple[str, int]]:
        q = select(QueryHistory.source, func.count()).where(self._h(org_id, days)).group_by(QueryHistory.source)
        return [(s, int(n)) for s, n in (await self.s.execute(q)).all()]

    async def by_connection(self, org_id: uuid.UUID, days: int, limit: int = 8) -> list[tuple[str, int]]:
        q = (select(DatabaseConnection.name, func.count().label("n")).select_from(QueryHistory)
             .join(DatabaseConnection, and_(DatabaseConnection.organization_id == QueryHistory.organization_id,
                                            DatabaseConnection.id == QueryHistory.connection_id))
             .where(self._h(org_id, days)).group_by(DatabaseConnection.name).order_by(func.count().desc()).limit(limit))
        return [(s, int(n)) for s, n in (await self.s.execute(q)).all()]

    async def top_users(self, org_id: uuid.UUID, days: int, limit: int = 8) -> list[tuple[str, int]]:
        q = (select(User.full_name, func.count().label("n")).select_from(QueryHistory).join(User, User.id == QueryHistory.user_id)
             .where(self._h(org_id, days)).group_by(User.id, User.full_name).order_by(func.count().desc()).limit(limit))
        return [(s, int(n)) for s, n in (await self.s.execute(q)).all()]

    async def usage_two_months(self, org_id: uuid.UUID) -> tuple[date, dict[str, int], dict[str, int]]:
        this = month_start()
        prev = (this - timedelta(days=1)).replace(day=1)
        q = select(UsageRecord.period_start, UsageRecord.metric, func.sum(UsageRecord.quantity)).where(
            UsageRecord.organization_id == org_id, UsageRecord.period_start.in_([this, prev])).group_by(UsageRecord.period_start, UsageRecord.metric)
        a: dict[str, int] = {}
        b: dict[str, int] = {}
        for p, m, n in (await self.s.execute(q)).all():
            (a if p == this else b)[m] = int(n)
        return this, a, b

    async def monitor(self, org_id: uuid.UUID, days: int, *, slow: bool, limit: int = 10):
        h = QueryHistory
        q = (select(h, User.full_name, DatabaseConnection.name).join(User, User.id == h.user_id)
             .join(DatabaseConnection, and_(DatabaseConnection.organization_id == h.organization_id, DatabaseConnection.id == h.connection_id))
             .where(self._h(org_id, days)))
        if slow:
            q = q.where(h.status == "success", h.duration_ms.is_not(None)).order_by(h.duration_ms.desc())
        else:
            q = q.where(h.status != "success").order_by(h.created_at.desc())
        return (await self.s.execute(q.limit(limit))).all()


class AuditViewRepository:
    """Org-scoped audit and security feeds, newest first, keyset-paginated."""

    def __init__(self, s: AsyncSession):
        self.s = s

    async def audit(self, org_id: uuid.UUID, *, action: str | None, actor_id: uuid.UUID | None, resource_type: str | None,
                    since: datetime | None, until: datetime | None, cursor: tuple[datetime, uuid.UUID] | None, limit: int):
        a = AuditLog
        q = (select(a, User.full_name).outerjoin(User, User.id == a.actor_id).where(a.organization_id == org_id))
        if action:
            q = q.where(a.action.startswith(action, autoescape=True))
        if actor_id:
            q = q.where(a.actor_id == actor_id)
        if resource_type:
            q = q.where(a.resource_type == resource_type)
        if since:
            q = q.where(a.created_at >= since)
        if until:
            q = q.where(a.created_at < until)
        if cursor:
            q = q.where(tuple_(a.created_at, a.id) < tuple_(*cursor))
        return (await self.s.execute(q.order_by(a.created_at.desc(), a.id.desc()).limit(limit + 1))).all()

    async def actions(self, org_id: uuid.UUID) -> list[str]:
        q = select(AuditLog.action).where(AuditLog.organization_id == org_id).distinct().order_by(AuditLog.action)
        return [r[0] for r in (await self.s.execute(q)).all()]

    async def security(self, org_id: uuid.UUID, *, type_: str | None, severity: str | None, since: datetime | None,
                       until: datetime | None, cursor: tuple[datetime, uuid.UUID] | None, limit: int):
        e = SecurityEvent
        q = select(e, User.full_name).outerjoin(User, User.id == e.user_id).where(e.organization_id == org_id)
        if type_:
            q = q.where(e.type == type_)
        if severity:
            q = q.where(e.severity == severity)
        if since:
            q = q.where(e.created_at >= since)
        if until:
            q = q.where(e.created_at < until)
        if cursor:
            q = q.where(tuple_(e.created_at, e.id) < tuple_(*cursor))
        return (await self.s.execute(q.order_by(e.created_at.desc(), e.id.desc()).limit(limit + 1))).all()

    async def event_types(self, org_id: uuid.UUID) -> list[str]:
        q = select(SecurityEvent.type).where(SecurityEvent.organization_id == org_id).distinct().order_by(SecurityEvent.type)
        return [r[0] for r in (await self.s.execute(q)).all()]


class PlatformRepository:
    """Cross-tenant metadata for super admins. Never selects customer SQL, results or credentials."""

    def __init__(self, s: AsyncSession):
        self.s = s

    async def orgs(self, q: str | None, limit: int, offset: int):
        o = Organization
        month = month_start()
        members = select(func.count()).select_from(OrganizationMember).where(
            OrganizationMember.organization_id == o.id, OrganizationMember.status == "active").scalar_subquery()
        conns = select(func.count()).select_from(DatabaseConnection).where(DatabaseConnection.organization_id == o.id).scalar_subquery()

        def usage(metric: str):
            return select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
                UsageRecord.organization_id == o.id, UsageRecord.metric == metric, UsageRecord.period_start == month).scalar_subquery()

        plan = (select(SubscriptionPlan.code).join(Subscription, Subscription.plan_id == SubscriptionPlan.id)
                .where(Subscription.organization_id == o.id, Subscription.status == "active").scalar_subquery())
        base = select(o, User.email, func.coalesce(plan, "free"), members, conns, usage("query_executed"), usage("ai_request")).join(User, User.id == o.owner_id)
        cnt = select(func.count()).select_from(o)
        if q:
            cond = or_(o.name.icontains(q, autoescape=True), o.slug.icontains(q, autoescape=True))
            base, cnt = base.where(cond), cnt.where(cond)
        rows = (await self.s.execute(base.order_by(o.created_at.desc(), o.id).limit(limit).offset(offset))).all()
        return rows, int((await self.s.execute(cnt)).scalar_one())

    async def users(self, q: str | None, limit: int, offset: int):
        u = User
        orgs = select(func.count()).select_from(OrganizationMember).where(
            OrganizationMember.user_id == u.id, OrganizationMember.status == "active").scalar_subquery()
        sa = select(func.count()).select_from(UserRole).join(Role, Role.id == UserRole.role_id).where(
            UserRole.user_id == u.id, Role.name == "super_admin").scalar_subquery()
        base, cnt = select(u, orgs, sa), select(func.count()).select_from(u)
        if q:
            cond = or_(u.email.icontains(q, autoescape=True), u.full_name.icontains(q, autoescape=True))
            base, cnt = base.where(cond), cnt.where(cond)
        rows = (await self.s.execute(base.order_by(u.created_at.desc(), u.id).limit(limit).offset(offset))).all()
        return rows, int((await self.s.execute(cnt)).scalar_one())

    async def user(self, uid: uuid.UUID) -> User | None:
        return await self.s.get(User, uid)

    async def revoke_sessions(self, uid: uuid.UUID) -> None:
        from sqlalchemy import update
        await self.s.execute(update(RefreshToken).where(RefreshToken.user_id == uid, RefreshToken.revoked_at.is_(None))
                             .values(revoked_at=func.now()))

    async def summary(self):
        month = month_start()
        n_orgs = (await self.s.execute(select(func.count()).select_from(Organization))).scalar_one()
        n_users = (await self.s.execute(select(func.count()).select_from(User))).scalar_one()
        active = (await self.s.execute(select(func.count()).select_from(User).where(User.last_login_at >= _since(30)))).scalar_one()
        use = dict((await self.s.execute(select(UsageRecord.metric, func.sum(UsageRecord.quantity)).where(
            UsageRecord.period_start == month).group_by(UsageRecord.metric))).all())
        plans = (await self.s.execute(
            select(func.coalesce(SubscriptionPlan.code, "free"), func.count()).select_from(Organization)
            .outerjoin(Subscription, and_(Subscription.organization_id == Organization.id, Subscription.status == "active"))
            .outerjoin(SubscriptionPlan, SubscriptionPlan.id == Subscription.plan_id).group_by(SubscriptionPlan.code))).all()
        return n_orgs, n_users, active, {k: int(v) for k, v in use.items()}, [(c, int(n)) for c, n in plans]
