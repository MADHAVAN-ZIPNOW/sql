"""Saved queries, folders and sharing. Visibility: author, organization-wide, or explicitly shared (404 otherwise)."""
from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PermissionDenied, AppError
from app.models.content import SavedQuery, SavedQueryFolder
from app.models.identity import User
from app.repositories.content import SavedQueryRepository
from app.repositories.tenancy import ConnectionRepository, MemberRepository
from app.schemas.content import (FolderIn, FolderUpdate, SavedQueryCreate, SavedQueryOut, SavedQueryUpdate, ShareOut, SharesIn)
from app.services.audit import AuditService
from app.services.query import QueryRejected
from app.services.sql_validator import validate


class InvalidInput(AppError):
    status_code, code = 422, "INVALID_INPUT"


def _out(sq: SavedQuery, author_name: str, uid: uuid.UUID, share_can_edit: bool | None) -> SavedQueryOut:
    owner = sq.author_id == uid
    can_edit = owner or (sq.visibility == "shared" and bool(share_can_edit))
    return SavedQueryOut(id=sq.id, title=sq.title, description=sq.description, sql=sq.sql_text, connection_id=sq.connection_id,
                         folder_id=sq.folder_id, tags=list(sq.tags or []), visibility=sq.visibility, author_id=sq.author_id,
                         author_name=author_name, is_owner=owner, can_edit=can_edit, created_at=sq.created_at, updated_at=sq.updated_at)


