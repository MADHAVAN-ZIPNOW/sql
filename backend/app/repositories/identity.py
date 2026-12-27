"""Data access for identity/RBAC/tenancy. The only module (with other repositories) that talks to the app DB."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import (AuditLog, AuthToken, MfaCredential, Organization, OrganizationMember, RefreshToken,
                                 Role, SecurityEvent, User, UserRole)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UserRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def by_email(self, email: str) -> User | None:
        return (await self.s.execute(select(User).where(User.email == email))).scalar_one_or_none()

    async def by_id(self, uid: uuid.UUID) -> User | None:
        return await self.s.get(User, uid)

    async def add(self, user: User) -> User:
        self.s.add(user)
        await self.s.flush()
        return user

    async def is_super_admin(self, uid: uuid.UUID) -> bool:
        q = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            UserRole.user_id == uid, Role.name == "super_admin")
        return (await self.s.execute(q)).first() is not None

    async def get_mfa(self, uid: uuid.UUID) -> MfaCredential | None:
        return (await self.s.execute(select(MfaCredential).where(MfaCredential.user_id == uid))).scalar_one_or_none()

    async def save_mfa(self, uid: uuid.UUID, secret: str) -> MfaCredential:
        cred = await self.get_mfa(uid)
        if cred is None:
            cred = MfaCredential(user_id=uid, secret=secret)
            self.s.add(cred)
        else:
            cred.secret, cred.enabled_at = secret, None
        await self.s.flush()
        return cred


class TokenRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def add_refresh(self, **kw) -> RefreshToken:
        t = RefreshToken(**kw)
        self.s.add(t)
        await self.s.flush()
        return t

    async def refresh_by_hash(self, h: str) -> RefreshToken | None:
        # FOR UPDATE serialises concurrent refreshes using the same token.
        return (await self.s.execute(select(RefreshToken).where(RefreshToken.token_hash == h).with_for_update())).scalar_one_or_none()

    async def revoke_family(self, family_id: uuid.UUID) -> None:
        await self.s.execute(update(RefreshToken).where(RefreshToken.family_id == family_id,
                                                        RefreshToken.revoked_at.is_(None)).values(revoked_at=_now()))

    async def revoke_all_for_user(self, uid: uuid.UUID) -> None:
        await self.s.execute(update(RefreshToken).where(RefreshToken.user_id == uid,
                                                        RefreshToken.revoked_at.is_(None)).values(revoked_at=_now()))

    async def add_auth_token(self, **kw) -> AuthToken:
        t = AuthToken(**kw)
        self.s.add(t)
        await self.s.flush()
        return t

    async def consume_auth_token(self, h: str, purpose: str) -> AuthToken | None:
        t = (await self.s.execute(select(AuthToken).where(AuthToken.token_hash == h, AuthToken.purpose == purpose)
                                  .with_for_update())).scalar_one_or_none()
        if t is None or t.used_at is not None or t.expires_at < _now():
            return None
        t.used_at = _now()
        return t


class OrgRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def role_by_name(self, name: str, scope: str) -> Role:
        return (await self.s.execute(select(Role).where(Role.name == name, Role.scope == scope))).scalar_one()

    async def id_by_slug(self, slug: str) -> uuid.UUID | None:
        return (await self.s.execute(select(Organization.id).where(Organization.slug == slug))).scalar_one_or_none()

    async def slug_exists(self, slug: str) -> bool:
        return (await self.s.execute(select(Organization.id).where(Organization.slug == slug))).first() is not None

    async def create(self, org: Organization) -> Organization:
        self.s.add(org)
        await self.s.flush()
        return org

    async def add_member(self, org_id: uuid.UUID, user_id: uuid.UUID, role_id: uuid.UUID) -> OrganizationMember:
        m = OrganizationMember(organization_id=org_id, user_id=user_id, role_id=role_id)
        self.s.add(m)
        await self.s.flush()
        return m

    async def memberships(self, user_id: uuid.UUID) -> list[OrganizationMember]:
        q = select(OrganizationMember).where(OrganizationMember.user_id == user_id, OrganizationMember.status == "active")
        return list((await self.s.execute(q.order_by(OrganizationMember.created_at))).scalars())

    async def membership(self, org_id: uuid.UUID, user_id: uuid.UUID) -> OrganizationMember | None:
        q = select(OrganizationMember).where(OrganizationMember.organization_id == org_id,
                                             OrganizationMember.user_id == user_id,
                                             OrganizationMember.status == "active")
        return (await self.s.execute(q)).scalar_one_or_none()

    async def organizations(self, ids: list[uuid.UUID]) -> list[Organization]:
        if not ids:
            return []
        return list((await self.s.execute(select(Organization).where(Organization.id.in_(ids)))).scalars())


class AuditRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def add_log(self, **kw) -> None:
        self.s.add(AuditLog(**kw))

    async def add_event(self, **kw) -> None:
        self.s.add(SecurityEvent(**kw))
