"""Validate and execute read-only queries on a customer database."""
from __future__ import annotations

import hashlib
import logging
import uuid

import asyncpg
import pymysql
from pytds import tds_base as tds
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import CryptoError
from app.core.errors import AppError, NotFound
from app.core.net import assert_host_allowed
from app.gateways.external_db import executor
from app.gateways.external_db.drivers import classify
from app.gateways.external_db.pool_manager import pool_manager
from app.models.identity import User
from app.repositories.content import HistoryRepository
from app.repositories.tenancy import ConnectionRepository, SnapshotRepository
from app.schemas.query import ColumnOut, IssueOut, QueryResultOut, ValidateOut
from app.services.audit import AuditService
from app.services.billing import BillingService
from app.services.connection import target_of
from app.services.sql_validator import Validation, validate

log = logging.getLogger("app.query")
HARD_MAX_ROWS = 10_000
_MYSQL_TIMEOUT_CODES = {3024, 1317}  # max_execution_time exceeded / query interrupted


class QueryRejected(AppError):
    status_code, code = 422, "QUERY_REJECTED"


class QueryFailed(AppError):  # the database refused the query (syntax, unknown column, ...): the user can fix it
    status_code, code = 400, "QUERY_FAILED"


class QueryTimeout(AppError):
    status_code, code = 408, "QUERY_TIMEOUT"


class DatabaseUnavailable(AppError):
    status_code, code = 502, "DB_UNAVAILABLE"


def _digest(sql: str) -> str:
    return hashlib.sha256(sql.encode()).hexdigest()


def _short(msg: str) -> str:
    return " ".join(str(msg).split())[:400]


def to_validate_out(v: Validation) -> ValidateOut:
    return ValidateOut(valid=v.ok, kind=v.kind, errors=[IssueOut(code=e.code, message=e.message) for e in v.errors],
                       warnings=v.warnings, tables=v.tables)


