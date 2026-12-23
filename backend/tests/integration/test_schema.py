"""Schema discovery against real PostgreSQL and MySQL databases."""
import uuid

import aiomysql
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.db.session import get_engine
from app.gateways.external_db.pool_manager import pool_manager
from tests.conftest import add_member, register_verified, login_as

PG = dict(engine="postgresql", host="127.0.0.1", port=55432, database_name="sqlassist_test", ssl_mode="disable",
          username="sqlassist", password="devpassword")
MY = dict(engine="mysql", host="127.0.0.1", port=53500, database_name="sampledb", ssl_mode="disable",
          username="root", password="rootpassword")

PG_DDL = [
    "drop schema if exists shop_test cascade", "create schema shop_test",
    """create table shop_test.customers (id serial primary key, email varchar(120) not null unique,
        full_name text, created_at timestamptz not null default now())""",
    "comment on table shop_test.customers is 'People who buy things'",
    "comment on column shop_test.customers.email is 'Login email'",
    """create table shop_test.orders (id bigserial primary key, customer_id int not null
        references shop_test.customers(id) on delete cascade on update restrict,
        total numeric(10,2) default 0, status varchar(20) not null default 'new')""",
    "create index orders_status_idx on shop_test.orders (status, customer_id)",
    """create table shop_test.order_items (order_id bigint not null references shop_test.orders(id), line int not null,
        sku text, primary key (order_id, line))""",
    "create view shop_test.big_orders as select * from shop_test.orders where total > 100",
]
MY_DDL = [
    "set foreign_key_checks=0", "drop view if exists big_orders", "drop table if exists order_items", "drop table if exists orders",
    "drop table if exists customers", "set foreign_key_checks=1",
    "create table customers (id int auto_increment primary key, email varchar(120) not null, full_name text, "
    "unique key uq_email (email)) comment='People who buy things'",
    "create table orders (id bigint auto_increment primary key, customer_id int not null, total decimal(10,2) default 0, "
    "status varchar(20) not null default 'new', key orders_status_idx (status, customer_id), "
    "constraint fk_orders_customer foreign key (customer_id) references customers(id) on delete cascade on update restrict)",
    "create table order_items (order_id bigint not null, line int not null, sku text, primary key (order_id, line), "
    "constraint fk_items_order foreign key (order_id) references orders(id))",
    "create view big_orders as select * from orders where total > 100",
]


@pytest_asyncio.fixture(scope="session", autouse=True)
async def sample_schemas(migrated_db):
    async with get_engine().begin() as c:
        for s in PG_DDL:
            await c.execute(text(s))
    conn = await aiomysql.connect(host="127.0.0.1", port=53500, user="root", password="rootpassword", db="sampledb")
    async with conn.cursor() as cur:
        for s in MY_DDL:
            await cur.execute(s)
    await conn.commit()
    conn.close()


@pytest_asyncio.fixture(autouse=True)
async def _close_pools():
    yield
    await pool_manager.close_all()


async def _setup(client, mail, cfg):
    await register_verified(client, mail, "owner@example.com", "Acme")
    h = await login_as(client, "owner@example.com")
    cid = (await client.post("/connections", headers=h, json={**cfg, "name": "c"})).json()["id"]
    return h, cid


def _tables(snap, schema):
    return {t["name"]: t for s in snap["schema"]["schemas"] if s["name"] == schema for t in s["tables"]}


def _check_shop(tables, engine):
    assert set(tables) == {"customers", "orders", "order_items", "big_orders"}
    cust, orders, items, view = (tables[k] for k in ("customers", "orders", "order_items", "big_orders"))
    assert view["type"] == "view" and cust["type"] == "table"
    assert cust["comment"] == "People who buy things"
    cols = {c["name"]: c for c in cust["columns"]}
    assert list(cols) == ["id", "email", "full_name"] + (["created_at"] if engine == "postgresql" else [])
    assert cols["id"]["is_primary_key"] and not cols["id"]["nullable"]
    assert cols["email"]["nullable"] is False and cols["full_name"]["nullable"] is True
    assert cust["primary_key"] == ["id"] and orders["primary_key"] == ["id"]
    assert items["primary_key"] == ["order_id", "line"]  # composite, ordered
    types = {c["name"]: c["type"] for c in orders["columns"]}
    assert types["total"].startswith(("numeric(10,2)", "decimal(10,2)")) and types["status"].startswith("character varying(20)" if engine == "postgresql" else "varchar(20)")
    assert {c["name"]: c["default"] for c in orders["columns"]}["status"] is not None
    fk = orders["foreign_keys"][0]
    assert fk["columns"] == ["customer_id"] and fk["ref_table"] == "customers" and fk["ref_columns"] == ["id"]
    assert fk["on_delete"] == "CASCADE" and fk["on_update"] == "RESTRICT"
    assert items["foreign_keys"][0]["ref_table"] == "orders"
    idx = {i["name"]: i for i in orders["indexes"]}
    assert idx["orders_status_idx"]["columns"] == ["status", "customer_id"] and not idx["orders_status_idx"]["unique"]
    assert any(i["unique"] and i["columns"] == ["email"] for i in cust["indexes"])
    assert any(i["primary"] and i["columns"] == ["id"] for i in cust["indexes"])


