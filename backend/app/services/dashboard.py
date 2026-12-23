"""Dashboards: organization-visible boards of chart widgets, each backed by a saved read-only query.

Design decision: anyone with dashboard:read sees the *results* a dashboard's owner chose to publish, even without
query:execute (the usual BI model). Viewers cannot change the SQL; it is re-validated and runs read-only on every load.
"""
from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict, NotFound, PermissionDenied
from app.models.content import Dashboard
from app.models.identity import User
from app.repositories.content import DashboardRepository, SavedQueryRepository
from app.schemas.content import (ChartConfig, DashboardIn, DashboardOut, DashboardSummary, DashboardUpdate, WidgetData, WidgetIn, WidgetOut,
                                 WidgetUpdate)
from app.services.audit import AuditService
from app.services.query import QueryService

MAX_WIDGETS = 20


class TooManyWidgets(AppError):
    status_code, code = 422, "TOO_MANY_WIDGETS"


class DashboardService:
    def __init__(self, db: AsyncSession, audit: AuditService, queries: QueryService):
        self.db, self.audit, self.queries = db, audit, queries
        self.repo, self.saved = DashboardRepository(db), SavedQueryRepository(db)

    async def _get(self, org_id, did) -> Dashboard:
        d = await self.repo.get(org_id, did)
        if d is None:
            raise NotFound("Dashboard not found")
        return d

    async def _owned(self, org_id, actor: User, did) -> Dashboard:
        d = await self._get(org_id, did)
        if d.owner_id != actor.id:
            raise PermissionDenied("Only the dashboard's owner can change it")
        return d

    @staticmethod
    def _summary(d: Dashboard, owner_name: str, uid, count: int) -> DashboardSummary:
        return DashboardSummary(id=d.id, name=d.name, description=d.description, owner_id=d.owner_id, owner_name=owner_name,
                                is_owner=d.owner_id == uid, widget_count=count, updated_at=d.updated_at)

    async def list(self, org_id, uid) -> list[DashboardSummary]:
        return [self._summary(d, n, uid, c) for d, n, c in await self.repo.list(org_id)]

    async def get(self, org_id, uid, did) -> DashboardOut:
        d = await self._get(org_id, did)
        widgets = await self.repo.widgets(org_id, did)
        return DashboardOut(**self._summary(d, await self.repo.owner_name(d.owner_id), uid, len(widgets)).model_dump(),
                            widgets=[self._widget(w, q) for w, q in widgets])

    @staticmethod
    def _widget(w, q) -> WidgetOut:
        return WidgetOut(id=w.id, saved_query_id=w.saved_query_id, saved_query_title=q.title if q else "", connection_id=q.connection_id,
                         title=w.title, chart_type=w.chart_type, chart_config=ChartConfig(**(w.chart_config or {})), position=w.position)

    async def create(self, org_id, actor: User, body: DashboardIn) -> DashboardOut:
        d = self.repo.add(organization_id=org_id, owner_id=actor.id, name=body.name.strip(), description=body.description)
        try:
            await self.db.flush()
        except IntegrityError as e:
            raise Conflict("A dashboard with this name already exists") from e
        await self.db.refresh(d)
        await self.audit.log("dashboard.create", actor_id=actor.id, org_id=org_id, resource_type="dashboard", resource_id=d.id)
        return DashboardOut(**self._summary(d, actor.full_name, actor.id, 0).model_dump(), widgets=[])

    async def update(self, org_id, actor: User, did, body: DashboardUpdate) -> DashboardOut:
        d = await self._owned(org_id, actor, did)
        if body.name is not None:
            d.name = body.name.strip() or d.name
        if body.description is not None:
            d.description = body.description
        try:
            await self.db.flush()
        except IntegrityError as e:
            raise Conflict("A dashboard with this name already exists") from e
        await self.db.refresh(d)
        return await self.get(org_id, actor.id, did)

    async def delete(self, org_id, actor: User, did) -> None:
        d = await self._owned(org_id, actor, did)
        await self.repo.delete(d)
        await self.audit.log("dashboard.delete", actor_id=actor.id, org_id=org_id, resource_type="dashboard", resource_id=did)

    async def add_widget(self, org_id, actor: User, did, body: WidgetIn) -> WidgetOut:
        await self._owned(org_id, actor, did)
        count = await self.repo.widget_count(org_id, did)
        if count >= MAX_WIDGETS:
            raise TooManyWidgets(f"A dashboard can hold at most {MAX_WIDGETS} widgets")
        row = await self.saved.get_visible(org_id, actor.id, body.saved_query_id)  # you can only publish queries you can see
        if row is None:
            raise NotFound("Saved query not found")
        w = self.repo.add_widget(organization_id=org_id, dashboard_id=did, saved_query_id=body.saved_query_id, title=body.title.strip(),
                                 chart_type=body.chart_type, chart_config=body.chart_config.model_dump(), position=count)
        await self.db.flush()
        await self.db.refresh(w)
        await self.audit.log("dashboard.widget_add", actor_id=actor.id, org_id=org_id, resource_type="dashboard", resource_id=did)
        return self._widget(w, row[0])

    async def update_widget(self, org_id, actor: User, did, wid, body: WidgetUpdate) -> WidgetOut:
        await self._owned(org_id, actor, did)
        w = await self.repo.widget(org_id, did, wid)
        if w is None:
            raise NotFound("Widget not found")
        if body.title is not None:
            w.title = body.title.strip() or w.title
        if body.chart_type is not None:
            w.chart_type = body.chart_type
        if body.chart_config is not None:
            w.chart_config = body.chart_config.model_dump()
        if body.position is not None:
            w.position = body.position
        await self.db.flush()
        await self.db.refresh(w)
        return next(self._widget(x, q) for x, q in await self.repo.widgets(org_id, did) if x.id == wid)

    async def delete_widget(self, org_id, actor: User, did, wid) -> None:
        await self._owned(org_id, actor, did)
        w = await self.repo.widget(org_id, did, wid)
        if w is None:
            raise NotFound("Widget not found")
        await self.repo.delete_widget(w)

    async def data(self, org_id, actor: User, did) -> list[WidgetData]:
        await self._get(org_id, did)
        out: list[WidgetData] = []
        for w, q in await self.repo.widgets(org_id, did):
            try:  # one broken widget must not blank the whole dashboard
                res = await self.queries.execute(org_id, actor, q.connection_id, q.sql_text, record_history=False, action="dashboard.widget_run")
                out.append(WidgetData(widget_id=w.id, status="ok", result=res))
            except AppError as e:
                out.append(WidgetData(widget_id=w.id, status="error", error=e.message))
        return out
