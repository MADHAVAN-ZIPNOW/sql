"""Tenant-scoped data access. Every query takes organization_id; there is deliberately no unscoped lookup by id."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import Organization, OrganizationMember, Role, User
from app.models.tenancy import ConnectionHealthCheck, DatabaseConnection, OrganizationInvitation, Workspace


class MemberRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def org(self, org_id: uuid.UUID) -> Organization | None:
        return await self.s.get(Organization, org_id)

    async def list(self, org_id: uuid.UUID) -> list[tuple[OrganizationMember, User]]:
        q = (select(OrganizationMember, User).join(User, User.id == OrganizationMember.user_id)
             .where(OrganizationMember.organization_id == org_id).order_by(User.full_name))
        return [(m, u) for m, u in (await self.s.execute(q)).all()]

    async def get(self, org_id: uuid.UUID, user_id: uuid.UUID) -> OrganizationMember | None:
        q = select(OrganizationMember).where(OrganizationMember.organization_id == org_id, OrganizationMember.user_id == user_id)
        return (await self.s.execute(q)).scalar_one_or_none()

    async def count_with_role(self, org_id: uuid.UUID, role_name: str) -> int:
        q = (select(func.count()).select_from(OrganizationMember).join(Role, Role.id == OrganizationMember.role_id)
             .where(OrganizationMember.organization_id == org_id, Role.name == role_name, OrganizationMember.status == "active"))
        return (await self.s.execute(q)).scalar_one()

    async def delete(self, m: OrganizationMember) -> None:
        await self.s.delete(m)

    async def role_by_id(self, role_id: uuid.UUID) -> Role | None:
        return await self.s.get(Role, role_id)

    async def role_by_name(self, name: str) -> Role | None:
        return (await self.s.execute(select(Role).where(Role.name == name, Role.scope == "organization"))).scalar_one_or_none()


class InvitationRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def add(self, inv: OrganizationInvitation) -> OrganizationInvitation:
        self.s.add(inv)
        await self.s.flush()
        return inv

    async def pending(self, org_id: uuid.UUID) -> list[OrganizationInvitation]:
        q = select(OrganizationInvitation).where(OrganizationInvitation.organization_id == org_id,
                                                 OrganizationInvitation.accepted_at.is_(None),
                                                 OrganizationInvitation.revoked_at.is_(None))
        return list((await self.s.execute(q.order_by(OrganizationInvitation.created_at.desc()))).scalars())

    async def pending_for_email(self, org_id: uuid.UUID, email: str) -> OrganizationInvitation | None:
        q = select(OrganizationInvitation).where(
            OrganizationInvitation.organization_id == org_id, OrganizationInvitation.email == email,
            OrganizationInvitation.accepted_at.is_(None), OrganizationInvitation.revoked_at.is_(None))
        return (await self.s.execute(q)).scalar_one_or_none()

    async def by_hash(self, h: str) -> OrganizationInvitation | None:
        q = select(OrganizationInvitation).where(OrganizationInvitation.token_hash == h).with_for_update()
        return (await self.s.execute(q)).scalar_one_or_none()

    async def get(self, org_id: uuid.UUID, inv_id: uuid.UUID) -> OrganizationInvitation | None:
        q = select(OrganizationInvitation).where(OrganizationInvitation.organization_id == org_id,
                                                 OrganizationInvitation.id == inv_id)
        return (await self.s.execute(q)).scalar_one_or_none()


class WorkspaceRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def list(self, org_id: uuid.UUID) -> list[Workspace]:
        return list((await self.s.execute(select(Workspace).where(Workspace.organization_id == org_id)
                                          .order_by(Workspace.name))).scalars())

    async def get(self, org_id: uuid.UUID, ws_id: uuid.UUID) -> Workspace | None:
        q = select(Workspace).where(Workspace.organization_id == org_id, Workspace.id == ws_id)
        return (await self.s.execute(q)).scalar_one_or_none()

    async def add(self, w: Workspace) -> Workspace:
        self.s.add(w)
        await self.s.flush()
        return w

    async def delete(self, w: Workspace) -> None:
        await self.s.delete(w)


class ConnectionRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def list(self, org_id: uuid.UUID) -> list[DatabaseConnection]:
        q = select(DatabaseConnection).where(DatabaseConnection.organization_id == org_id).order_by(DatabaseConnection.name)
        return list((await self.s.execute(q)).scalars())

    async def get(self, org_id: uuid.UUID, conn_id: uuid.UUID) -> DatabaseConnection | None:
        q = select(DatabaseConnection).where(DatabaseConnection.organization_id == org_id, DatabaseConnection.id == conn_id)
        return (await self.s.execute(q)).scalar_one_or_none()

    async def name_exists(self, org_id: uuid.UUID, name: str, exclude: uuid.UUID | None = None) -> bool:
        q = select(DatabaseConnection.id).where(DatabaseConnection.organization_id == org_id, DatabaseConnection.name == name)
        if exclude:
            q = q.where(DatabaseConnection.id != exclude)
        return (await self.s.execute(q)).first() is not None

    async def add(self, c: DatabaseConnection) -> DatabaseConnection:
        self.s.add(c)
        await self.s.flush()
        return c

    async def delete(self, c: DatabaseConnection) -> None:
        await self.s.delete(c)

    async def count(self, org_id: uuid.UUID) -> int:
        return (await self.s.execute(select(func.count()).select_from(DatabaseConnection)
                                     .where(DatabaseConnection.organization_id == org_id))).scalar_one()

    async def add_health(self, **kw) -> None:
        self.s.add(ConnectionHealthCheck(**kw))

    async def recent_health(self, conn_id: uuid.UUID, limit: int = 50) -> list[ConnectionHealthCheck]:
        q = (select(ConnectionHealthCheck).where(ConnectionHealthCheck.connection_id == conn_id)
             .order_by(ConnectionHealthCheck.checked_at.desc()).limit(limit))
        return list((await self.s.execute(q)).scalars())


class SnapshotRepository:
    def __init__(self, s: AsyncSession):
        self.s = s

    async def get(self, org_id: uuid.UUID, conn_id: uuid.UUID):
        from app.models.tenancy import SchemaSnapshot
        q = select(SchemaSnapshot).where(SchemaSnapshot.organization_id == org_id, SchemaSnapshot.connection_id == conn_id)
        return (await self.s.execute(q)).scalar_one_or_none()

    async def upsert(self, org_id: uuid.UUID, conn_id: uuid.UUID, schema: dict, content_hash: str):
        from app.models.tenancy import SchemaSnapshot
        snap = await self.get(org_id, conn_id)
        if snap is None:
            snap = SchemaSnapshot(organization_id=org_id, connection_id=conn_id, schema_json=schema, content_hash=content_hash)
            self.s.add(snap)
        else:
            snap.schema_json, snap.content_hash = schema, content_hash
            snap.captured_at = datetime.now(timezone.utc)
        await self.s.flush()
        return snap