class QueryService:
    def __init__(self, db: AsyncSession, audit: AuditService):
        self.db, self.audit = db, audit
        self.conns, self.snaps, self.history = ConnectionRepository(db), SnapshotRepository(db), HistoryRepository(db)

    async def _validated(self, org_id: uuid.UUID, conn_id: uuid.UUID, sql: str):
        c = await self.conns.get(org_id, conn_id)  # tenant check: other orgs' ids are 404
        if c is None:
            raise NotFound("Connection not found")
        snap = await self.snaps.get(org_id, conn_id)  # cached schema only: validating never touches the customer DB
        known = default = None
        if snap is not None:
            doc = snap.schema_json
            known = {(s["name"], t["name"]) for s in doc["schemas"] for t in s["tables"]}
            default = doc.get("database") if c.engine == "mysql" else "dbo" if c.engine == "mssql" else "public"
        return c, validate(sql, c.engine, known, default)

    async def validate(self, org_id: uuid.UUID, conn_id: uuid.UUID, sql: str) -> ValidateOut:
        _, v = await self._validated(org_id, conn_id, sql)
        return to_validate_out(v)

    async def execute(self, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID, sql: str, *, source: str = "manual",
                      question: str | None = None, record_history: bool = True, action: str = "query.execute") -> QueryResultOut:
        c, v = await self._validated(org_id, conn_id, sql)
        meta = {"sql_sha256": _digest(sql), "sql_length": len(sql), "engine": c.engine}  # audit never holds the SQL text itself

        def record(status: str, code: str | None = None, ms: int | None = None, rows: int | None = None) -> None:
            if record_history:  # history keeps the SQL text for its owner (never result data)
                self.history.add(organization_id=org_id, user_id=actor.id, connection_id=conn_id, question=question, sql_text=sql,
                                 source=source, status=status, error_code=code, duration_ms=ms, row_count=rows)

        if not v.ok:
            codes = [e.code for e in v.errors]
            record("blocked", codes[0])
            await self.audit.log("query.rejected", actor_id=actor.id, org_id=org_id, resource_type="connection",
                                 resource_id=conn_id, meta={**meta, "codes": codes})
            if any(x in codes for x in ("NOT_READ_ONLY", "FORBIDDEN_FUNCTION", "FORBIDDEN_TABLE", "LOCKING_READ", "UNSAFE_COMMENT")):
                await self.audit.security_event("query.rejected", user_id=actor.id, org_id=org_id, severity="warning",
                                                details={"connection_id": str(conn_id), "codes": codes})
            await self.db.commit()  # keep the audit/history rows: the request is about to fail and roll back
            raise QueryRejected("The query was rejected by validation.",
                                {"issues": [{"code": e.code, "message": e.message} for e in v.errors]})
        billing = BillingService(self.db)
        await billing.enforce(org_id, "query_executed")  # only validated queries count against the plan
        await assert_host_allowed(c.host, c.port)  # SSRF guard re-checked on every execution
        plan_rows = await billing.limit(org_id, "max_rows")
        max_rows = max(1, min(c.max_rows, HARD_MAX_ROWS, plan_rows or HARD_MAX_ROWS))
        billing.record(org_id, actor.id, "query_executed")
        try:
            pool = await pool_manager.get(c.id, target_of(c))
            res = await executor.run(pool, c.engine, sql, max_rows, c.timeout_seconds)
        except CryptoError as e:
            raise DatabaseUnavailable("Stored credentials could not be decrypted") from e
        except Exception as e:  # noqa: BLE001 - mapped below; raw driver errors are not passed through blindly
            err, status, code = await self._map_error(e, actor, org_id, conn_id, meta)
            record(status, code)
            await self.db.commit()
            raise err from e
        record("success", None, res.duration_ms, len(res.rows))
        await self.audit.log(action, actor_id=actor.id, org_id=org_id, resource_type="connection", resource_id=conn_id,
                             meta={**meta, "rows": len(res.rows), "duration_ms": res.duration_ms, "truncated": res.truncated})
        return QueryResultOut(connection_id=conn_id, columns=[ColumnOut(**x) for x in res.columns], rows=res.rows,
                              row_count=len(res.rows), truncated=res.truncated, truncated_reason=res.truncated_reason,
                              max_rows=max_rows, duration_ms=res.duration_ms, warnings=v.warnings)

    async def _map_error(self, e: Exception, actor: User, org_id: uuid.UUID, conn_id: uuid.UUID, meta: dict) -> tuple[AppError, str, str]:
        """Returns (api error, history status, history error code)."""
        if isinstance(e, (asyncpg.QueryCanceledError, TimeoutError)) or (
                isinstance(e, pymysql.err.MySQLError) and e.args and e.args[0] in _MYSQL_TIMEOUT_CODES):
            status, hist, code = "timeout", "timeout", "QUERY_TIMEOUT"
            err: AppError = QueryTimeout("The query took too long and was cancelled. Add filters or a LIMIT.")
        elif isinstance(e, asyncpg.PostgresError) and not isinstance(e, (asyncpg.InvalidPasswordError, asyncpg.InvalidCatalogNameError,
                                                                           asyncpg.InvalidAuthorizationSpecificationError)):
            # SQLSTATE class 42 (syntax/unknown names), 22 (data), 23... are the user's query; their message is safe & useful.
            status, hist, code = "failed", "error", str(e.sqlstate or "QUERY_FAILED")
            err = QueryFailed(_short(e.message), {"sqlstate": e.sqlstate})
        elif isinstance(e, (pymysql.err.ProgrammingError, pymysql.err.DataError, pymysql.err.IntegrityError, pymysql.err.NotSupportedError)) or (
                isinstance(e, pymysql.err.OperationalError) and e.args and e.args[0] not in (1045, 1044, 1049, 2002, 2003, 2006, 2013)):
            msg = e.args[1] if len(e.args) > 1 else "The database rejected the query."
            status, hist, code = "failed", "error", f"MYSQL_{e.args[0] if e.args else 'ERR'}"
            err = QueryFailed(_short(msg), {"mysql_code": e.args[0] if e.args else None})
        elif isinstance(e, (tds.ProgrammingError, tds.DataError, tds.IntegrityError, tds.NotSupportedError)) or (
                isinstance(e, tds.DatabaseError) and not isinstance(e, tds.LoginError) and getattr(e, "number", 0) not in (0, 4060)):
            status, hist, code = "failed", "error", f"MSSQL_{getattr(e, 'number', 0) or 'ERR'}"
            err = QueryFailed(_short(getattr(e, "text", None) or "The database rejected the query."), {"mssql_code": getattr(e, "number", None)})
        else:
            cls = classify(e)
            if cls == "UNKNOWN":
                log.exception("query execution failed connection_id=%s", conn_id)  # details stay server-side
            status, hist, code = "unavailable", "error", "DB_UNAVAILABLE"
            err = DatabaseUnavailable("Could not run the query on the database", {"error_code": cls})
        await self.audit.log("query.failed", actor_id=actor.id, org_id=org_id, resource_type="connection", resource_id=conn_id,
                             meta={**meta, "status": status})
        return err, hist, code
