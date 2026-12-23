"""Query validation + execution against REAL PostgreSQL and MySQL."""
import json
import uuid

import aiomysql
import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.db.session import get_engine
from app.gateways.external_db import executor
from app.gateways.external_db.base import Target
from app.gateways.external_db.pool_manager import pool_manager
from tests.conftest import add_member, login_as, register_verified

PG = dict(engine="postgresql", host="127.0.0.1", port=55432, database_name="sqlassist_test", ssl_mode="disable",
          username="sqlassist", password="devpassword")
MY = dict(engine="mysql", host="127.0.0.1", port=53500, database_name="qtest", ssl_mode="disable",
          username="root", password="rootpassword")
CFG = {"postgresql": PG, "mysql": MY}
ENGINES = ["postgresql", "mysql"]


@pytest_asyncio.fixture(scope="session", autouse=True)
async def data(migrated_db):
    async with get_engine().begin() as c:
        for s in ["drop schema if exists q_test cascade", "create schema q_test",
                  "create table q_test.items (id int primary key, name text, price numeric(10,2))",
                  "insert into q_test.items select g, 'item ' || g, g * 1.10 from generate_series(1, 50) g",
                  """create table q_test.zoo (i8 bigint, n numeric(30,10), ts timestamptz, d date, u uuid, j jsonb, b bytea,
                      f double precision, arr int[], iv interval, ip inet, t text, nul text)""",
                  """insert into q_test.zoo values (9007199254740993, 12345678901234567890.1234567890, '2026-03-04 05:06:07+00',
                      '2026-03-04', '123e4567-e89b-12d3-a456-426614174000', '{"a": [1, 2, {"b": null}]}', '\\x00ff10',
                      'NaN', '{1,2,3}', '1 day 2 hours', '10.0.0.1', 'héllo ☃', null)"""]:
            await c.execute(text(s))
    conn = await aiomysql.connect(host="127.0.0.1", port=53500, user="root", password="rootpassword")
    async with conn.cursor() as cur:
        for s in ["drop database if exists qtest", "create database qtest", "use qtest",
                  "create table items (id int primary key, name text, price decimal(10,2))",
                  "insert into items select seq, concat('item ', seq), seq * 1.10 from (with recursive s(seq) as (select 1 union all select seq + 1 from s where seq < 50) select seq from s) x",
                  """create table zoo (i8 bigint, n decimal(30,10), ts datetime, d date, j json, b blob, f double, t text, nul text, tiny tinyint(1))""",
                  """insert into zoo values (9007199254740993, 12345678901234567890.1234567890, '2026-03-04 05:06:07', '2026-03-04',
                      '{"a": [1, 2, {"b": null}]}', 0x00ff10, 1.5, 'héllo ☃', null, 1)"""]:
            await cur.execute(s)
    await conn.commit()
    conn.close()


@pytest_asyncio.fixture(autouse=True)
async def _close_pools():
    yield
    await pool_manager.close_all()


async def setup(client, mail, engine, owner="owner@example.com", **extra):
    await register_verified(client, mail, owner, "Acme")
    h = await login_as(client, owner)
    r = await client.post("/connections", headers=h, json={**CFG[engine], "name": "c", **extra})
    assert r.status_code == 201, r.text
    return h, r.json()["id"]


async def run(client, h, cid, sql):
    return await client.post(f"/connections/{cid}/query/execute", headers=h, json={"sql": sql})


async def rows_of(table):  # direct DB state check, independent of the app
    async with get_engine().connect() as c:
        return (await c.execute(text(f"select count(*) from {table}"))).scalar_one()


async def audit(action):
    async with get_engine().connect() as c:
        return [r[0] for r in await c.execute(text("select metadata from audit_logs where action=:a"), {"a": action})]


# ---------------- happy path ----------------
@pytest.mark.parametrize("engine", ENGINES)
async def test_select_returns_columns_types_rows(client, mail, engine):
    h, cid = await setup(client, mail, engine)
    r = await run(client, h, cid, "select id, name, price from items where id <= 3 order by id" if engine == "mysql"
                  else "select id, name, price from q_test.items where id <= 3 order by id")
    assert r.status_code == 200, r.text
    b = r.json()
    assert [c["name"] for c in b["columns"]] == ["id", "name", "price"]
    assert b["rows"] == [[1, "item 1", "1.10"], [2, "item 2", "2.20"], [3, "item 3", "3.30"]]
    assert b["row_count"] == 3 and b["truncated"] is False and b["truncated_reason"] is None and b["max_rows"] == 1000
    assert b["duration_ms"] >= 0 and any("no LIMIT" in w for w in b["warnings"])
    assert b["columns"][0]["type"] in ("int4", "long")


