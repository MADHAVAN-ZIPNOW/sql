"""Schema discovery: introspect a customer database through its read-only pool and cache the snapshot."""
from __future__ import annotations

import hashlib
import json
import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import CryptoError
from app.core.errors import AppError
from app.core.net import assert_host_allowed
from app.gateways.external_db import introspect as introspector
from app.gateways.external_db.drivers import classify
from app.gateways.external_db.pool_manager import pool_manager
from app.models.identity import User
from app.models.tenancy import SchemaSnapshot
from app.repositories.tenancy import ConnectionRepository, SnapshotRepository
from app.core.errors import NotFound
from app.services.audit import AuditService
from app.services.connection import target_of


log = logging.getLogger("app.schema")


class SchemaUnavailable(AppError):
    status_code, code = 502, "SCHEMA_UNAVAILABLE"


def _hash(schema: dict) -> str:
    return hashlib.sha256(json.dumps(schema, sort_keys=True, default=str).encode()).hexdigest()


class SchemaService:
    def __init__(self, db: AsyncSession, audit: AuditService):
        self.db, self.audit = db, audit
        self.conns, self.snaps = ConnectionRepository(db), SnapshotRepository(db)

    async def get(self, org_id: uuid.UUID, conn_id: uuid.UUID) -> SchemaSnapshot:
        """Cached snapshot; introspects on first use."""
        snap = await self.snaps.get(org_id, conn_id)
        return snap if snap is not None else await self.refresh(org_id, None, conn_id)

    async def refresh(self, org_id: uuid.UUID, actor: User | None, conn_id: uuid.UUID) -> SchemaSnapshot:
        c = await self.conns.get(org_id, conn_id)
        if c is None:
            raise NotFound("Connection not found")
        await assert_host_allowed(c.host, c.port)
        try:
            pool = await pool_manager.get(c.id, target_of(c))
            schema = await introspector.introspect(pool, c.engine)
        except CryptoError as e:
            raise SchemaUnavailable("Stored credentials could not be decrypted") from e
        except Exception as e:  # noqa: BLE001 - never leak driver text; classify to a stable code
            code = classify(e)
            if code == "UNKNOWN":
                log.exception("schema introspection failed connection_id=%s", conn_id)  # details stay server-side
            await self.audit.log("schema.refresh_failed", actor_id=actor.id if actor else None, org_id=org_id,
                                 resource_type="connection", resource_id=conn_id, meta={"error": code})
            await self.db.commit()  # keep the audit row: the request is about to fail and roll back
            raise SchemaUnavailable("Could not read the database schema", {"error_code": code}) from e
        snap = await self.snaps.upsert(org_id, conn_id, schema, _hash(schema))
        await self.audit.log("schema.refresh", actor_id=actor.id if actor else None, org_id=org_id, resource_type="connection",
                             resource_id=conn_id, meta={"tables": sum(len(s["tables"]) for s in schema["schemas"])})
        return snap
