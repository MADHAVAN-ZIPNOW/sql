import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AuthContext, get_history_service, require_permission
from app.schemas.content import HistoryOut, HistoryPage
from app.services.history import HistoryService

router = APIRouter(prefix="/query-history", tags=["history"])


def _org(ctx: AuthContext):
    assert ctx.org_id is not None
    return ctx.org_id


@router.get("", response_model=HistoryPage)
async def list_history(scope: Literal["mine", "all"] = "mine", connection_id: uuid.UUID | None = None,
                       status_: Literal["success", "error", "blocked", "timeout"] | None = Query(default=None, alias="status"),
                       source: Literal["ai", "manual"] | None = None, q: str | None = Query(default=None, max_length=200),
                       limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0, le=100_000),
                       ctx: AuthContext = Depends(require_permission("history:read")), svc: HistoryService = Depends(get_history_service)):
    return await svc.list(_org(ctx), ctx.user.id, "history:read_all" in ctx.permissions, scope=scope, connection_id=connection_id,
                          status=status_, source=source, q=q, limit=limit, offset=offset)


@router.get("/{hid}", response_model=HistoryOut)
async def get_history(hid: uuid.UUID, ctx: AuthContext = Depends(require_permission("history:read")),
                      svc: HistoryService = Depends(get_history_service)):
    return await svc.get(_org(ctx), ctx.user.id, "history:read_all" in ctx.permissions, hid)


@router.delete("/{hid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_history(hid: uuid.UUID, ctx: AuthContext = Depends(require_permission("history:read")),
                         svc: HistoryService = Depends(get_history_service)):
    await svc.delete(_org(ctx), ctx.user.id, hid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
