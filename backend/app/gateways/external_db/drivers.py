"""PostgreSQL (asyncpg), MySQL (aiomysql) and SQL Server (python-tds) drivers: connectivity tests and read-only pools."""
import asyncio
import re
import ssl as ssl_lib
import time

import aiomysql
import asyncpg
import certifi
import pytds
from pytds import tds_base as tds

from app.gateways.external_db.base import ERROR_MESSAGES, Target, TestResult


def _ssl_context(mode: str) -> ssl_lib.SSLContext | None:
    if mode == "disable":
        return None
    ctx = ssl_lib.create_default_context()
    if mode == "require":  # encrypt, but do not verify the certificate (libpq 'require' semantics)
        ctx.check_hostname = False
        ctx.verify_mode = ssl_lib.CERT_NONE
    return ctx


def classify(exc: BaseException) -> str:
    """Map driver exceptions to stable codes; raw driver text is never returned to clients."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "TIMEOUT"
    if isinstance(exc, asyncpg.InvalidPasswordError) or isinstance(exc, asyncpg.InvalidAuthorizationSpecificationError):
        return "AUTH_FAILED"
    if isinstance(exc, asyncpg.InvalidCatalogNameError):
        return "DATABASE_NOT_FOUND"
    if isinstance(exc, tds.LoginError):
        return "AUTH_FAILED"
    if isinstance(exc, tds.DatabaseError) and getattr(exc, "number", 0) == 4060:  # cannot open database
        return "DATABASE_NOT_FOUND"
    if isinstance(exc, tds.Error) and ("certificate" in str(exc).lower() or "tls" in str(exc).lower()):
        return "SSL_ERROR"
    if isinstance(exc, ssl_lib.SSLError) or "ssl" in type(exc).__name__.lower():
        return "SSL_ERROR"
    if isinstance(exc, aiomysql.OperationalError):
        code = exc.args[0] if exc.args else 0
        return {1045: "AUTH_FAILED", 1044: "DATABASE_NOT_FOUND", 1049: "DATABASE_NOT_FOUND", 2003: "HOST_UNREACHABLE",
                2002: "HOST_UNREACHABLE", 2006: "HOST_UNREACHABLE"}.get(code, "UNKNOWN")
    if "rejected ssl upgrade" in str(exc).lower():  # asyncpg: server has SSL off but the connection asked for it
        return "SSL_ERROR"
    if isinstance(exc, (OSError, ConnectionError)):
        return "HOST_UNREACHABLE"
    return "UNKNOWN"


_PG_WRITE_CHECK = """
select r.rolsuper, r.rolcreatedb, r.rolcreaterole,
       has_schema_privilege(current_user, 'public', 'CREATE') as schema_create,
       exists(select 1 from information_schema.role_table_grants
              where grantee = current_user and privilege_type in ('INSERT','UPDATE','DELETE','TRUNCATE')) as table_write
