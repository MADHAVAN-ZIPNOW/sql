"""Run ONE already-validated query on a customer database and return JSON-safe rows.

Defence in depth (validation happens before this): the PostgreSQL query runs in a READ ONLY transaction through a
prepared statement (the extended protocol rejects multiple statements); SQL Server runs on a per-query connection
with ApplicationIntent=ReadOnly and is rolled back (no write is ever committed); MySQL runs under START TRANSACTION READ ONLY on
a pool whose session is read-only, and multi-statements are disabled in the driver. Rows are streamed and capped,
so a huge result set is never loaded into memory.
"""
from __future__ import annotations

import asyncio
import base64
import datetime as dt
import decimal
import ipaddress
import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import aiomysql
from pymysql.constants import FIELD_TYPE
from pytds import tds_base

MAX_CELL_CHARS = 10_000
MAX_RESULT_BYTES = 5_000_000
_MYSQL_TYPES = {v: k.lower() for k, v in vars(FIELD_TYPE).items() if isinstance(v, int)}
_MSSQL_TYPES = {v: k.removeprefix('X').removeprefix('SYB').lower() for k, v in vars(tds_base).items()
                if k.startswith(('SYB', 'XSYB')) and isinstance(v, int)}


@dataclass
class ExecResult:
    columns: list[dict[str, str]]
    rows: list[list[Any]]
    truncated: bool
    truncated_reason: str | None
    duration_ms: int
    warnings: list[str] = field(default_factory=list)


def to_json(v: Any, depth: int = 0) -> Any:
    """Make any driver value JSON-safe without losing precision (big ints / decimals become strings)."""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v if -(2**53) < v < 2**53 else str(v)
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if isinstance(v, str):
        return v if len(v) <= MAX_CELL_CHARS else v[:MAX_CELL_CHARS] + "…"
    if isinstance(v, decimal.Decimal):
        return str(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        head = base64.b16encode(b[:64]).decode().lower()
        return f"\\x{head}{'…' if len(b) > 64 else ''} ({len(b)} bytes)"
    if isinstance(v, (uuid.UUID, ipaddress.IPv4Address, ipaddress.IPv6Address, ipaddress.IPv4Network, ipaddress.IPv6Network)):
        return str(v)
    if depth < 6 and isinstance(v, (list, tuple, set, frozenset)):
        return [to_json(x, depth + 1) for x in v]
    if depth < 6 and isinstance(v, dict):
        return {str(k): to_json(x, depth + 1) for k, x in v.items()}
    return to_json(str(v), depth + 1)


def _size(row: list[Any]) -> int:
    return sum(len(c) if isinstance(c, str) else 8 for c in row)


def _collect(rows_iter_batch: list, max_rows: int) -> tuple[list[list[Any]], bool, str | None]:
    out: list[list[Any]] = []
    total = 0
    for r in rows_iter_batch:
        if len(out) >= max_rows:
            return out, True, "row_limit"
        row = [to_json(c) for c in r]
        total += _size(row)
        if total > MAX_RESULT_BYTES:
            return out, True, "size_limit"
        out.append(row)
    return out, False, None


async def run_postgres(pool, sql: str, max_rows: int, timeout_s: int) -> ExecResult:
    start = time.perf_counter()
    async with asyncio.timeout(timeout_s + 5):  # statement_timeout is the primary limit; this is the backstop
        async with pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                stmt = await conn.prepare(sql)
                cols = [{"name": a.name, "type": a.type.name} for a in stmt.get_attributes()]
                if not cols:
                    raise ValueError("statement returns no rows")
                cursor = await stmt.cursor()
                batch = await cursor.fetch(max_rows + 1)
    rows, truncated, reason = _collect([list(r.values()) for r in batch], max_rows)
    return ExecResult(cols, rows, truncated, reason, int((time.perf_counter() - start) * 1000))


async def run_mysql(pool, sql: str, max_rows: int, timeout_s: int) -> ExecResult:
    start = time.perf_counter()
    async with asyncio.timeout(timeout_s + 5):
        async with pool.acquire() as conn:
            clean = False
            try:
                cur = await conn.cursor(aiomysql.SSCursor)  # unbuffered: rows are streamed, not loaded into memory
                await cur.execute("START TRANSACTION READ ONLY")
                await cur.execute(sql)
                desc = cur.description or ()
                cols = [{"name": d[0], "type": _MYSQL_TYPES.get(d[1], "unknown")} for d in desc]
                batch = list(await cur.fetchmany(max_rows + 1))
                if len(batch) <= max_rows:  # result fully consumed: end the read-only transaction normally
                    await cur.close()
                    await conn.rollback()
                    clean = True
            finally:
                if not clean:
                    conn.close()  # truncated / failed / cancelled: drop the socket rather than drain or reuse it
    rows, truncated, reason = _collect([list(r) for r in batch], max_rows)
    return ExecResult(cols, rows, truncated, reason, int((time.perf_counter() - start) * 1000))


def _run_mssql_sync(pool, sql: str, max_rows: int):
    conn = pool.connect()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        desc = cur.description
        if not desc:
            raise ValueError("statement returns no rows")
        cols = [{"name": d[0] or "", "type": _MSSQL_TYPES.get(d[1], "unknown")} for d in desc]
        batch = cur.fetchmany(max_rows + 1)
        conn.rollback()
    finally:
        conn.close()  # per-query connection: closing also cancels any rows still being streamed
    return cols, batch


async def run_mssql(pool, sql: str, max_rows: int, timeout_s: int) -> ExecResult:
    start = time.perf_counter()
    async with asyncio.timeout(timeout_s + 5):  # the driver's socket timeout is the primary limit
        async with pool.sem:
            cols, batch = await asyncio.to_thread(_run_mssql_sync, pool, sql, max_rows)
    rows, truncated, reason = _collect([list(r) for r in batch], max_rows)
    return ExecResult(cols, rows, truncated, reason, int((time.perf_counter() - start) * 1000))


_RUNNERS = {"postgresql": run_postgres, "mysql": run_mysql, "mssql": run_mssql}


async def run(pool, engine: str, sql: str, max_rows: int, timeout_s: int) -> ExecResult:
    return await _RUNNERS[engine](pool, sql, max_rows, timeout_s)
