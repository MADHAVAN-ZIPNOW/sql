from fastapi import APIRouter, Depends

from app.api.deps import AuthContext, get_billing_service, require_permission
from app.schemas.billing import ChangePlanIn, PlanOut, SubscriptionOut
from app.services.billing import BillingService

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])


@router.get("/plans", response_model=list[PlanOut])
async def plans(_: AuthContext = Depends(require_permission("org:read")), svc: BillingService = Depends(get_billing_service)):
    return await svc.plans()


@router.get("/current", response_model=SubscriptionOut)
async def current(ctx: AuthContext = Depends(require_permission("org:read")), svc: BillingService = Depends(get_billing_service)):
    assert ctx.org_id is not None
    return await svc.current(ctx.org_id)


@router.post("/change-plan", response_model=SubscriptionOut)
async def change_plan(body: ChangePlanIn, ctx: AuthContext = Depends(require_permission("billing:manage")),
                      svc: BillingService = Depends(get_billing_service)):
    assert ctx.org_id is not None
    return await svc.change_plan(ctx.org_id, ctx.user, body)