from pg_roles r where r.rolname = current_user"""
_MYSQL_WRITE_RE = re.compile(r"\b(ALL PRIVILEGES|INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|GRANT OPTION|FILE|SUPER)\b", re.I)


async def test_target(t: Target) -> TestResult:
    start = time.perf_counter()
    try:
        async with asyncio.timeout(t.timeout_seconds):
            if t.engine == "postgresql":
                res = await _test_pg(t)
            elif t.engine == "mssql":
                res = await asyncio.to_thread(_test_mssql, t)
            else:
                res = await _test_mysql(t)
        res.latency_ms = int((time.perf_counter() - start) * 1000)
        return res
    except Exception as e:  # noqa: BLE001 - classified below, details deliberately dropped
        code = classify(e)
        return TestResult(ok=False, latency_ms=int((time.perf_counter() - start) * 1000), error_code=code,
                          message=ERROR_MESSAGES[code])


async def _test_pg(t: Target) -> TestResult:
    conn = await asyncpg.connect(host=t.host, port=t.port, user=t.username, password=t.password, database=t.database,
                                 ssl=_ssl_context(t.ssl_mode) if t.ssl_mode != "disable" else False,
                                 timeout=t.timeout_seconds)
    try:
        version = await conn.fetchval("show server_version")
        row = await conn.fetchrow(_PG_WRITE_CHECK)
    finally:
        await conn.close()
    warnings = []
    if row and (row["rolsuper"] or row["rolcreatedb"] or row["rolcreaterole"] or row["table_write"] or row["schema_create"]):
        warnings.append("The database user has write or administrative privileges. Use a read-only user "
                        "(GRANT SELECT only) for defence in depth.")
    return TestResult(ok=True, server_version=str(version), warnings=warnings)


async def _test_mysql(t: Target) -> TestResult:
    conn = await aiomysql.connect(host=t.host, port=t.port, user=t.username, password=t.password, db=t.database,
                                  ssl=_ssl_context(t.ssl_mode), connect_timeout=t.timeout_seconds)
    try:
        async with conn.cursor() as cur:
            await cur.execute("select version()")
            version = (await cur.fetchone())[0]
            await cur.execute("show grants for current_user()")
            grants = " ".join(r[0] for r in await cur.fetchall())
    finally:
        conn.close()
    warnings = []
    if _MYSQL_WRITE_RE.search(grants):
        warnings.append("The database user has write or administrative privileges. Use a read-only user "
                        "(GRANT SELECT only) for defence in depth.")
    return TestResult(ok=True, server_version=str(version), warnings=warnings)


def mssql_connect(t: Target, query_timeout: int | None = None):
    """Open one SQL Server connection (blocking: call from a worker thread).

    ssl_mode 'disable' = plain TCP. Any other mode negotiates TLS and verifies the server certificate against the
    certifi CA bundle ('verify-full' also checks the host name). Self-signed dev servers must use 'disable'.
    """
    kw: dict = dict(dsn=t.host, port=t.port, database=t.database, user=t.username, password=t.password,
                    login_timeout=t.timeout_seconds, timeout=query_timeout, autocommit=False,
                    appname="ai-sql-assistant", readonly=True)  # readonly => ApplicationIntent=ReadOnly
    if t.ssl_mode != "disable":
        kw.update(cafile=certifi.where(), validate_host=t.ssl_mode == "verify-full")
    return pytds.connect(**kw)


_MSSQL_WRITE_CHECK = """select is_srvrolemember('sysadmin') as sysadmin, is_member('db_owner') as db_owner,
  is_member('db_datawriter') as writer, is_member('db_ddladmin') as ddl"""


def _test_mssql(t: Target) -> TestResult:
    conn = mssql_connect(t, t.timeout_seconds)
    try:
        cur = conn.cursor()
        cur.execute("select cast(serverproperty('ProductVersion') as nvarchar(50)), cast(serverproperty('Edition') as nvarchar(100))")
        ver, edition = cur.fetchone()
        cur.execute(_MSSQL_WRITE_CHECK)
        flags = cur.fetchone()
        conn.rollback()
    finally:
        conn.close()
    warnings = []
    if any(flags):
        warnings.append("The database user has write or administrative privileges. Use a read-only user "
                        "(db_datareader role only) for defence in depth.")
    return TestResult(ok=True, server_version=f"SQL Server {ver} ({edition})", warnings=warnings)


class MssqlPool:
    """python-tds is blocking, so each query uses a fresh short-lived connection on a worker thread.
    The semaphore bounds concurrent connections per customer database."""

    def __init__(self, target: Target, max_size: int) -> None:
        self.target = target
        self.sem = asyncio.Semaphore(max_size)

    def connect(self):
        return mssql_connect(self.target, self.target.query_timeout_seconds)

    async def close(self) -> None:  # nothing is held open between queries
        return None


async def create_pool(t: Target, max_size: int = 5):
    """Pools are read-only by default: the session itself refuses writes, independent of SQL validation."""
    if t.engine == "mssql":
        return MssqlPool(t, max_size)
    if t.engine == "postgresql":
        return await asyncpg.create_pool(
            host=t.host, port=t.port, user=t.username, password=t.password, database=t.database,
            ssl=_ssl_context(t.ssl_mode) if t.ssl_mode != "disable" else False, min_size=0, max_size=max_size,
            timeout=t.timeout_seconds, max_inactive_connection_lifetime=300,
            server_settings={"default_transaction_read_only": "on",
                             "statement_timeout": str(t.query_timeout_seconds * 1000),
                             "application_name": "ai-sql-assistant"})
    return await aiomysql.create_pool(
        host=t.host, port=t.port, user=t.username, password=t.password, db=t.database, ssl=_ssl_context(t.ssl_mode),
        minsize=0, maxsize=max_size, connect_timeout=t.timeout_seconds, autocommit=True,
        init_command=f"SET SESSION TRANSACTION READ ONLY; SET SESSION max_execution_time={t.query_timeout_seconds * 1000}")
