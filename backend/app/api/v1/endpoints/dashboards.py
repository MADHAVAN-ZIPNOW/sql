import uuid

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import AuthContext, get_dashboard_service, require_permission
from app.core.rate_limit import limit
from app.schemas.content import (DashboardIn, DashboardOut, DashboardSummary, DashboardUpdate, WidgetData, WidgetIn, WidgetOut, WidgetUpdate)
from app.services.dashboard import DashboardService

router = APIRouter(prefix="/dashboards", tags=["dashboards"])
READ, WRITE = require_permission("dashboard:read"), require_permission("dashboard:write")


def _org(ctx: AuthContext):
    assert ctx.org_id is not None
    return ctx.org_id


@router.get("", response_model=list[DashboardSummary])
async def list_dashboards(ctx: AuthContext = Depends(READ), svc: DashboardService = Depends(get_dashboard_service)):
    return await svc.list(_org(ctx), ctx.user.id)


@router.post("", response_model=DashboardOut, status_code=status.HTTP_201_CREATED)
async def create_dashboard(body: DashboardIn, ctx: AuthContext = Depends(WRITE), svc: DashboardService = Depends(get_dashboard_service)):
    return await svc.create(_org(ctx), ctx.user, body)


@router.get("/{did}", response_model=DashboardOut)
async def get_dashboard(did: uuid.UUID, ctx: AuthContext = Depends(READ), svc: DashboardService = Depends(get_dashboard_service)):
    return await svc.get(_org(ctx), ctx.user.id, did)


@router.patch("/{did}", response_model=DashboardOut)
async def update_dashboard(did: uuid.UUID, body: DashboardUpdate, ctx: AuthContext = Depends(WRITE),
                           svc: DashboardService = Depends(get_dashboard_service)):
    return await svc.update(_org(ctx), ctx.user, did, body)


@router.delete("/{did}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard(did: uuid.UUID, ctx: AuthContext = Depends(WRITE), svc: DashboardService = Depends(get_dashboard_service)):
    await svc.delete(_org(ctx), ctx.user, did)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{did}/widgets", response_model=WidgetOut, status_code=status.HTTP_201_CREATED)
async def add_widget(did: uuid.UUID, body: WidgetIn, ctx: AuthContext = Depends(WRITE), svc: DashboardService = Depends(get_dashboard_service)):
    return await svc.add_widget(_org(ctx), ctx.user, did, body)


@router.patch("/{did}/widgets/{wid}", response_model=WidgetOut)
async def update_widget(did: uuid.UUID, wid: uuid.UUID, body: WidgetUpdate, ctx: AuthContext = Depends(WRITE),
                        svc: DashboardService = Depends(get_dashboard_service)):
    return await svc.update_widget(_org(ctx), ctx.user, did, wid, body)


@router.delete("/{did}/widgets/{wid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_widget(did: uuid.UUID, wid: uuid.UUID, ctx: AuthContext = Depends(WRITE), svc: DashboardService = Depends(get_dashboard_service)):
    await svc.delete_widget(_org(ctx), ctx.user, did, wid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{did}/data", response_model=list[WidgetData], dependencies=[Depends(limit("dashboard_data", 30, 60))])
async def dashboard_data(did: uuid.UUID, ctx: AuthContext = Depends(READ), svc: DashboardService = Depends(get_dashboard_service)):
    return await svc.data(_org(ctx), ctx.user, did)