async def test_postgres_snapshot(client, mail):
    h, cid = await _setup(client, mail, PG)
    r = await client.get(f"/connections/{cid}/schema", headers=h)
    assert r.status_code == 200, r.text
    snap = r.json()
    s = snap["schema"]
    assert s["engine"] == "postgresql" and s["database"] == "sqlassist_test" and "sqlassist_test" in s["databases"]
    names = {x["name"] for x in s["schemas"]}
    assert "shop_test" in names and "public" in names
    assert not names & {"pg_catalog", "information_schema"} and not any(n.startswith("pg_toast") for n in names)
    _check_shop(_tables(snap, "shop_test"), "postgresql")
    rels = [x for x in s["relationships"] if x["from_schema"] == "shop_test"]
    assert {(x["from_table"], x["to_table"]) for x in rels} == {("orders", "customers"), ("order_items", "orders")}
    assert "created_at" in {c["name"] for c in _tables(snap, "shop_test")["customers"]["columns"]}
    assert snap["content_hash"] and snap["captured_at"]
    # app tables are discoverable too (proves multi-schema + real catalog reads)
    assert "users" in _tables(snap, "public")


async def test_mysql_snapshot(client, mail):
    h, cid = await _setup(client, mail, MY)
    snap = (await client.get(f"/connections/{cid}/schema", headers=h)).json()
    s = snap["schema"]
    assert s["engine"] == "mysql" and s["database"] == "sampledb" and "sampledb" in s["databases"]
    assert [x["name"] for x in s["schemas"]] == ["sampledb"]
    _check_shop({k: v for k, v in _tables(snap, "sampledb").items() if k != "items"}, "mysql")
    assert {(x["from_table"], x["to_table"]) for x in s["relationships"]} == {("orders", "customers"), ("order_items", "orders")}


async def test_snapshot_is_cached_and_refresh_picks_up_changes(client, mail, monkeypatch):
    h, cid = await _setup(client, mail, PG)
    from app.gateways.external_db import introspect as mod
    calls = {"n": 0}
    real = mod.introspect

    async def counting(*a, **k):
        calls["n"] += 1
        return await real(*a, **k)
    monkeypatch.setattr("app.services.schema.introspector.introspect", counting)
    first = (await client.get(f"/connections/{cid}/schema", headers=h)).json()
    second = (await client.get(f"/connections/{cid}/schema", headers=h)).json()
    assert calls["n"] == 1 and first["content_hash"] == second["content_hash"]  # second read served from cache
    async with get_engine().begin() as c:
        await c.execute(text("alter table shop_test.customers add column phone text"))
    try:
        assert "phone" not in {c["name"] for c in _tables((await client.get(f"/connections/{cid}/schema", headers=h)).json(), "shop_test")["customers"]["columns"]}
        r = (await client.post(f"/connections/{cid}/schema/refresh", headers=h)).json()
        assert calls["n"] == 2 and r["content_hash"] != first["content_hash"]
        assert "phone" in {c["name"] for c in _tables(r, "shop_test")["customers"]["columns"]}
        async with get_engine().connect() as c:  # one row per connection (upsert), not one per refresh
            assert (await c.execute(text("select count(*) from schema_snapshots"))).scalar_one() == 1
    finally:
        async with get_engine().begin() as c:
            await c.execute(text("alter table shop_test.customers drop column phone"))


async def test_tenant_isolation_and_rbac(client, mail):
    h, cid = await _setup(client, mail, PG)
    await register_verified(client, mail, "other@example.com", "Other Org")
    other = await login_as(client, "other@example.com")
    assert (await client.get(f"/connections/{cid}/schema", headers=other)).status_code == 404
    assert (await client.post(f"/connections/{cid}/schema/refresh", headers=other)).status_code == 404
    await register_verified(client, mail, "viewer@example.com", "Viewer Org")
    await add_member("viewer@example.com", "owner@example.com", "viewer")
    viewer = await login_as(client, "viewer@example.com", "owner@example.com")
    assert (await client.get(f"/connections/{cid}/schema", headers=viewer)).status_code == 200  # viewers may browse schema
    assert (await client.get(f"/connections/{cid}/schema")).status_code == 401
    assert (await client.get(f"/connections/{uuid.uuid4()}/schema", headers=h)).status_code == 404


async def test_unreachable_database_returns_sanitized_502(client, mail):
    h, cid = await _setup(client, mail, PG)
    await client.patch(f"/connections/{cid}", headers=h, json={"password": "wrong-pass-xyz"})
    r = await client.get(f"/connections/{cid}/schema", headers=h)
    assert r.status_code == 502 and r.json()["error"]["code"] == "SCHEMA_UNAVAILABLE"
    assert r.json()["error"]["details"]["error_code"] == "AUTH_FAILED"
    assert "wrong-pass-xyz" not in r.text and "Traceback" not in r.text
    async with get_engine().connect() as c:  # failed refresh stores nothing and audits the failure
        assert (await c.execute(text("select count(*) from schema_snapshots"))).scalar_one() == 0
        assert (await c.execute(text("select count(*) from audit_logs where action='schema.refresh_failed'"))).scalar_one() == 1


async def test_deleting_connection_removes_snapshot(client, mail):
    h, cid = await _setup(client, mail, PG)
    await client.get(f"/connections/{cid}/schema", headers=h)
    await client.delete(f"/connections/{cid}", headers=h)
    async with get_engine().connect() as c:
        assert (await c.execute(text("select count(*) from schema_snapshots"))).scalar_one() == 0


async def test_snapshot_cannot_reference_another_orgs_connection(client, mail):
    """The composite FK makes cross-tenant snapshot rows impossible even for a buggy writer."""
    h, cid = await _setup(client, mail, PG)
    await register_verified(client, mail, "other@example.com", "Other Org")
    other = await login_as(client, "other@example.com")
    other_org = (await client.get("/auth/me", headers=other)).json()["active_organization_id"]
    with pytest.raises(Exception) as e:
        async with get_engine().begin() as c:
            await c.execute(text("insert into schema_snapshots(organization_id, connection_id, schema_json, content_hash) "
                                 "values (:o, :c, '{}', 'x')"), {"o": other_org, "c": cid})
    assert "fk_snapshot_connection_org" in str(e.value)
