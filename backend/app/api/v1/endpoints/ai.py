import uuid

from fastapi import APIRouter, Depends, status

from app.api.deps import AuthContext, get_ai_service, require_permission
from app.core.rate_limit import limit
from app.schemas.ai import AIResultOut, ChatMessageOut, FixIn, GenerateIn, SqlIn
from app.services.ai import AIService

router = APIRouter(prefix="/connections/{conn_id}/ai", tags=["ai"], dependencies=[Depends(limit("ai", 20, 60))])


def _org(ctx: AuthContext):
    assert ctx.org_id is not None
    return ctx.org_id


@router.post("/generate", response_model=AIResultOut)
async def generate(conn_id: uuid.UUID, body: GenerateIn, ctx: AuthContext = Depends(require_permission("ai:generate")),
                   svc: AIService = Depends(get_ai_service)):
    return await svc.generate(_org(ctx), ctx.user, conn_id, body.question, body.history)


@router.post("/explain", response_model=AIResultOut)
async def explain(conn_id: uuid.UUID, body: SqlIn, ctx: AuthContext = Depends(require_permission("ai:generate")),
                  svc: AIService = Depends(get_ai_service)):
    return await svc.explain(_org(ctx), ctx.user, conn_id, body.sql)


@router.post("/optimize", response_model=AIResultOut)
async def optimize(conn_id: uuid.UUID, body: SqlIn, ctx: AuthContext = Depends(require_permission("ai:generate")),
                   svc: AIService = Depends(get_ai_service)):
    return await svc.optimize(_org(ctx), ctx.user, conn_id, body.sql)


@router.post("/fix", response_model=AIResultOut)
async def fix(conn_id: uuid.UUID, body: FixIn, ctx: AuthContext = Depends(require_permission("ai:generate")),
              svc: AIService = Depends(get_ai_service)):
    return await svc.fix(_org(ctx), ctx.user, conn_id, body.sql, body.error)


@router.get("/chat", response_model=list[ChatMessageOut])
async def get_chat(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("ai:generate")),
                   svc: AIService = Depends(get_ai_service)):
    return await svc.get_chat(_org(ctx), ctx.user, conn_id)


@router.delete("/chat", status_code=status.HTTP_204_NO_CONTENT)
async def clear_chat(conn_id: uuid.UUID, ctx: AuthContext = Depends(require_permission("ai:generate")),
                     svc: AIService = Depends(get_ai_service)):
    await svc.clear_chat(_org(ctx), ctx.user, conn_id)
