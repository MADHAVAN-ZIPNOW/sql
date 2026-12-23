"""External database connection management: encrypted credentials, SSRF guard, testing, health, pooling."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import CryptoError, decrypt_secret, encrypt_secret
from app.core.errors import Conflict, NotFound
from app.core.net import assert_host_allowed
from app.gateways.external_db import drivers
from app.gateways.external_db.base import Target, TestResult
from app.gateways.external_db.pool_manager import pool_manager
from app.models.identity import User
from app.models.tenancy import DatabaseConnection
from app.repositories.tenancy import ConnectionRepository, WorkspaceRepository
from app.schemas.tenancy import ConnectionCreate, ConnectionTestIn, ConnectionUpdate
from app.services.audit import AuditService
from app.services.billing import BillingService


def _aad(conn_id: uuid.UUID, org_id: uuid.UUID) -> bytes:
    """Bind ciphertext to its row + tenant so it cannot be copied to another connection/organization."""
    return f"{org_id}:{conn_id}".encode()


def target_of(c: DatabaseConnection, password: str | None = None) -> Target:
    pw = password if password is not None else decrypt_secret(c.password_encrypted, aad=_aad(c.id, c.organization_id))
    return Target(engine=c.engine, host=c.host, port=c.port, database=c.database_name, username=c.username,
                  password=pw, ssl_mode=c.ssl_mode, timeout_seconds=min(c.timeout_seconds, get_settings().connect_timeout_seconds),
                  query_timeout_seconds=c.timeout_seconds)


class ConnectionService:
    def __init__(self, db: AsyncSession, audit: AuditService):
        self.db, self.audit, self.repo = db, audit, ConnectionRepository(db)

    async def _get(self, org_id: uuid.UUID, conn_id: uuid.UUID) -> DatabaseConnection:
        c = await self.repo.get(org_id, conn_id)
        if c is None:  # same response whether it never existed or belongs to another tenant
            raise NotFound("Connection not found")
        return c

    async def _check_workspace(self, org_id: uuid.UUID, ws_id: uuid.UUID | None) -> None:
        if ws_id and await WorkspaceRepository(self.db).get(org_id, ws_id) is None:
            raise NotFound("Workspace not found")

    async def list(self, org_id: uuid.UUID) -> list[DatabaseConnection]:
        return await self.repo.list(org_id)

    async def get(self, org_id: uuid.UUID, conn_id: uuid.UUID) -> DatabaseConnection:
        return await self._get(org_id, conn_id)

    async def create(self, org_id: uuid.UUID, actor: User, data: ConnectionCreate) -> DatabaseConnection:
        await assert_host_allowed(data.host, data.port)
        await self._check_workspace(org_id, data.workspace_id)
        if await self.repo.name_exists(org_id, data.name):
            raise Conflict("A connection with this name already exists")
        await BillingService(self.db).enforce_connections(org_id)
        cid = uuid.uuid4()
        c = DatabaseConnection(
            id=cid, organization_id=org_id, workspace_id=data.workspace_id, created_by=actor.id, name=data.name.strip(),
            engine=data.engine, host=data.host, port=data.port, database_name=data.database_name, username=data.username,
            password_encrypted=encrypt_secret(data.password, aad=_aad(cid, org_id)),
            encryption_key_id=get_settings().encryption_key_id, ssl_mode=data.ssl_mode, allow_writes=data.allow_writes,
            max_rows=data.max_rows, timeout_seconds=data.timeout_seconds)
        try:
            await self.repo.add(c)
        except IntegrityError as e:
            raise Conflict("A connection with this name already exists") from e
        await self.audit.log("connection.create", actor_id=actor.id, org_id=org_id, resource_type="connection",
                             resource_id=cid, meta={"engine": c.engine, "host": c.host, "database": c.database_name})
        return c

    async def update(self, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID, data: ConnectionUpdate) -> DatabaseConnection:
        c = await self._get(org_id, conn_id)
        fields = data.model_fields_set
        if "name" in fields and data.name and data.name != c.name and await self.repo.name_exists(org_id, data.name, conn_id):
            raise Conflict("A connection with this name already exists")
        if "workspace_id" in fields:
            await self._check_workspace(org_id, data.workspace_id)
        new_host, new_port = data.host or c.host, data.port or c.port
        if new_host != c.host or new_port != c.port:
            await assert_host_allowed(new_host, new_port)
        for f in ("name", "host", "port", "database_name", "username", "ssl_mode", "max_rows", "timeout_seconds",
                  "allow_writes", "workspace_id"):
            if f in fields and (getattr(data, f) is not None or f == "workspace_id"):
                setattr(c, f, getattr(data, f))
        if data.password:
            c.password_encrypted = encrypt_secret(data.password, aad=_aad(c.id, org_id))
            c.encryption_key_id = get_settings().encryption_key_id
        c.status = "unknown"
        try:
            await self.db.flush()
        except IntegrityError as e:
            raise Conflict("A connection with this name already exists") from e
        await pool_manager.evict(c.id)  # pool is rebuilt lazily with the new settings/credentials
        changed = sorted(f for f in fields if f != "password") + (["password"] if data.password else [])
        await self.audit.log("connection.update", actor_id=actor.id, org_id=org_id, resource_type="connection",
                             resource_id=c.id, meta={"fields": changed})
        return c

    async def delete(self, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID) -> None:
        c = await self._get(org_id, conn_id)
        await self.repo.delete(c)
        await pool_manager.evict(conn_id)
        await self.audit.log("connection.delete", actor_id=actor.id, org_id=org_id, resource_type="connection",
                             resource_id=conn_id, meta={"name": c.name})

    async def test_unsaved(self, org_id: uuid.UUID, actor: User, data: ConnectionTestIn) -> TestResult:
        await assert_host_allowed(data.host, data.port)
        t = Target(engine=data.engine, host=data.host, port=data.port, database=data.database_name,
                   username=data.username, password=data.password, ssl_mode=data.ssl_mode,
                   timeout_seconds=get_settings().connect_timeout_seconds)
        res = await drivers.test_target(t)
        await self.audit.log("connection.test_unsaved", actor_id=actor.id, org_id=org_id,
                             meta={"ok": res.ok, "host": data.host, "engine": data.engine})
        return res

    async def test_saved(self, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID) -> TestResult:
        c = await self._get(org_id, conn_id)
        await assert_host_allowed(c.host, c.port)  # re-check: DNS may have changed since creation
        try:
            res = await drivers.test_target(target_of(c))
        except CryptoError:
            res = TestResult(ok=False, error_code="CREDENTIAL_ERROR", message="Stored credentials could not be decrypted.")
        c.status = "healthy" if res.ok else "unhealthy"
        c.last_checked_at = datetime.now(timezone.utc)
        await self.repo.add_health(connection_id=c.id, ok=res.ok, latency_ms=res.latency_ms, error_code=res.error_code)
        await self.audit.log("connection.test", actor_id=actor.id, org_id=org_id, resource_type="connection",
                             resource_id=conn_id, meta={"ok": res.ok, "error": res.error_code})
        return res

    async def health(self, org_id: uuid.UUID, conn_id: uuid.UUID):
        c = await self._get(org_id, conn_id)
        return c, await self.repo.recent_health(conn_id)
