from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, require_permission
from app.db.session import get_session

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live():
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(db: AsyncSession = Depends(get_session)):
    await db.execute(text("select 1"))
    return {"status": "ready"}


@router.get("/admin/ping", tags=["admin"])
async def admin_ping(_: AuthContext = Depends(require_permission("admin:platform"))):
    """Minimal platform-admin-guarded route used to test authorization; real admin APIs arrive in Stage 9."""
    return {"status": "ok"}
