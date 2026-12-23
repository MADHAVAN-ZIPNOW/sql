"""Organization, membership, invitation and workspace business rules."""
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound, PermissionDenied
from app.core.security import hash_token, new_opaque_token
from app.models.identity import Organization, User
from app.models.tenancy import OrganizationInvitation, Workspace
from app.repositories.identity import OrgRepository
from app.repositories.tenancy import InvitationRepository, MemberRepository, WorkspaceRepository
from app.schemas.tenancy import InvitationOut, MemberOut
from app.services.audit import AuditService
from app.services.billing import BillingService
from app.services.email import EmailSender


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OrganizationService:
    def __init__(self, db: AsyncSession, audit: AuditService, email: EmailSender):
        self.db, self.audit, self.email = db, audit, email
        self.orgs, self.members = OrgRepository(db), MemberRepository(db)
        self.invites, self.workspaces = InvitationRepository(db), WorkspaceRepository(db)

    # ---- organizations ----
    async def create(self, user: User, name: str) -> Organization:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"
        if await self.orgs.slug_exists(slug):
            slug = f"{slug}-{uuid.uuid4().hex[:6]}"
        org = await self.orgs.create(Organization(name=name.strip(), slug=slug, owner_id=user.id))
        role = await self.orgs.role_by_name("org_admin", "organization")
        await self.orgs.add_member(org.id, user.id, role.id)
        await BillingService(self.db).start(org.id)
        await self.audit.log("org.create", actor_id=user.id, org_id=org.id, resource_type="organization", resource_id=org.id)
        return org

    async def get(self, org_id: uuid.UUID) -> Organization:
        org = await self.members.org(org_id)
        if org is None:
            raise NotFound("Organization not found")
        return org

    async def update(self, org_id: uuid.UUID, actor: User, name: str) -> Organization:
        org = await self.get(org_id)
        org.name = name.strip()
        await self.audit.log("org.update", actor_id=actor.id, org_id=org_id, resource_type="organization", resource_id=org_id)
        return org

    # ---- members ----
    async def list_members(self, org_id: uuid.UUID) -> list[MemberOut]:
        return [MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=m.role.name, status=m.status)
                for m, u in await self.members.list(org_id)]

    async def _org_role(self, name: str):
        role = await self.members.role_by_name(name)
        if role is None:  # platform roles can never be granted through organization APIs
            raise AppError("Unknown role")
        return role

    async def change_role(self, org_id: uuid.UUID, actor: User, target_id: uuid.UUID, role_name: str) -> MemberOut:
        m = await self.members.get(org_id, target_id)
        if m is None:
            raise NotFound("Member not found")
        org = await self.get(org_id)
        if m.role.name == "org_admin" and role_name != "org_admin":
            if org.owner_id == target_id:
                raise PermissionDenied("The organization owner must remain an Organization Admin")
            if await self.members.count_with_role(org_id, "org_admin") <= 1:
                raise Conflict("An organization must keep at least one Organization Admin")
        role = await self._org_role(role_name)
        m.role_id, m.role = role.id, role
        await self.audit.log("member.role_change", actor_id=actor.id, org_id=org_id, resource_type="user",
                             resource_id=target_id, meta={"role": role_name})
        user = await self.db.get(User, target_id)
        return MemberOut(user_id=target_id, email=user.email, full_name=user.full_name, role=role.name, status=m.status)

    async def remove(self, org_id: uuid.UUID, actor: User, target_id: uuid.UUID) -> None:
        m = await self.members.get(org_id, target_id)
        if m is None:
            raise NotFound("Member not found")
        org = await self.get(org_id)
        if org.owner_id == target_id:
            raise PermissionDenied("The organization owner cannot be removed")
        if m.role.name == "org_admin" and await self.members.count_with_role(org_id, "org_admin") <= 1:
            raise Conflict("An organization must keep at least one Organization Admin")
        await self.members.delete(m)
        await self.audit.log("member.remove", actor_id=actor.id, org_id=org_id, resource_type="user", resource_id=target_id)

    # ---- invitations ----
    async def invite(self, org_id: uuid.UUID, actor: User, email: str, role_name: str) -> InvitationOut:
        email = email.lower()
        role = await self._org_role(role_name)
        existing_user = (await self.db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing_user and await self.members.get(org_id, existing_user.id):
            raise Conflict("This person is already a member")
        if await self.invites.pending_for_email(org_id, email):
            raise Conflict("An invitation is already pending for this email")
        await BillingService(self.db).enforce_members(org_id)
        raw = new_opaque_token()
        try:
            inv = await self.invites.add(OrganizationInvitation(
                organization_id=org_id, email=email, role_id=role.id, token_hash=hash_token(raw), invited_by=actor.id,
                expires_at=_now() + timedelta(days=7)))
        except IntegrityError as e:
            raise Conflict("An invitation is already pending for this email") from e
        org = await self.get(org_id)
        link = f"{get_settings().frontend_url}/accept-invite?token={raw}"
        await self.email.send(email, f"You are invited to {org.name}", f"Accept your invitation: {link} token: {raw}")
        await self.audit.log("member.invite", actor_id=actor.id, org_id=org_id, resource_type="invitation",
                             resource_id=inv.id, meta={"role": role_name})
        return InvitationOut(id=inv.id, email=inv.email, role=role.name, expires_at=inv.expires_at)

    async def list_invitations(self, org_id: uuid.UUID) -> list[InvitationOut]:
        out = []
        for i in await self.invites.pending(org_id):
            role = await self.members.role_by_id(i.role_id)
            out.append(InvitationOut(id=i.id, email=i.email, role=role.name, expires_at=i.expires_at))
        return out

    async def revoke_invitation(self, org_id: uuid.UUID, actor: User, inv_id: uuid.UUID) -> None:
        inv = await self.invites.get(org_id, inv_id)
        if inv is None or inv.accepted_at or inv.revoked_at:
            raise NotFound("Invitation not found")
        inv.revoked_at = _now()
        await self.audit.log("member.invite_revoke", actor_id=actor.id, org_id=org_id, resource_id=inv_id)

    async def accept(self, user: User, token: str) -> Organization:
        inv = await self.invites.by_hash(hash_token(token))
        if (inv is None or inv.accepted_at or inv.revoked_at or inv.expires_at < _now()
                or inv.email != user.email.lower()):
            # one message for every failure: do not reveal which invitations exist or for whom
            raise AppError("Invalid or expired invitation")
        if await self.members.get(inv.organization_id, user.id):
            raise Conflict("You are already a member of this organization")
        await BillingService(self.db).enforce_members(inv.organization_id, extra_seat=False)  # this invitation already holds a seat
        await self.orgs.add_member(inv.organization_id, user.id, inv.role_id)
        inv.accepted_at = _now()
        await self.audit.log("member.join", actor_id=user.id, org_id=inv.organization_id, resource_id=inv.id)
        return await self.get(inv.organization_id)

    # ---- workspaces ----
    async def create_workspace(self, org_id: uuid.UUID, actor: User, name: str, description: str) -> Workspace:
        try:
            w = await self.workspaces.add(Workspace(organization_id=org_id, name=name.strip(), description=description))
        except IntegrityError as e:
            raise Conflict("A workspace with this name already exists") from e
        await self.audit.log("workspace.create", actor_id=actor.id, org_id=org_id, resource_type="workspace", resource_id=w.id)
        return w

    async def update_workspace(self, org_id: uuid.UUID, actor: User, ws_id: uuid.UUID, name: str, description: str) -> Workspace:
        w = await self.workspaces.get(org_id, ws_id)
        if w is None:
            raise NotFound("Workspace not found")
        w.name, w.description = name.strip(), description
        try:
            await self.db.flush()
        except IntegrityError as e:
            raise Conflict("A workspace with this name already exists") from e
        await self.audit.log("workspace.update", actor_id=actor.id, org_id=org_id, resource_type="workspace", resource_id=ws_id)
        return w

    async def delete_workspace(self, org_id: uuid.UUID, actor: User, ws_id: uuid.UUID) -> None:
        w = await self.workspaces.get(org_id, ws_id)
        if w is None:
            raise NotFound("Workspace not found")
        await self.workspaces.delete(w)
        await self.audit.log("workspace.delete", actor_id=actor.id, org_id=org_id, resource_type="workspace", resource_id=ws_id)