async def test_postgres_types_are_serialized_losslessly(client, mail):
    h, cid = await setup(client, mail, "postgresql")
    r = await run(client, h, cid, "select * from q_test.zoo")
    assert r.status_code == 200, r.text
    row = dict(zip([c["name"] for c in r.json()["columns"]], r.json()["rows"][0]))
    assert row["i8"] == "9007199254740993"  # > 2^53 as string: no precision loss in JavaScript
    assert row["n"] == "12345678901234567890.1234567890"
    assert row["ts"].startswith("2026-03-04T05:06:07") and row["d"] == "2026-03-04"
    assert row["u"] == "123e4567-e89b-12d3-a456-426614174000"
    assert json.loads(row["j"]) == {"a": [1, 2, {"b": None}]} if isinstance(row["j"], str) else row["j"] == {"a": [1, 2, {"b": None}]}
    assert row["b"].startswith("\\x00ff10") and "3 bytes" in row["b"]
    assert row["f"] == "nan" and row["arr"] == [1, 2, 3] and row["ip"] == "10.0.0.1" and row["t"] == "héllo ☃" and row["nul"] is None
    assert "2" in row["iv"]


async def test_mysql_types_are_serialized_losslessly(client, mail):
    h, cid = await setup(client, mail, "mysql")
    r = await run(client, h, cid, "select * from zoo")
    assert r.status_code == 200, r.text
    row = dict(zip([c["name"] for c in r.json()["columns"]], r.json()["rows"][0]))
    assert row["i8"] == "9007199254740993" and row["n"] == "12345678901234567890.1234567890"
    assert row["ts"].startswith("2026-03-04T05:06:07") and row["d"] == "2026-03-04"
    assert row["b"].startswith("\\x00ff10") and row["f"] == 1.5 and row["t"] == "héllo ☃" and row["nul"] is None and row["tiny"] == 1
    assert json.loads(row["j"]) == {"a": [1, 2, {"b": None}]}


@pytest.mark.parametrize("engine", ENGINES)
async def test_duplicate_column_names_are_kept(client, mail, engine):
    h, cid = await setup(client, mail, engine)
    t = "items" if engine == "mysql" else "q_test.items"
    r = await run(client, h, cid, f"select a.id, b.id from {t} a join {t} b on b.id = a.id where a.id = 1")
    assert r.status_code == 200 and [c["name"] for c in r.json()["columns"]] == ["id", "id"] and r.json()["rows"] == [[1, 1]]


@pytest.mark.parametrize("engine", ENGINES)
async def test_row_cap_truncates_and_pool_stays_healthy(client, mail, engine):
    h, cid = await setup(client, mail, engine, max_rows=10)
    t = "items" if engine == "mysql" else "q_test.items"
    r = await run(client, h, cid, f"select * from {t} order by id")
    b = r.json()
    assert r.status_code == 200 and b["row_count"] == 10 and b["truncated"] is True and b["truncated_reason"] == "row_limit" and b["max_rows"] == 10
    assert [x[0] for x in b["rows"]] == list(range(1, 11))
    again = await run(client, h, cid, "select 1 as one")  # the pool must still work after a truncated read
    assert again.status_code == 200 and again.json()["rows"] == [[1]]
    exact = await run(client, h, cid, f"select * from {t} where id <= 10")  # exactly at the cap is NOT truncated
    assert exact.json()["row_count"] == 10 and exact.json()["truncated"] is False


async def test_query_timeout_postgres(client, mail):
    h, cid = await setup(client, mail, "postgresql", timeout_seconds=1)
    r = await run(client, h, cid, "select count(*) from generate_series(1, 5000000000)")
    assert r.status_code == 408 and r.json()["error"]["code"] == "QUERY_TIMEOUT"
    ok = await run(client, h, cid, "select 1 as one")
    assert ok.status_code == 200
    assert (await audit("query.failed"))[0]["status"] == "timeout"


async def test_query_timeout_mysql(client, mail):
    h, cid = await setup(client, mail, "mysql", timeout_seconds=1)
    r = await run(client, h, cid, "select count(*) from information_schema.columns a, information_schema.columns b, information_schema.columns c")
    assert r.status_code == 408 and r.json()["error"]["code"] == "QUERY_TIMEOUT", r.text
    assert (await run(client, h, cid, "select 1 as one")).status_code == 200


