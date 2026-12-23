"""Query history: users see their own runs; roles with history:read_all can browse the organization's."""
from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.repositories.content import HistoryRepository, HistoryRow
from app.schemas.content import HistoryOut, HistoryPage
from app.services.audit import AuditService


def _out(r: HistoryRow) -> HistoryOut:
    h = r.item
    return HistoryOut(id=h.id, connection_id=h.connection_id, connection_name=r.connection_name, user_id=h.user_id, user_name=r.user_name,
                      user_email=r.user_email, question=h.question, sql_text=h.sql_text, source=h.source, status=h.status,
                      error_code=h.error_code, duration_ms=h.duration_ms, row_count=h.row_count, created_at=h.created_at)


class HistoryService:
    def __init__(self, db: AsyncSession, audit: AuditService):
        self.db, self.audit, self.repo = db, audit, HistoryRepository(db)

    async def list(self, org_id: uuid.UUID, user_id: uuid.UUID, can_see_all: bool, *, scope: str, **filters) -> HistoryPage:
        if scope == "all" and not can_see_all:
            raise PermissionDenied("Insufficient permissions")
        rows, total = await self.repo.list(org_id, None if scope == "all" else user_id, **filters)
        return HistoryPage(items=[_out(r) for r in rows], total=total, limit=filters["limit"], offset=filters["offset"])

    async def get(self, org_id: uuid.UUID, user_id: uuid.UUID, can_see_all: bool, hid: uuid.UUID) -> HistoryOut:
        r = await self.repo.get(org_id, hid, None if can_see_all else user_id)
        if r is None:
            raise NotFound("History entry not found")
        return _out(r)

    async def delete(self, org_id: uuid.UUID, user_id: uuid.UUID, hid: uuid.UUID) -> None:
        if not await self.repo.delete(org_id, user_id, hid):  # own entries only
            raise NotFound("History entry not found")
        await self.audit.log("history.delete", actor_id=user_id, org_id=org_id, resource_type="query_history", resource_id=hid)
