from fastapi import APIRouter, Depends, Query

from app.api.deps import AuthContext, get_analytics_service, require_permission
from app.core.errors import PermissionDenied
from app.schemas.admin import AnalyticsOut, MonitorOut, UsageOut
from app.services.analytics import AnalyticsService

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/dashboard", response_model=AnalyticsOut)
async def dashboard(days: int = Query(default=30, ge=7, le=90), ctx: AuthContext = Depends(require_permission("analytics:read")),
                    svc: AnalyticsService = Depends(get_analytics_service)):
    assert ctx.org_id is not None
    return await svc.dashboard(ctx.org_id, days, include_users="history:read_all" in ctx.permissions)


@router.get("/usage", response_model=UsageOut)
async def usage(ctx: AuthContext = Depends(require_permission("analytics:read")), svc: AnalyticsService = Depends(get_analytics_service)):
    assert ctx.org_id is not None
    return await svc.usage(ctx.org_id)


@router.get("/query-monitor", response_model=MonitorOut)
async def query_monitor(days: int = Query(default=7, ge=1, le=90), ctx: AuthContext = Depends(require_permission("analytics:read")),
                        svc: AnalyticsService = Depends(get_analytics_service)):
    if "history:read_all" not in ctx.permissions:  # it shows other people's SQL text, same bar as the organization history
        raise PermissionDenied("Insufficient permissions")
    assert ctx.org_id is not None
    return await svc.monitor(ctx.org_id, days)