@pytest.mark.parametrize("engine,sql,needle", [("postgresql", "select nope from q_test.items", "nope"), ("mysql", "select nope from items", "nope"),
                                               ("postgresql", "select * from q_test.missing", "missing"), ("mysql", "select * from missing", "missing"),
                                               ("postgresql", "select 1/0", "zero"), ("postgresql", "select 'abc'::int", "abc")])
async def test_database_errors_are_returned_so_the_user_can_fix_them(client, mail, engine, sql, needle):
    h, cid = await setup(client, mail, engine)
    r = await run(client, h, cid, sql)
    assert r.status_code == 400 and r.json()["error"]["code"] == "QUERY_FAILED", r.text
    assert needle in r.json()["error"]["message"]
    assert "devpassword" not in r.text and "rootpassword" not in r.text
    again = await run(client, h, cid, "select 1 as one")  # an errored query must not poison the pool
    assert again.status_code == 200


# ---------------- validation gate through the API ----------------
@pytest.mark.parametrize("engine,sql,code", [
    ("postgresql", "delete from q_test.items", "NOT_READ_ONLY"), ("mysql", "delete from items", "NOT_READ_ONLY"),
    ("postgresql", "select 1; drop table q_test.items", "MULTIPLE_STATEMENTS"), ("mysql", "select 1; drop table items", "MULTIPLE_STATEMENTS"),
    ("postgresql", "select pg_sleep(30)", "FORBIDDEN_FUNCTION"), ("mysql", "select sleep(30)", "FORBIDDEN_FUNCTION"),
    ("postgresql", "select * from pg_authid", "FORBIDDEN_TABLE"), ("mysql", "select * from mysql.user", "FORBIDDEN_TABLE"),
    ("mysql", "select 1 /*!50000 , sleep(30) */", "UNSAFE_COMMENT"),
])
async def test_rejected_queries_never_reach_the_database(client, mail, engine, sql, code):
    h, cid = await setup(client, mail, engine)
    before = pool_manager.size()
    r = await run(client, h, cid, sql)
    assert r.status_code == 422 and r.json()["error"]["code"] == "QUERY_REJECTED", r.text
    assert code in [i["code"] for i in r.json()["error"]["details"]["issues"]]
    assert pool_manager.size() == before  # no connection was even opened
    rej = await audit("query.rejected")
    assert code in rej[0]["codes"] and sql not in json.dumps(rej)  # audited by hash, not by text
    assert len(rej[0]["sql_sha256"]) == 64
    async with get_engine().connect() as c:
        n = (await c.execute(text("select count(*) from security_events where type='query.rejected'"))).scalar_one()
    assert n == (0 if code in ("MULTIPLE_STATEMENTS",) else 1)


async def test_audit_of_successful_run_has_hash_and_counts_not_sql(client, mail):
    h, cid = await setup(client, mail, "postgresql")
    sql = "select id from q_test.items where name = 'confidential-needle' or id < 4"
    assert (await run(client, h, cid, sql)).status_code == 200
    (meta,) = await audit("query.execute")
    assert meta["rows"] == 3 and meta["truncated"] is False and meta["engine"] == "postgresql" and len(meta["sql_sha256"]) == 64
    assert "confidential" not in json.dumps(meta)


async def test_validate_endpoint_is_side_effect_free(client, mail):
    h, cid = await setup(client, mail, "postgresql")
    ok = await client.post(f"/connections/{cid}/query/validate", headers=h, json={"sql": "select * from q_test.items"})
    assert ok.status_code == 200 and ok.json()["valid"] is True and ok.json()["errors"] == [] and ok.json()["kind"] == "select"
    bad = await client.post(f"/connections/{cid}/query/validate", headers=h, json={"sql": "update q_test.items set price = 0"})
    assert bad.status_code == 200 and bad.json()["valid"] is False and bad.json()["errors"][0]["code"] == "NOT_READ_ONLY"
    assert pool_manager.size() == 0  # validation never touched the customer database
    assert await audit("query.execute") == []


# ---------------- defence in depth: bypass the validator on purpose ----------------
async def _pool(engine):
    c = CFG[engine]
    return await pool_manager.get(uuid.uuid4(), Target(engine=engine, host=c["host"], port=c["port"], database=c["database_name"],
                                                      username=c["username"], password=c["password"], ssl_mode="disable"))


