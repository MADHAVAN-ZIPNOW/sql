"""Organization analytics. Aggregates only; SQL text appears solely in the query monitor, for people who may read all history."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.admin import AnalyticsRepository
from app.schemas.admin import (AnalyticsOut, DayPoint, MonitorItem, MonitorOut, NamedCount, Totals, UsageMetric, UsageOut)

METRIC_LABELS = {"query_executed": "Queries executed", "ai_request": "AI requests", "ai_tokens": "AI tokens"}


def _item(row) -> MonitorItem:
    h, user_name, conn_name = row
    return MonitorItem(id=h.id, created_at=h.created_at, user_name=user_name, connection_name=conn_name, status=h.status,
                       error_code=h.error_code, duration_ms=h.duration_ms, sql_text=h.sql_text[:500])


class AnalyticsService:
    def __init__(self, db: AsyncSession):
        self.repo = AnalyticsRepository(db)

    async def dashboard(self, org_id: uuid.UUID, days: int, *, include_users: bool) -> AnalyticsOut:
        total, ok, failed, blocked, avg, ai = await self.repo.totals(org_id, days)
        daily = await self.repo.daily(org_id, days)
        today = datetime.now(timezone.utc).date()
        points = []
        for i in range(days - 1, -1, -1):  # zero-filled so a quiet day is a visible zero, not a missing point
            d = today - timedelta(days=i)
            c = daily.get(d, {})
            points.append(DayPoint(day=d, success=c.get("success", 0), error=c.get("error", 0), timeout=c.get("timeout", 0), blocked=c.get("blocked", 0)))
        return AnalyticsOut(
            days=days,
            totals=Totals(queries=int(total), succeeded=int(ok), failed=int(failed), blocked=int(blocked),
                          success_rate=round(ok / total, 4) if total else None, avg_duration_ms=int(avg) if avg is not None else None, ai_generated=int(ai)),
            daily=points,
            by_source=[NamedCount(name=n, count=c) for n, c in await self.repo.by_source(org_id, days)],
            by_connection=[NamedCount(name=n, count=c) for n, c in await self.repo.by_connection(org_id, days)],
            top_users=[NamedCount(name=n, count=c) for n, c in await self.repo.top_users(org_id, days)] if include_users else None)

    async def usage(self, org_id: uuid.UUID) -> UsageOut:
        month, this, prev = await self.repo.usage_two_months(org_id)
        return UsageOut(month=month, metrics=[UsageMetric(metric=m, label=label, this_month=this.get(m, 0), last_month=prev.get(m, 0))
                                              for m, label in METRIC_LABELS.items()])

    async def monitor(self, org_id: uuid.UUID, days: int) -> MonitorOut:
        return MonitorOut(days=days, slowest=[_item(r) for r in await self.repo.monitor(org_id, days, slow=True)],
                          failing=[_item(r) for r in await self.repo.monitor(org_id, days, slow=False)])
