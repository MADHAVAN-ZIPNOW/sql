import uuid

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import AuthContext, get_connection_service, get_schema_service, require_permission
from app.core.rate_limit import limit
from app.schemas.tenancy import (ConnectionCreate, ConnectionOut, ConnectionTestIn, ConnectionTestOut, ConnectionUpdate,
                                 HealthOut, SchemaOut)
from app.services.connection import ConnectionService
from app.services.schema import SchemaService

router = APIRouter(prefix="/connections", tags=["connections"])


def _org(ctx: AuthContext):
    # permissions imply an active org (they come from that org's membership)
    assert ctx.org_id is not None
    return ctx.org_id


@router.get("", response_model=list[ConnectionOut])
async def list_connections(ctx: AuthContext = Depends(require_permission("connection:read")),
                           svc: ConnectionService = Depends(get_connection_service)):
    return await svc.list(_org(ctx))


@router.post("", response_model=ConnectionOut, status_code=status.HTTP_201_CREATED)
async def create_connection(body: ConnectionCreate, ctx: AuthContext = Depends(require_permission("connection:create")),
                            svc: ConnectionService = Depends(get_connection_service)):
    return await svc.create(_org(ctx), ctx.user, body)


@router.post("/test", response_model=ConnectionTestOut, dependencies=[Depends(limit("conn_test", 20, 60))])
async def test_unsaved(body: ConnectionTestIn, ctx: AuthContext = Depends(require_permission("connection:create")),
                       svc: ConnectionService = Depends(get_connection_service)):
    return await svc.test_unsaved(_org(ctx), ctx.user, body)


@router.get("/{conn_id}", response_model=ConnectionOut)
async def get_connection(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("connection:read")),
                         svc: ConnectionService = Depends(get_connection_service)):
    return await svc.get(_org(ctx), conn_id)


@router.patch("/{conn_id}", response_model=ConnectionOut)
async def update_connection(conn_id: uuid.UUID, body: ConnectionUpdate,
                            ctx: AuthContext = Depends(require_permission("connection:update")),
                            svc: ConnectionService = Depends(get_connection_service)):
    return await svc.update(_org(ctx), ctx.user, conn_id, body)


@router.delete("/{conn_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("connection:delete")),
                            svc: ConnectionService = Depends(get_connection_service)):
    await svc.delete(_org(ctx), ctx.user, conn_id)
    return Response(status_code=204)


@router.post("/{conn_id}/test", response_model=ConnectionTestOut, dependencies=[Depends(limit("conn_test", 20, 60))])
async def test_saved(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("connection:read")),
                     svc: ConnectionService = Depends(get_connection_service)):
    return await svc.test_saved(_org(ctx), ctx.user, conn_id)


@router.get("/{conn_id}/health", response_model=list[HealthOut])
async def health(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("connection:read")),
                 svc: ConnectionService = Depends(get_connection_service)):
    _, checks = await svc.health(_org(ctx), conn_id)
    return checks


def _schema_out(snap) -> SchemaOut:
    return SchemaOut(connection_id=snap.connection_id, captured_at=snap.captured_at, content_hash=snap.content_hash,
                     schema=snap.schema_json)


@router.get("/{conn_id}/schema", response_model=SchemaOut, response_model_by_alias=True)
async def get_schema(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("schema:read")),
                     svc: SchemaService = Depends(get_schema_service)):
    return _schema_out(await svc.get(_org(ctx), conn_id))


@router.post("/{conn_id}/schema/refresh", response_model=SchemaOut, response_model_by_alias=True,
             dependencies=[Depends(limit("schema_refresh", 10, 60))])
async def refresh_schema(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("schema:read")),
                         svc: SchemaService = Depends(get_schema_service)):
    return _schema_out(await svc.refresh(_org(ctx), ctx.user, conn_id))
