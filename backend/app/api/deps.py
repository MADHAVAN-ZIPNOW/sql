"""FastAPI dependencies: DB session, authentication, tenant context and permission checks."""
import uuid
from dataclasses import dataclass, field

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthenticationError, PermissionDenied
from app.core.rate_limit import client_ip
from app.core.security import decode_access_token
from app.gateways.llm import anthropic_client  # imported at startup: the SDK import is slow and must not stall a request
from app.gateways.llm.base import LLMError
from app.db.session import get_session
from app.models.identity import User
from app.repositories.identity import OrgRepository, UserRepository
from app.services.audit import AuditService
from app.services.auth import AuthService
from app.services.email import get_email_sender

bearer = HTTPBearer(auto_error=False)


def get_audit(request: Request, db: AsyncSession = Depends(get_session)) -> AuditService:
    ip = client_ip(request)
    return AuditService(db, getattr(request.state, "request_id", None), ip, request.headers.get("user-agent"))


def get_auth_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)) -> AuthService:
    return AuthService(db, audit, get_email_sender())


@dataclass
class AuthContext:
    user: User
    org_id: uuid.UUID | None
    permissions: frozenset[str] = field(default_factory=frozenset)
    is_super_admin: bool = False


async def get_auth_context(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                           db: AsyncSession = Depends(get_session)) -> AuthContext:
    if creds is None:
        raise AuthenticationError("Not authenticated")
    claims = decode_access_token(creds.credentials)
    users = UserRepository(db)
    user = await users.by_id(uuid.UUID(claims["sub"]))
    if user is None or not user.is_active:
        raise AuthenticationError("Not authenticated")
    org_id = uuid.UUID(claims["org"]) if claims.get("org") else None
    perms: frozenset[str] = frozenset()
    if org_id:
        # Tenant isolation: membership is re-verified in the DB on every request, never trusted from the token alone.
        m = await OrgRepository(db).membership(org_id, user.id)
        if m is None:
            raise PermissionDenied("Not a member of this organization")
        perms = frozenset(p.code for p in m.role.permissions)
    return AuthContext(user, org_id, perms, await users.is_super_admin(user.id))


def require_permission(code: str):
    async def dep(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if code == "admin:platform":
            if not ctx.is_super_admin:
                raise PermissionDenied("Insufficient permissions")
        elif code not in ctx.permissions:
            raise PermissionDenied("Insufficient permissions")
        return ctx
    return dep


def get_org_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.organization import OrganizationService
    return OrganizationService(db, audit, get_email_sender())


def get_connection_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.connection import ConnectionService
    return ConnectionService(db, audit)


def require_org_permission(code: str):
    """Permission check for routes with {org_id} in the path: the path org must be the caller's active org.

    A mismatch answers 404 (not 403) so organization ids cannot be probed across tenants.
    """
    base = require_permission(code)

    async def dep(org_id: uuid.UUID, ctx: AuthContext = Depends(base)) -> AuthContext:
        if ctx.org_id != org_id:
            from app.core.errors import NotFound
            raise NotFound("Organization not found")
        return ctx
    return dep


def get_schema_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.schema import SchemaService
    return SchemaService(db, audit)


def get_ai_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit),
                   schemas=Depends(get_schema_service)):
    from app.services.ai import AIService
    try:
        return AIService(db, audit, schemas, anthropic_client.get_llm_client())
    except LLMError as e:  # not configured: the service answers 503 AI_UNAVAILABLE after the tenant check
        return AIService(db, audit, schemas, None, e)


def get_query_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.query import QueryService
    return QueryService(db, audit)


def get_history_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.history import HistoryService
    return HistoryService(db, audit)


def get_saved_query_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.saved_query import SavedQueryService
    return SavedQueryService(db, audit)


def get_dashboard_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit),
                          queries=Depends(get_query_service)):
    from app.services.dashboard import DashboardService
    return DashboardService(db, audit, queries)


def get_billing_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.billing import BillingService
    return BillingService(db, audit)


def get_analytics_service(db: AsyncSession = Depends(get_session)):
    from app.services.analytics import AnalyticsService
    return AnalyticsService(db)


def get_audit_view_service(db: AsyncSession = Depends(get_session)):
    from app.services.admin import AuditViewService
    return AuditViewService(db)


def get_platform_service(db: AsyncSession = Depends(get_session), audit: AuditService = Depends(get_audit)):
    from app.services.admin import PlatformService
    return PlatformService(db, audit)