class SavedQueryService:
    def __init__(self, db: AsyncSession, audit: AuditService):
        self.db, self.audit = db, audit
        self.repo, self.conns, self.members = SavedQueryRepository(db), ConnectionRepository(db), MemberRepository(db)

    # ---------- helpers ----------
    async def _connection(self, org_id, conn_id):
        c = await self.conns.get(org_id, conn_id)
        if c is None:
            raise NotFound("Connection not found")
        return c

    @staticmethod
    def _check_sql(sql: str, engine: str) -> None:
        v = validate(sql, engine, advise=False)  # only read-only SQL may be saved (dashboards run it without query:execute)
        if not v.ok:
            raise QueryRejected("The query was rejected by validation.", {"issues": [{"code": e.code, "message": e.message} for e in v.errors]})

    async def _folder(self, org_id, folder_id) -> SavedQueryFolder:
        f = await self.repo.folder(org_id, folder_id)
        if f is None:
            raise NotFound("Folder not found")
        return f

    async def _visible(self, org_id, uid, qid) -> tuple[SavedQuery, str, bool | None]:
        row = await self.repo.get_visible(org_id, uid, qid)
        if row is None:
            raise NotFound("Saved query not found")
        sq, author = row
        share = await self.repo.share_for(sq.id, uid) if sq.author_id != uid else None
        return sq, author, (share.can_edit if share else None)

    # ---------- queries ----------
    async def list(self, org_id, uid, *, mine: bool, **filters) -> list[SavedQueryOut]:
        rows = await self.repo.list(org_id, uid, mine=mine, **filters)
        shares = await self.repo.shares_for_user(uid, [r[0].id for r in rows])
        return [_out(sq, a, uid, shares.get(sq.id)) for sq, a in rows]

    async def get(self, org_id, uid, qid) -> SavedQueryOut:
        sq, author, ce = await self._visible(org_id, uid, qid)
        return _out(sq, author, uid, ce)

    async def create(self, org_id, actor: User, body: SavedQueryCreate) -> SavedQueryOut:
        c = await self._connection(org_id, body.connection_id)
        self._check_sql(body.sql, c.engine)
        if body.folder_id:
            await self._folder(org_id, body.folder_id)
        sq = self.repo.add(organization_id=org_id, author_id=actor.id, connection_id=c.id, folder_id=body.folder_id, title=body.title,
                           description=body.description, sql_text=body.sql.strip(), tags=body.tags, visibility=body.visibility)
        await self.db.flush()
        await self.db.refresh(sq)
        await self.audit.log("saved_query.create", actor_id=actor.id, org_id=org_id, resource_type="saved_query", resource_id=sq.id)
        return _out(sq, actor.full_name, actor.id, None)

    async def update(self, org_id, actor: User, qid, body: SavedQueryUpdate) -> SavedQueryOut:
        sq, author, ce = await self._visible(org_id, actor.id, qid)
        owner = sq.author_id == actor.id
        if not (owner or (sq.visibility == "shared" and ce)):
            raise PermissionDenied("You can view this query but not edit it")
        if not owner and (body.visibility is not None or body.folder_id is not None or body.move_to_root or body.connection_id is not None):
            raise PermissionDenied("Only the author can change visibility, folder or connection")
        conn_id = body.connection_id or sq.connection_id
        c = await self._connection(org_id, conn_id)
        if body.sql is not None or body.connection_id is not None:
            self._check_sql(body.sql if body.sql is not None else sq.sql_text, c.engine)
        if body.title is not None:
            sq.title = body.title.strip() or sq.title
        if body.description is not None:
            sq.description = body.description
        if body.sql is not None:
            sq.sql_text = body.sql.strip()
        if body.tags is not None:
            sq.tags = body.tags
        if body.connection_id is not None:
            sq.connection_id = c.id
        if body.visibility is not None:
            sq.visibility = body.visibility
        if body.move_to_root:
            sq.folder_id = None
        elif body.folder_id is not None:
            await self._folder(org_id, body.folder_id)
            sq.folder_id = body.folder_id
        await self.db.flush()
        await self.db.refresh(sq)
        await self.audit.log("saved_query.update", actor_id=actor.id, org_id=org_id, resource_type="saved_query", resource_id=sq.id)
        return _out(sq, author, actor.id, ce)

    async def delete(self, org_id, actor: User, qid) -> None:
        sq, _, _ = await self._visible(org_id, actor.id, qid)
        if sq.author_id != actor.id:
            raise PermissionDenied("Only the author can delete a saved query")
        await self.repo.delete(sq)
        await self.audit.log("saved_query.delete", actor_id=actor.id, org_id=org_id, resource_type="saved_query", resource_id=qid)

    # ---------- sharing ----------
    async def _owned(self, org_id, actor: User, qid) -> SavedQuery:
        sq, _, _ = await self._visible(org_id, actor.id, qid)
        if sq.author_id != actor.id:
            raise PermissionDenied("Only the author can manage sharing")
        return sq

    async def list_shares(self, org_id, actor: User, qid) -> list[ShareOut]:
        sq = await self._owned(org_id, actor, qid)
        return [ShareOut(user_id=u.id, user_name=u.full_name, user_email=u.email, can_edit=s.can_edit) for s, u in await self.repo.list_shares(sq.id)]

    async def set_shares(self, org_id, actor: User, qid, body: SharesIn) -> list[ShareOut]:
        sq = await self._owned(org_id, actor, qid)
        wanted: dict[uuid.UUID, bool] = {}
        for s in body.shares:
            if s.user_id == actor.id:
                continue
            if await self.members.get(org_id, s.user_id) is None:  # only people in this organization
                raise InvalidInput("You can only share with members of your organization", {"user_id": str(s.user_id)})
            wanted[s.user_id] = s.can_edit
        await self.repo.replace_shares(sq.id, wanted)
        if wanted and sq.visibility == "private":
            sq.visibility = "shared"
        await self.audit.log("saved_query.share", actor_id=actor.id, org_id=org_id, resource_type="saved_query", resource_id=sq.id,
                             meta={"shared_with": len(wanted)})
        return await self.list_shares(org_id, actor, qid)

    # ---------- folders ----------
    async def folders(self, org_id):
        return await self.repo.folders(org_id)

    async def create_folder(self, org_id, actor: User, body: FolderIn) -> SavedQueryFolder:
        if body.parent_id:
            await self._folder(org_id, body.parent_id)
        f = self.repo.add_folder(organization_id=org_id, parent_id=body.parent_id, name=body.name.strip(), owner_id=actor.id)
        await self.db.flush()
        await self.db.refresh(f)
        await self.audit.log("saved_query_folder.create", actor_id=actor.id, org_id=org_id, resource_type="saved_query_folder", resource_id=f.id)
        return f

    async def update_folder(self, org_id, actor: User, fid, body: FolderUpdate) -> SavedQueryFolder:
        f = await self._folder(org_id, fid)
        if f.owner_id != actor.id:
            raise PermissionDenied("Only the folder's creator can change it")
        if body.name is not None:
            f.name = body.name.strip() or f.name
        if body.move_to_root:
            f.parent_id = None
        elif body.parent_id is not None:
            cur = await self._folder(org_id, body.parent_id)
            while cur is not None:  # refuse cycles: the new parent must not be this folder or one of its descendants
                if cur.id == f.id:
                    raise InvalidInput("A folder cannot be moved into itself")
                cur = await self.repo.folder(org_id, cur.parent_id) if cur.parent_id else None
            f.parent_id = body.parent_id
        await self.db.flush()
        await self.db.refresh(f)
        return f

    async def delete_folder(self, org_id, actor: User, fid) -> None:
        f = await self._folder(org_id, fid)
        if f.owner_id != actor.id:
            raise PermissionDenied("Only the folder's creator can delete it")
        if await self.repo.child_count(org_id, fid):
            raise Conflict("Move or delete the subfolders first")
        await self.repo.move_queries_to_root(org_id, fid)  # queries are kept, they just leave the folder
        await self.repo.delete_folder(f)
        await self.audit.log("saved_query_folder.delete", actor_id=actor.id, org_id=org_id, resource_type="saved_query_folder", resource_id=fid)
