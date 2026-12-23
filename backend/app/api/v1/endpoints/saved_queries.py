import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AuthContext, get_saved_query_service, require_permission
from app.schemas.content import (FolderIn, FolderOut, FolderUpdate, SavedQueryCreate, SavedQueryOut, SavedQueryUpdate, ShareOut, SharesIn)
from app.services.saved_query import SavedQueryService

router = APIRouter(prefix="/saved-queries", tags=["saved-queries"])
READ, WRITE = require_permission("saved_query:read"), require_permission("saved_query:write")


def _org(ctx: AuthContext):
    assert ctx.org_id is not None
    return ctx.org_id


# folders are declared before /{qid} so "folders" is never parsed as an id
@router.get("/folders", response_model=list[FolderOut])
async def list_folders(ctx: AuthContext = Depends(READ), svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.folders(_org(ctx))


@router.post("/folders", response_model=FolderOut, status_code=status.HTTP_201_CREATED)
async def create_folder(body: FolderIn, ctx: AuthContext = Depends(WRITE), svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.create_folder(_org(ctx), ctx.user, body)


@router.patch("/folders/{fid}", response_model=FolderOut)
async def update_folder(fid: uuid.UUID, body: FolderUpdate, ctx: AuthContext = Depends(WRITE),
                        svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.update_folder(_org(ctx), ctx.user, fid, body)


@router.delete("/folders/{fid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_folder(fid: uuid.UUID, ctx: AuthContext = Depends(WRITE), svc: SavedQueryService = Depends(get_saved_query_service)):
    await svc.delete_folder(_org(ctx), ctx.user, fid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("", response_model=list[SavedQueryOut])
async def list_saved(scope: Literal["all", "mine"] = "all", q: str | None = Query(default=None, max_length=200),
                     folder_id: uuid.UUID | None = None, root_only: bool = False, tag: str | None = Query(default=None, max_length=40),
                     connection_id: uuid.UUID | None = None, ctx: AuthContext = Depends(READ),
                     svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.list(_org(ctx), ctx.user.id, mine=scope == "mine", q=q, folder_id=folder_id, root_only=root_only,
                          tag=tag.lower() if tag else None, connection_id=connection_id)


@router.post("", response_model=SavedQueryOut, status_code=status.HTTP_201_CREATED)
async def create_saved(body: SavedQueryCreate, ctx: AuthContext = Depends(WRITE), svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.create(_org(ctx), ctx.user, body)


@router.get("/{qid}", response_model=SavedQueryOut)
async def get_saved(qid: uuid.UUID, ctx: AuthContext = Depends(READ), svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.get(_org(ctx), ctx.user.id, qid)


@router.patch("/{qid}", response_model=SavedQueryOut)
async def update_saved(qid: uuid.UUID, body: SavedQueryUpdate, ctx: AuthContext = Depends(WRITE),
                       svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.update(_org(ctx), ctx.user, qid, body)


@router.delete("/{qid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved(qid: uuid.UUID, ctx: AuthContext = Depends(WRITE), svc: SavedQueryService = Depends(get_saved_query_service)):
    await svc.delete(_org(ctx), ctx.user, qid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{qid}/shares", response_model=list[ShareOut])
async def get_shares(qid: uuid.UUID, ctx: AuthContext = Depends(WRITE), svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.list_shares(_org(ctx), ctx.user, qid)


@router.put("/{qid}/shares", response_model=list[ShareOut])
async def put_shares(qid: uuid.UUID, body: SharesIn, ctx: AuthContext = Depends(WRITE), svc: SavedQueryService = Depends(get_saved_query_service)):
    return await svc.set_shares(_org(ctx), ctx.user, qid, body)
