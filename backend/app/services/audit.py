from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.identity import AuditRepository


class AuditService:
    """Writes audit logs and security events. Never put secrets/passwords in `meta`."""

    def __init__(self, s: AsyncSession, request_id: str | None = None, ip: str | None = None, ua: str | None = None):
        self.repo, self.request_id, self.ip, self.ua = AuditRepository(s), request_id, ip, (ua or "")[:255] or None

    async def log(self, action: str, *, actor_id=None, org_id=None, resource_type=None, resource_id=None, meta=None):
        await self.repo.add_log(action=action, actor_id=actor_id, organization_id=org_id, resource_type=resource_type,
                                resource_id=str(resource_id) if resource_id else None, meta=meta or {},
                                request_id=self.request_id, ip=self.ip, user_agent=self.ua)

    async def security_event(self, type_: str, *, user_id=None, org_id=None, severity="warning", details=None):
        await self.repo.add_event(type=type_, user_id=user_id, organization_id=org_id, severity=severity,
                                  details=details or {})
