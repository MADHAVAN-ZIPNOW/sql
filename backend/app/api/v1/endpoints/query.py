import uuid

from fastapi import APIRouter, Depends, Response

from app.api.deps import AuthContext, get_query_service, require_permission
from app.core.rate_limit import limit
from app.schemas.query import QueryIn, QueryResultOut, ValidateOut
from app.services.export import to_csv
from app.services.query import QueryService

router = APIRouter(prefix="/connections/{conn_id}/query", tags=["query"])


def _org(ctx: AuthContext):
    assert ctx.org_id is not None
    return ctx.org_id


@router.post("/validate", response_model=ValidateOut, dependencies=[Depends(limit("query_validate", 120, 60))])
async def validate_query(conn_id: uuid.UUID, body: QueryIn, ctx: AuthContext = Depends(require_permission("query:execute")),
                         svc: QueryService = Depends(get_query_service)):
    return await svc.validate(_org(ctx), conn_id, body.sql)


@router.post("/execute", response_model=QueryResultOut, dependencies=[Depends(limit("query_execute", 30, 60))])
async def execute_query(conn_id: uuid.UUID, body: QueryIn, ctx: AuthContext = Depends(require_permission("query:execute")),
                        svc: QueryService = Depends(get_query_service)):
    return await svc.execute(_org(ctx), ctx.user, conn_id, body.sql, source=body.source, question=body.question)


@router.post("/export", dependencies=[Depends(limit("query_export", 10, 60))])
async def export_query(conn_id: uuid.UUID, body: QueryIn, ctx: AuthContext = Depends(require_permission("query:execute")),
                       svc: QueryService = Depends(get_query_service)):
    """Re-validates and re-executes the SQL server-side (never exports client-supplied data), then returns CSV."""
    res = await svc.execute(_org(ctx), ctx.user, conn_id, body.sql, record_history=False, action="query.export")
    data = to_csv([c.name for c in res.columns], res.rows)
    headers = {"Content-Disposition": 'attachment; filename="query-results.csv"', "Cache-Control": "no-store",
               "X-Row-Count": str(res.row_count), "X-Truncated": str(res.truncated).lower()}
    return Response(content=data, media_type="text/csv; charset=utf-8", headers=headers)
