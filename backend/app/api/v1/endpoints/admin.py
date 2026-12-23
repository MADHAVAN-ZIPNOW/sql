import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AuthContext, get_audit_view_service, get_platform_service, require_permission
from app.schemas.admin import (AuditPage, PlatformOrgPage, PlatformSummary, PlatformUserPage, SecurityPage, UserActiveIn)
from app.services.admin import AuditViewService, PlatformService

router = APIRouter(prefix="/admin", tags=["admin"])


# ---- per organization (permission audit:read) ----
@router.get("/audit-logs", response_model=AuditPage)
async def audit_logs(action: str | None = Query(default=None, max_length=80), actor_id: uuid.UUID | None = None,
                     resource_type: str | None = Query(default=None, max_length=60), since: datetime | None = None, until: datetime | None = None,
                     cursor: str | None = Query(default=None, max_length=200), limit: int = Query(default=50, ge=1, le=100),
                     ctx: AuthContext = Depends(require_permission("audit:read")), svc: AuditViewService = Depends(get_audit_view_service)):
    assert ctx.org_id is not None
    return await svc.audit(ctx.org_id, action=action, actor_id=actor_id, resource_type=resource_type, since=since, until=until, cursor=cursor, limit=limit)


@router.get("/audit-logs/actions", response_model=list[str])
async def audit_actions(ctx: AuthContext = Depends(require_permission("audit:read")), svc: AuditViewService = Depends(get_audit_view_service)):
    assert ctx.org_id is not None
    return await svc.actions(ctx.org_id)


@router.get("/security-events", response_model=SecurityPage)
async def security_events(type: str | None = Query(default=None, max_length=60), severity: Literal["info", "warning", "critical"] | None = None,
                          since: datetime | None = None, until: datetime | None = None, cursor: str | None = Query(default=None, max_length=200),
                          limit: int = Query(default=50, ge=1, le=100), ctx: AuthContext = Depends(require_permission("audit:read")),
                          svc: AuditViewService = Depends(get_audit_view_service)):
    assert ctx.org_id is not None
    return await svc.security(ctx.org_id, type_=type, severity=severity, since=since, until=until, cursor=cursor, limit=limit)


@router.get("/security-events/types", response_model=list[str])
async def security_types(ctx: AuthContext = Depends(require_permission("audit:read")), svc: AuditViewService = Depends(get_audit_view_service)):
    assert ctx.org_id is not None
    return await svc.event_types(ctx.org_id)


# ---- platform (super admins only; metadata, never customer SQL or data) ----
@router.get("/platform/summary", response_model=PlatformSummary)
async def platform_summary(_: AuthContext = Depends(require_permission("admin:platform")), svc: PlatformService = Depends(get_platform_service)):
    return await svc.summary()


@router.get("/platform/organizations", response_model=PlatformOrgPage)
async def platform_orgs(q: str | None = Query(default=None, max_length=100), limit: int = Query(default=25, ge=1, le=100),
                        offset: int = Query(default=0, ge=0, le=100_000), _: AuthContext = Depends(require_permission("admin:platform")),
                        svc: PlatformService = Depends(get_platform_service)):
    return await svc.orgs(q, limit, offset)


@router.get("/platform/users", response_model=PlatformUserPage)
async def platform_users(q: str | None = Query(default=None, max_length=100), limit: int = Query(default=25, ge=1, le=100),
                         offset: int = Query(default=0, ge=0, le=100_000), _: AuthContext = Depends(require_permission("admin:platform")),
                         svc: PlatformService = Depends(get_platform_service)):
    return await svc.users(q, limit, offset)


@router.patch("/platform/users/{uid}", status_code=status.HTTP_204_NO_CONTENT)
async def set_user_active(uid: uuid.UUID, body: UserActiveIn, ctx: AuthContext = Depends(require_permission("admin:platform")),
                          svc: PlatformService = Depends(get_platform_service)):
    await svc.set_active(ctx.user, uid, body.is_active)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
