"""Authentication business logic: registration, login, token rotation, verification, reset, MFA."""
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pyotp
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.errors import AppError, AuthenticationError, Conflict, PermissionDenied
from app.core.security import (DUMMY_HASH, create_access_token, hash_password, hash_token, needs_rehash,
                               new_opaque_token, verify_password)
from app.models.identity import Organization, User
from app.repositories.identity import OrgRepository, TokenRepository, UserRepository
from app.schemas.auth import MeResponse, OrgOut
from app.services.audit import AuditService
from app.services.billing import BillingService
from app.services.email import EmailSender

GENERIC_LOGIN_ERROR = "Invalid email or password"
SHARED_ORG_SLUG = "dtek-team"


@dataclass
class Session:
    access_token: str
    refresh_token: str
    expires_in: int


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mfa_secret(cred) -> str:
    return decrypt_secret(cred.secret, aad=str(cred.user_id).encode())


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"


class AuthService:
    def __init__(self, db: AsyncSession, audit: AuditService, email: EmailSender):
        self.db, self.audit, self.email = db, audit, email
        self.users, self.tokens, self.orgs = UserRepository(db), TokenRepository(db), OrgRepository(db)
        self.settings = get_settings()

    # ---------- registration & verification ----------
    async def register(self, email: str, password: str, full_name: str, org_name: str | None) -> User:
        email = email.lower()
        if await self.users.by_email(email):
            # NOTE: reveals existence; acceptable trade-off for UX, mitigated by rate limiting.
            raise Conflict("An account with this email already exists")
        user = User(email=email, password_hash=hash_password(password), full_name=full_name.strip())
        try:
            await self.users.add(user)
        except IntegrityError as e:  # race on unique email
            raise Conflict("An account with this email already exists") from e
        name = org_name or f"{full_name.strip()}'s Organization"
        slug = _slugify(name)
        if await self.orgs.slug_exists(slug):
            slug = f"{slug}-{uuid.uuid4().hex[:6]}"
        org = await self.orgs.create(Organization(name=name, slug=slug, owner_id=user.id))
        role = await self.orgs.role_by_name("org_admin", "organization")
        await self.orgs.add_member(org.id, user.id, role.id)
        await BillingService(self.db).start(org.id)
        await self._send_token(user, "email_verify", timedelta(hours=24), "Verify your email",
                               "Click the link to verify your email (valid 24 hours):\n{frontend}/verify-email?token={token}")
        await self.audit.log("auth.register", actor_id=user.id, org_id=org.id, resource_type="user", resource_id=user.id)
        return user

    async def _send_token(self, user: User, purpose: str, ttl: timedelta, subject: str, body: str) -> None:
        raw = new_opaque_token()
        await self.tokens.add_auth_token(user_id=user.id, purpose=purpose, token_hash=hash_token(raw),
                                         expires_at=_now() + ttl)
        await self.email.send(user.email, subject, body.format(token=raw, frontend=get_settings().frontend_url.rstrip("/")))

    async def verify_email(self, token: str) -> None:
        t = await self.tokens.consume_auth_token(hash_token(token), "email_verify")
        if t is None:
            raise AppError("Invalid or expired token")
        user = await self.users.by_id(t.user_id)
        if user is None:  # the token outlived its user
            raise AppError("Invalid or expired token")
        user.email_verified_at = _now()
        await self.audit.log("auth.email_verified", actor_id=user.id)

    # ---------- login / sessions ----------
    async def login(self, email: str, password: str, mfa_code: str | None, org_id: uuid.UUID | None,
                    ip: str | None, ua: str | None) -> Session:
        email = email.lower()
        user = await self.users.by_email(email)
        if user is None:
            verify_password(password, DUMMY_HASH)  # equalise timing
            raise AuthenticationError(GENERIC_LOGIN_ERROR)
        if user.locked_until and user.locked_until > _now():
            await self.audit.security_event("login_locked", user_id=user.id)
            raise AuthenticationError(GENERIC_LOGIN_ERROR)
        if not verify_password(password, user.password_hash):
            user.failed_login_count += 1
            if user.failed_login_count >= self.settings.max_failed_logins:
                user.locked_until = _now() + timedelta(minutes=self.settings.lockout_minutes)
                user.failed_login_count = 0
            await self.audit.security_event("login_failed", user_id=user.id)
            await self.db.commit()  # persist counters even though we raise
            raise AuthenticationError(GENERIC_LOGIN_ERROR)
        if not user.is_active:
            raise AuthenticationError(GENERIC_LOGIN_ERROR)
        if user.email_verified_at is None:
            raise PermissionDenied("Email address is not verified")
        mfa = await self.users.get_mfa(user.id)
        if mfa and mfa.enabled_at:
            if not mfa_code or not pyotp.TOTP(_mfa_secret(mfa)).verify(mfa_code, valid_window=1):
                await self.audit.security_event("mfa_failed", user_id=user.id)
                await self.db.commit()
                raise AuthenticationError("MFA code required or invalid", {"mfa_required": True})
        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
        user.failed_login_count, user.locked_until, user.last_login_at = 0, None, _now()
        active_org = await self._pick_org(user.id, org_id)
        session = await self._issue(user, active_org, uuid.uuid4(), ip, ua)
        await self.audit.log("auth.login", actor_id=user.id, org_id=active_org)
        return session

    async def sso_login(self, email: str, full_name: str, ip: str | None, ua: str | None) -> Session | None:
        """Sign in someone Microsoft has verified, creating the account and the shared team workspace as needed."""
        user = await self.users.by_email(email)
        if user is None:  # a random password nobody knows: this account signs in through Microsoft only
            user = await self.users.add(User(email=email, password_hash=hash_password(new_opaque_token()),
                                             full_name=full_name.strip()[:200], email_verified_at=_now()))
        if not user.is_active:
            return None
        org_id = await self.orgs.id_by_slug(SHARED_ORG_SLUG)
        if org_id is None:
            org = await self.orgs.create(Organization(name="DTEK", slug=SHARED_ORG_SLUG, owner_id=user.id))
            org_id = org.id
            await BillingService(self.db).start(org_id, "pro")  # internal team: not held to the free plan's 50 questions
        if await self.orgs.membership(org_id, user.id) is None:
            role = await self.orgs.role_by_name("org_admin", "organization")
            await self.orgs.add_member(org_id, user.id, role.id)
        user.last_login_at = _now()
        session = await self._issue(user, org_id, uuid.uuid4(), ip, ua)
        await self.audit.log("auth.login_microsoft", actor_id=user.id, org_id=org_id)
        return session

    async def _pick_org(self, user_id: uuid.UUID, requested: uuid.UUID | None) -> uuid.UUID | None:
        ms = await self.orgs.memberships(user_id)
        if requested:
            if not any(m.organization_id == requested for m in ms):
                raise PermissionDenied("Not a member of the requested organization")
            return requested
        return ms[0].organization_id if ms else None

    async def _issue(self, user: User, org_id: uuid.UUID | None, family: uuid.UUID, ip, ua) -> Session:
        raw = new_opaque_token()
        await self.tokens.add_refresh(user_id=user.id, token_hash=hash_token(raw), family_id=family, org_id=org_id,
                                      expires_at=_now() + timedelta(days=self.settings.refresh_token_days),
                                      ip=ip, user_agent=(ua or "")[:255] or None)
        sa = await self.users.is_super_admin(user.id)
        return Session(create_access_token(user.id, org_id, sa), raw, self.settings.access_token_minutes * 60)

    async def refresh(self, raw: str | None, ip: str | None, ua: str | None) -> Session:
        if not raw:
            raise AuthenticationError("Missing refresh token")
        t = await self.tokens.refresh_by_hash(hash_token(raw))
        if t is None:
            raise AuthenticationError("Invalid refresh token")
        if t.revoked_at is not None:
            # Reuse of a rotated token => likely theft: kill the whole family.
            await self.tokens.revoke_family(t.family_id)
            await self.audit.security_event("refresh_token_reuse", user_id=t.user_id, severity="high")
            await self.db.commit()
            raise AuthenticationError("Invalid refresh token")
        if t.expires_at < _now():
            raise AuthenticationError("Refresh token expired")
        user = await self.users.by_id(t.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Invalid refresh token")
        t.revoked_at = _now()
        org_id = t.org_id
        if org_id and not await self.orgs.membership(org_id, user.id):
            org_id = await self._pick_org(user.id, None)
        return await self._issue(user, org_id, t.family_id, ip, ua)

    async def switch_org(self, raw: str | None, user: User, org_id: uuid.UUID, ip, ua) -> Session:
        """Issue a new session bound to another organization the user belongs to (rotates the refresh token)."""
        if not raw:
            raise AuthenticationError("Missing refresh token")
        t = await self.tokens.refresh_by_hash(hash_token(raw))
        if t is None or t.revoked_at is not None or t.user_id != user.id or t.expires_at < _now():
            raise AuthenticationError("Invalid refresh token")
        if not await self.orgs.membership(org_id, user.id):
            raise PermissionDenied("Not a member of the requested organization")
        t.revoked_at = _now()
        await self.audit.log("auth.switch_org", actor_id=user.id, org_id=org_id)
        return await self._issue(user, org_id, t.family_id, ip, ua)

    async def logout(self, raw: str | None) -> None:
        if not raw:
            return
        t = await self.tokens.refresh_by_hash(hash_token(raw))
        if t:
            await self.tokens.revoke_family(t.family_id)
            await self.audit.log("auth.logout", actor_id=t.user_id)

    # ---------- password reset ----------
    async def forgot_password(self, email: str) -> None:
        user = await self.users.by_email(email.lower())
        if user and user.is_active:  # response is identical either way (no enumeration)
            await self._send_token(user, "password_reset", timedelta(hours=1), "Reset your password",
                                   "Click the link to reset your password (valid 1 hour):\n{frontend}/reset-password?token={token}")
            await self.audit.log("auth.password_reset_requested", actor_id=user.id)

    async def reset_password(self, token: str, new_password: str) -> None:
        t = await self.tokens.consume_auth_token(hash_token(token), "password_reset")
        if t is None:
            raise AppError("Invalid or expired token")
        user = await self.users.by_id(t.user_id)
        if user is None:  # the token outlived its user
            raise AppError("Invalid or expired token")
        user.password_hash = hash_password(new_password)
        user.failed_login_count, user.locked_until = 0, None
        await self.tokens.revoke_all_for_user(user.id)  # sign out everywhere
        await self.audit.log("auth.password_reset", actor_id=user.id)

    # ---------- MFA ----------
    async def mfa_setup(self, user: User) -> tuple[str, str]:
        existing = await self.users.get_mfa(user.id)
        if existing and existing.enabled_at:
            raise Conflict("MFA is already enabled")
        secret = pyotp.random_base32()
        await self.users.save_mfa(user.id, encrypt_secret(secret, aad=str(user.id).encode()))
        return secret, pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="AI SQL Assistant")

    async def mfa_verify(self, user: User, code: str) -> None:
        cred = await self.users.get_mfa(user.id)
        if cred is None or not pyotp.TOTP(_mfa_secret(cred)).verify(code, valid_window=1):
            raise AppError("Invalid MFA code")
        cred.enabled_at = _now()
        await self.audit.log("auth.mfa_enabled", actor_id=user.id)

    # ---------- profile ----------
    async def me(self, user: User, org_id: uuid.UUID | None) -> MeResponse:
        ms = await self.orgs.memberships(user.id)
        orgs = {o.id: o for o in await self.orgs.organizations([m.organization_id for m in ms])}
        perms: set[str] = set()
        for m in ms:
            if m.organization_id == org_id:
                perms = {p.code for p in m.role.permissions}
        mfa = await self.users.get_mfa(user.id)
        return MeResponse(
            id=user.id, email=user.email, full_name=user.full_name, email_verified=bool(user.email_verified_at),
            mfa_enabled=bool(mfa and mfa.enabled_at), is_super_admin=await self.users.is_super_admin(user.id),
            active_organization_id=org_id,
            organizations=[OrgOut(id=m.organization_id, name=orgs[m.organization_id].name,
                                  slug=orgs[m.organization_id].slug, role=m.role.name) for m in ms],
            permissions=sorted(perms))
