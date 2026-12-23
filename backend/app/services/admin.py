"""Audit/security viewers (per organization) and platform administration (super admins)."""
from __future__ import annotations

import base64
import binascii
import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict, NotFound, PermissionDenied
from app.repositories.admin import AuditViewRepository, PlatformRepository
from app.schemas.admin import (AuditItem, AuditPage, NamedCount, PlatformOrg, PlatformOrgPage, PlatformSummary, PlatformUser,
                               PlatformUserPage, SecurityItem, SecurityPage)
from app.services.audit import AuditService


def encode_cursor(ts: datetime, id_: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(f"{ts.isoformat()}|{id_}".encode()).decode()


def decode_cursor(c: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not c:
        return None
    try:
        ts, id_ = base64.urlsafe_b64decode(c.encode()).decode().split("|")
        return datetime.fromisoformat(ts), uuid.UUID(id_)
    except (ValueError, binascii.Error, UnicodeDecodeError) as e:
        raise AppError("Invalid cursor") from e


class AuditViewService:
    def __init__(self, db: AsyncSession):
        self.repo = AuditViewRepository(db)

    async def audit(self, org_id: uuid.UUID, *, cursor: str | None, limit: int, **f) -> AuditPage:
        rows = await self.repo.audit(org_id, cursor=decode_cursor(cursor), limit=limit, **f)
        page = rows[:limit]
        items = [AuditItem(id=a.id, created_at=a.created_at, action=a.action, actor_id=a.actor_id, actor_name=name, resource_type=a.resource_type,
                           resource_id=a.resource_id, ip=a.ip, user_agent=a.user_agent, request_id=a.request_id, metadata=a.meta or {})
                 for a, name in page]
        return AuditPage(items=items, next_cursor=encode_cursor(page[-1][0].created_at, page[-1][0].id) if len(rows) > limit else None)

    async def security(self, org_id: uuid.UUID, *, cursor: str | None, limit: int, **f) -> SecurityPage:
        rows = await self.repo.security(org_id, cursor=decode_cursor(cursor), limit=limit, **f)
        page = rows[:limit]
        items = [SecurityItem(id=e.id, created_at=e.created_at, type=e.type, severity=e.severity, user_id=e.user_id, user_name=name, details=e.details or {})
                 for e, name in page]
        return SecurityPage(items=items, next_cursor=encode_cursor(page[-1][0].created_at, page[-1][0].id) if len(rows) > limit else None)

    async def actions(self, org_id: uuid.UUID) -> list[str]:
        return await self.repo.actions(org_id)

    async def event_types(self, org_id: uuid.UUID) -> list[str]:
        return await self.repo.event_types(org_id)


class PlatformService:
    def __init__(self, db: AsyncSession, audit: AuditService):
        self.db, self.audit, self.repo = db, audit, PlatformRepository(db)

    async def orgs(self, q: str | None, limit: int, offset: int) -> PlatformOrgPage:
        rows, total = await self.repo.orgs(q, limit, offset)
        return PlatformOrgPage(total=total, items=[
            PlatformOrg(id=o.id, name=o.name, slug=o.slug, owner_email=email, created_at=o.created_at, plan=plan, members=int(m),
                        connections=int(c), queries_this_month=int(qn), ai_this_month=int(ai)) for o, email, plan, m, c, qn, ai in rows])

    async def users(self, q: str | None, limit: int, offset: int) -> PlatformUserPage:
        rows, total = await self.repo.users(q, limit, offset)
        return PlatformUserPage(total=total, items=[
            PlatformUser(id=u.id, email=u.email, full_name=u.full_name, is_active=u.is_active, email_verified=u.email_verified_at is not None,
                         is_super_admin=bool(sa), organizations=int(n), last_login_at=u.last_login_at, created_at=u.created_at) for u, n, sa in rows])

    async def set_active(self, actor, uid: uuid.UUID, active: bool) -> None:
        if uid == actor.id:
            raise Conflict("You cannot change your own account status")
        target = await self.repo.user(uid)
        if target is None:
            raise NotFound("User not found")
        from app.repositories.identity import UserRepository
        if await UserRepository(self.db).is_super_admin(uid):
            raise PermissionDenied("Platform administrators cannot be suspended here")
        if target.is_active == active:
            return
        target.is_active = active
        if not active:
            await self.repo.revoke_sessions(uid)  # suspension must end existing sessions, not just block new logins
        await self.audit.log("admin.user_reactivate" if active else "admin.user_suspend", actor_id=actor.id, resource_type="user",
                             resource_id=uid)

    async def summary(self) -> PlatformSummary:
        orgs, users, active, usage, plans = await self.repo.summary()
        return PlatformSummary(organizations=int(orgs), users=int(users), active_users_30d=int(active),
                               queries_this_month=usage.get("query_executed", 0), ai_requests_this_month=usage.get("ai_request", 0),
                               ai_tokens_this_month=usage.get("ai_tokens", 0), plans=[NamedCount(name=n, count=c) for n, c in plans])