@pytest.mark.parametrize("engine,sql", [
    ("postgresql", "delete from q_test.items"), ("postgresql", "update q_test.items set price = 0"),
    ("postgresql", "insert into q_test.items values (999, 'x', 1)"), ("postgresql", "create table q_test.evil (a int)"),
    ("postgresql", "drop table q_test.items"), ("postgresql", "truncate q_test.items"),
    ("postgresql", "with d as (delete from q_test.items returning *) select * from d"),
    ("mysql", "delete from items"), ("mysql", "update items set price = 0"), ("mysql", "insert into items values (999, 'x', 1)"),
    ("mysql", "create table evil (a int)"), ("mysql", "drop table items"), ("mysql", "truncate items"),
])
async def test_database_layer_refuses_writes_even_if_validation_is_bypassed(engine, sql):
    pool = await _pool(engine)
    with pytest.raises(Exception) as e:
        await executor.run(pool, engine, sql, 100, 10)
    assert e.type is not AssertionError
    check = await executor.run(pool, engine, "select count(*) from " + ("items" if engine == "mysql" else "q_test.items"), 10, 10)
    assert check.rows == [[50]]  # data untouched


@pytest.mark.parametrize("engine", ENGINES)
async def test_driver_layer_refuses_multiple_statements(engine):
    pool = await _pool(engine)
    t = "items" if engine == "mysql" else "q_test.items"
    with pytest.raises(Exception):
        await executor.run(pool, engine, f"select 1; delete from {t}", 100, 10)
    check = await executor.run(pool, engine, f"select count(*) from {t}", 10, 10)
    assert check.rows == [[50]]


async def test_postgres_session_is_left_clean_after_a_query():
    pool = await _pool("postgresql")
    await executor.run(pool, "postgresql", "select 1", 10, 10)
    async with pool.acquire() as conn:
        assert await conn.fetchval("show transaction_read_only") == "on"
        assert await conn.fetchval("select count(*) from pg_stat_activity where application_name='ai-sql-assistant' and state='idle in transaction'") == 0


# ---------------- tenancy / permissions / validation ----------------
async def test_other_tenant_gets_404(client, mail):
    _, cid = await setup(client, mail, "postgresql")
    await register_verified(client, mail, "mallory@example.com", "Evil")
    mh = await login_as(client, "mallory@example.com")
    for path in ("execute", "validate"):
        r = await client.post(f"/connections/{cid}/query/{path}", headers=mh, json={"sql": "select 1"})
        assert r.status_code == 404, (path, r.text)
    assert pool_manager.size() == 0


async def test_permissions_and_input_validation(client, mail):
    h, cid = await setup(client, mail, "postgresql")
    assert (await client.post(f"/connections/{cid}/query/execute", json={"sql": "select 1"})).status_code == 401
    await register_verified(client, mail, "viewer@example.com", "VOrg")
    await add_member("viewer@example.com", "owner@example.com", "viewer")
    vh = await login_as(client, "viewer@example.com", "owner@example.com")
    assert (await run(client, vh, cid, "select 1")).status_code == 403
    assert (await client.post(f"/connections/{cid}/query/validate", headers=vh, json={"sql": "select 1"})).status_code == 403
    await register_verified(client, mail, "analyst@example.com", "AOrg")
    await add_member("analyst@example.com", "owner@example.com", "analyst")
    ah = await login_as(client, "analyst@example.com", "owner@example.com")
    assert (await run(client, ah, cid, "select 1 as one")).status_code == 200
    assert (await run(client, h, cid, "")).status_code == 422
    assert (await run(client, h, cid, "x" * 20001)).status_code == 422
    assert (await client.post(f"/connections/{cid}/query/execute", headers=h, json={})).status_code == 422


async def test_unreachable_database_is_a_sanitized_502(client, mail):
    h, cid = await setup(client, mail, "postgresql")
    await client.patch(f"/connections/{cid}", headers=h, json={"port": 1})
    r = await run(client, h, cid, "select 1")
    assert r.status_code == 502 and r.json()["error"]["code"] == "DB_UNAVAILABLE" and "error_code" in r.json()["error"]["details"]
    assert "devpassword" not in r.text


async def test_writes_are_refused_even_when_the_connection_allows_writes(client, mail):
    # allow_writes + query:write exist in the data model, but Stage 7 deliberately executes nothing but SELECT.
    h, cid = await setup(client, mail, "postgresql", allow_writes=True)
    r = await run(client, h, cid, "delete from q_test.items")
    assert r.status_code == 422 and r.json()["error"]["details"]["issues"][0]["code"] == "NOT_READ_ONLY"
    assert await rows_of("q_test.items") == 50
