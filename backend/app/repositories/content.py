"""Tenant-scoped data access for history, saved queries and dashboards. Every method takes organization_id."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content import AIChatMessage, Dashboard, DashboardWidget, QueryHistory, SavedQuery, SavedQueryFolder, SavedQueryShare
from app.models.identity import User
from app.models.tenancy import DatabaseConnection


@dataclass
class HistoryRow:
    item: QueryHistory
    connection_name: str
    user_name: str
    user_email: str


class HistoryRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    def add(self, **kw) -> QueryHistory:
        row = QueryHistory(**kw)
        self.s.add(row)
        return row

    def _base(self, org_id, user_id, connection_id, status, source, q):
        conds = [QueryHistory.organization_id == org_id]
        if user_id is not None:
            conds.append(QueryHistory.user_id == user_id)
        if connection_id:
            conds.append(QueryHistory.connection_id == connection_id)
        if status:
            conds.append(QueryHistory.status == status)
        if source:
            conds.append(QueryHistory.source == source)
        if q:
            conds.append(or_(QueryHistory.sql_text.icontains(q, autoescape=True), QueryHistory.question.icontains(q, autoescape=True)))
        return conds

    async def list(self, org_id, user_id, *, connection_id=None, status=None, source=None, q=None, limit=25, offset=0):
        conds = self._base(org_id, user_id, connection_id, status, source, q)
        total = (await self.s.execute(select(func.count()).select_from(QueryHistory).where(*conds))).scalar_one()
        stmt = (select(QueryHistory, DatabaseConnection.name, User.full_name, User.email)
                .join(DatabaseConnection, and_(DatabaseConnection.organization_id == QueryHistory.organization_id,
                                               DatabaseConnection.id == QueryHistory.connection_id))
                .join(User, User.id == QueryHistory.user_id).where(*conds)
                .order_by(QueryHistory.created_at.desc(), QueryHistory.id).limit(limit).offset(offset))
        rows = [HistoryRow(h, c, n, e) for h, c, n, e in (await self.s.execute(stmt)).all()]
        return rows, total

    async def get(self, org_id, hid, user_id=None) -> HistoryRow | None:
        conds = [QueryHistory.organization_id == org_id, QueryHistory.id == hid]
        if user_id is not None:
            conds.append(QueryHistory.user_id == user_id)
        stmt = (select(QueryHistory, DatabaseConnection.name, User.full_name, User.email)
                .join(DatabaseConnection, and_(DatabaseConnection.organization_id == QueryHistory.organization_id,
                                               DatabaseConnection.id == QueryHistory.connection_id))
                .join(User, User.id == QueryHistory.user_id).where(*conds))
        r = (await self.s.execute(stmt)).first()
        return HistoryRow(*r) if r else None

    async def delete(self, org_id, user_id, hid) -> bool:
        res = await self.s.execute(delete(QueryHistory).where(QueryHistory.organization_id == org_id, QueryHistory.user_id == user_id,
                                                              QueryHistory.id == hid))
        return res.rowcount > 0


def visible_to(user_id: uuid.UUID):
    """Saved-query visibility: author, organization-wide, or explicitly shared."""
    return or_(SavedQuery.author_id == user_id, SavedQuery.visibility == "org",
               and_(SavedQuery.visibility == "shared",
                    exists().where(SavedQueryShare.saved_query_id == SavedQuery.id, SavedQueryShare.user_id == user_id)))


class SavedQueryRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def list(self, org_id, user_id, *, q=None, folder_id=None, tag=None, connection_id=None, mine=False, root_only=False):
        conds = [SavedQuery.organization_id == org_id, SavedQuery.author_id == user_id if mine else visible_to(user_id)]
        if q:
            conds.append(or_(SavedQuery.title.icontains(q, autoescape=True), SavedQuery.description.icontains(q, autoescape=True),
                             SavedQuery.sql_text.icontains(q, autoescape=True)))
        if folder_id:
            conds.append(SavedQuery.folder_id == folder_id)
        if root_only:
            conds.append(SavedQuery.folder_id.is_(None))
        if tag:
            conds.append(SavedQuery.tags.any(tag))
        if connection_id:
            conds.append(SavedQuery.connection_id == connection_id)
        stmt = (select(SavedQuery, User.full_name).join(User, User.id == SavedQuery.author_id).where(*conds)
                .order_by(SavedQuery.updated_at.desc(), SavedQuery.id).limit(500))
        return (await self.s.execute(stmt)).all()

    async def get_visible(self, org_id, user_id, qid):
        stmt = (select(SavedQuery, User.full_name).join(User, User.id == SavedQuery.author_id)
                .where(SavedQuery.organization_id == org_id, SavedQuery.id == qid, visible_to(user_id)))
        return (await self.s.execute(stmt)).first()

    async def share_for(self, qid, user_id) -> SavedQueryShare | None:
        return (await self.s.execute(select(SavedQueryShare).where(SavedQueryShare.saved_query_id == qid,
                                                                    SavedQueryShare.user_id == user_id))).scalar_one_or_none()

    async def shares_for_user(self, user_id, qids) -> dict[uuid.UUID, bool]:
        if not qids:
            return {}
        rows = (await self.s.execute(select(SavedQueryShare.saved_query_id, SavedQueryShare.can_edit)
                                     .where(SavedQueryShare.user_id == user_id, SavedQueryShare.saved_query_id.in_(qids)))).all()
        return {a: b for a, b in rows}

    async def list_shares(self, qid) -> list[tuple[SavedQueryShare, User]]:
        stmt = select(SavedQueryShare, User).join(User, User.id == SavedQueryShare.user_id).where(SavedQueryShare.saved_query_id == qid).order_by(User.full_name)
        return [(a, b) for a, b in (await self.s.execute(stmt)).all()]

    async def replace_shares(self, qid, shares: dict[uuid.UUID, bool]) -> None:
        await self.s.execute(delete(SavedQueryShare).where(SavedQueryShare.saved_query_id == qid))
        for uid, can_edit in shares.items():
            self.s.add(SavedQueryShare(saved_query_id=qid, user_id=uid, can_edit=can_edit))
        await self.s.flush()

    def add(self, **kw) -> SavedQuery:
        sq = SavedQuery(**kw)
        self.s.add(sq)
        return sq

    async def delete(self, sq: SavedQuery) -> None:
        await self.s.delete(sq)

    # folders
    async def folders(self, org_id) -> list[SavedQueryFolder]:
        return list((await self.s.execute(select(SavedQueryFolder).where(SavedQueryFolder.organization_id == org_id)
                                          .order_by(SavedQueryFolder.name))).scalars())

    async def folder(self, org_id, fid) -> SavedQueryFolder | None:
        return (await self.s.execute(select(SavedQueryFolder).where(SavedQueryFolder.organization_id == org_id,
                                                                    SavedQueryFolder.id == fid))).scalar_one_or_none()

    def add_folder(self, **kw) -> SavedQueryFolder:
        f = SavedQueryFolder(**kw)
        self.s.add(f)
        return f

    async def child_count(self, org_id, fid) -> int:
        return (await self.s.execute(select(func.count()).select_from(SavedQueryFolder).where(
            SavedQueryFolder.organization_id == org_id, SavedQueryFolder.parent_id == fid))).scalar_one()

    async def move_queries_to_root(self, org_id, fid) -> None:
        await self.s.execute(update(SavedQuery).where(SavedQuery.organization_id == org_id, SavedQuery.folder_id == fid).values(folder_id=None))

    async def delete_folder(self, f: SavedQueryFolder) -> None:
        await self.s.delete(f)


class DashboardRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def list(self, org_id):
        n = select(func.count(DashboardWidget.id)).where(DashboardWidget.dashboard_id == Dashboard.id).scalar_subquery()
        stmt = (select(Dashboard, User.full_name, n).join(User, User.id == Dashboard.owner_id)
                .where(Dashboard.organization_id == org_id).order_by(Dashboard.name))
        return (await self.s.execute(stmt)).all()

    async def get(self, org_id, did) -> Dashboard | None:
        return (await self.s.execute(select(Dashboard).where(Dashboard.organization_id == org_id, Dashboard.id == did))).scalar_one_or_none()

    async def owner_name(self, uid) -> str:
        return (await self.s.execute(select(User.full_name).where(User.id == uid))).scalar_one_or_none() or ""

    def add(self, **kw) -> Dashboard:
        d = Dashboard(**kw)
        self.s.add(d)
        return d

    async def delete(self, d: Dashboard) -> None:
        await self.s.delete(d)

    async def widgets(self, org_id, did) -> list[tuple[DashboardWidget, SavedQuery | None]]:
        stmt = (select(DashboardWidget, SavedQuery)
                .join(SavedQuery, and_(SavedQuery.organization_id == DashboardWidget.organization_id, SavedQuery.id == DashboardWidget.saved_query_id))
                .where(DashboardWidget.organization_id == org_id, DashboardWidget.dashboard_id == did)
                .order_by(DashboardWidget.position, DashboardWidget.created_at))
        return [(w, q) for w, q in (await self.s.execute(stmt)).all()]

    async def widget(self, org_id, did, wid) -> DashboardWidget | None:
        return (await self.s.execute(select(DashboardWidget).where(DashboardWidget.organization_id == org_id,
                                                                   DashboardWidget.dashboard_id == did, DashboardWidget.id == wid))).scalar_one_or_none()

    async def widget_count(self, org_id, did) -> int:
        return (await self.s.execute(select(func.count()).select_from(DashboardWidget).where(
            DashboardWidget.organization_id == org_id, DashboardWidget.dashboard_id == did))).scalar_one()

    def add_widget(self, **kw) -> DashboardWidget:
        w = DashboardWidget(**kw)
        self.s.add(w)
        return w

    async def delete_widget(self, w: DashboardWidget) -> None:
        await self.s.delete(w)


class AIChatRepository:
    """The AI assistant conversation of one user on one connection. Every query is scoped by organization AND user."""
    MAX_MESSAGES = 200

    def __init__(self, s: AsyncSession):
        self.s = s

    def add(self, **kw) -> AIChatMessage:
        row = AIChatMessage(**kw)
        self.s.add(row)
        return row

    async def list(self, org_id, user_id, connection_id) -> list[AIChatMessage]:
        q = (select(AIChatMessage).where(AIChatMessage.organization_id == org_id, AIChatMessage.user_id == user_id,
                                         AIChatMessage.connection_id == connection_id)
             .order_by(AIChatMessage.created_at.desc()).limit(self.MAX_MESSAGES))
        return list(reversed((await self.s.execute(q)).scalars().all()))

    async def clear(self, org_id, user_id, connection_id) -> None:
        await self.s.execute(delete(AIChatMessage).where(AIChatMessage.organization_id == org_id, AIChatMessage.user_id == user_id,
                                                         AIChatMessage.connection_id == connection_id))
