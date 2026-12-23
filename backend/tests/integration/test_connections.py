"""External database connections: encryption, tenant isolation, SSRF, driver behaviour (real PostgreSQL + MySQL)."""
import types
import uuid

import aiomysql
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.core.crypto import decrypt_secret
from app.db.session import get_engine
from app.gateways.external_db.base import Target
from app.gateways.external_db.pool_manager import pool_manager
from tests.conftest import add_member, bearer, login_as, register_verified

PG = dict(engine="postgresql", host="127.0.0.1", port=55432, database_name="sqlassist_test", ssl_mode="disable")
PG_ADMIN = dict(PG, username="sqlassist", password="devpassword")
PG_RO = dict(PG, username="ro_user", password="ro_pass_123")
MY = dict(engine="mysql", host="127.0.0.1", port=53500, database_name="sampledb", ssl_mode="disable")
MY_ADMIN = dict(MY, username="root", password="rootpassword")
MY_RO = dict(MY, username="ro_user", password="ro_pass_123")


@pytest_asyncio.fixture(scope="session", autouse=True)
async def external_dbs(migrated_db):
    """Provision a read-only role in the (test) Postgres and a read-only user + table in MySQL."""
    async with get_engine().begin() as c:
        await c.execute(text("""do $$ begin
            if not exists (select from pg_roles where rolname='ro_user') then
              create role ro_user login password 'ro_pass_123'; end if; end $$"""))
        await c.execute(text("revoke all on schema public from ro_user"))
        await c.execute(text("grant connect on database sqlassist_test to ro_user"))
        await c.execute(text("grant usage on schema public to ro_user"))
        await c.execute(text("grant select on all tables in schema public to ro_user"))
    conn = await aiomysql.connect(host="127.0.0.1", port=53500, user="root", password="rootpassword", db="sampledb")
    async with conn.cursor() as cur:
        await cur.execute("create table if not exists items (id int primary key, name varchar(20))")
        await cur.execute("create user if not exists 'ro_user'@'%' identified by 'ro_pass_123'")
        await cur.execute("grant select on sampledb.* to 'ro_user'@'%'")
        await cur.execute("flush privileges")
    await conn.commit()
    conn.close()


@pytest_asyncio.fixture(autouse=True)
async def _close_pools():
    yield
    await pool_manager.close_all()


async def _admin(client, mail, email="owner@example.com", org="Acme"):
    await register_verified(client, mail, email, org)
    return await login_as(client, email)


def _create_body(cfg, name="main", **kw):
    return {**cfg, "name": name, **kw}


# ---------------- storage & secrecy ----------------
async def test_create_encrypts_password_and_never_returns_it(client, mail):
    h = await _admin(client, mail)
    r = await client.post("/connections", headers=h, json=_create_body(PG_ADMIN))
    assert r.status_code == 201, r.text
    body = r.json()
    assert "password" not in r.text.lower() and "devpassword" not in r.text and "encrypted" not in r.text
    assert body["status"] == "unknown" and body["allow_writes"] is False
    for path in ["/connections", f"/connections/{body['id']}"]:
        assert "devpassword" not in (await client.get(path, headers=h)).text
    async with get_engine().connect() as c:
        row = (await c.execute(text("select password_encrypted, organization_id from database_connections"))).one()
    assert row[0].startswith("v1.") and "devpassword" not in row[0]
    assert decrypt_secret(row[0], aad=f"{row[1]}:{body['id']}".encode()) == "devpassword"


async def test_audit_log_has_no_secrets(client, mail):
    h = await _admin(client, mail)
    cid = (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN))).json()["id"]
    await client.patch(f"/connections/{cid}", headers=h, json={"password": "another-secret-pw"})
    async with get_engine().connect() as c:
        rows = (await c.execute(text("select action, metadata::text from audit_logs where action like 'connection.%'"))).all()
    blob = " ".join(m for _, m in rows)
    assert {a for a, _ in rows} >= {"connection.create", "connection.update"}
    assert "devpassword" not in blob and "another-secret-pw" not in blob


async def test_update_rotates_password_keeps_when_omitted_and_evicts_pool(client, mail):
    h = await _admin(client, mail)
    cid = (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN))).json()["id"]
    async def ct():
        async with get_engine().connect() as c:
            return (await c.execute(text("select password_encrypted from database_connections"))).scalar_one()
    before = await ct()
    assert (await client.patch(f"/connections/{cid}", headers=h, json={"name": "renamed"})).json()["name"] == "renamed"
    assert await ct() == before  # untouched
    await client.patch(f"/connections/{cid}", headers=h, json={"password": "new-pass-1"})
    assert await ct() != before
    # a pool created for the old credentials is dropped on update
    from app.models.tenancy import DatabaseConnection  # noqa: F401
    import uuid as _u
    pool_manager._pools[_u.UUID(cid)] = ((), types.SimpleNamespace(close=_noop))
    await client.patch(f"/connections/{cid}", headers=h, json={"max_rows": 50})
    assert _u.UUID(cid) not in pool_manager._pools


async def _noop():
    return None


async def test_ciphertext_cannot_be_moved_between_connections(client, mail):
    h = await _admin(client, mail)
    a = (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN, "a"))).json()["id"]
    b = (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN, "b"))).json()["id"]
    async with get_engine().begin() as c:  # attacker with DB write access copies a's ciphertext into b
        await c.execute(text("update database_connections set password_encrypted=(select password_encrypted "
                             "from database_connections where id=:a) where id=:b"), {"a": a, "b": b})
    r = await client.post(f"/connections/{b}/test", headers=h)
    assert r.json()["ok"] is False and r.json()["error_code"] == "CREDENTIAL_ERROR"
    assert (await client.post(f"/connections/{a}/test", headers=h)).json()["ok"] is True


# ---------------- validation ----------------
@pytest.mark.parametrize("patch", [{"engine": "oracle"}, {"port": 0}, {"port": 70000}, {"host": "bad host"},
                                   {"host": "a;drop"}, {"ssl_mode": "none"}, {"name": ""}, {"max_rows": 0},
                                   {"timeout_seconds": 9999}])
async def test_validation_rejects_bad_input(client, mail, patch):
    h = await _admin(client, mail)
    r = await client.post("/connections", headers=h, json={**_create_body(PG_ADMIN), **patch})
    assert r.status_code == 422, patch


async def test_duplicate_name_conflict_and_per_org_uniqueness(client, mail):
    h = await _admin(client, mail)
    assert (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN))).status_code == 201
    assert (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN))).status_code == 409
    h2 = await _admin(client, mail, "o2@example.com", "Org Two")
    assert (await client.post("/connections", headers=h2, json=_create_body(PG_ADMIN))).status_code == 201  # same name, other tenant


async def test_workspace_must_belong_to_org(client, mail):
    h = await _admin(client, mail)
    r = await client.post("/connections", headers=h, json=_create_body(PG_ADMIN, workspace_id=str(uuid.uuid4())))
    assert r.status_code == 404


# ---------------- RBAC ----------------
async def test_rbac_matrix(client, mail):
    await _admin(client, mail)
    for email, role in [("viewer@example.com", "viewer"), ("dev@example.com", "developer"), ("dba@example.com", "db_admin")]:
        await register_verified(client, mail, email, f"{role} org")
        await add_member(email, "owner@example.com", role)
    owner = await login_as(client, "owner@example.com")
    cid = (await client.post("/connections", headers=owner, json=_create_body(PG_ADMIN))).json()["id"]
    viewer = await login_as(client, "viewer@example.com", "owner@example.com")
    dev = await login_as(client, "dev@example.com", "owner@example.com")
    dba = await login_as(client, "dba@example.com", "owner@example.com")
    for h in (viewer, dev):  # read-only roles can list/get but not mutate or test unsaved credentials
        assert (await client.get("/connections", headers=h)).status_code == 200
        assert (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN, "x"))).status_code == 403
        assert (await client.post("/connections/test", headers=h, json=PG_ADMIN)).status_code == 403
        assert (await client.patch(f"/connections/{cid}", headers=h, json={"name": "z"})).status_code == 403
        assert (await client.delete(f"/connections/{cid}", headers=h)).status_code == 403
    assert (await client.post("/connections", headers=dba, json=_create_body(PG_ADMIN, "by-dba"))).status_code == 201
    assert (await client.delete(f"/connections/{cid}", headers=dba)).status_code == 204
    assert (await client.get("/connections")).status_code == 401


# ---------------- tenant isolation ----------------
async def test_tenant_isolation(client, mail):
    a = await _admin(client, mail, "a@example.com", "Org A")
    b = await _admin(client, mail, "b@example.com", "Org B")
    cid = (await client.post("/connections", headers=a, json=_create_body(PG_ADMIN))).json()["id"]
    assert (await client.get("/connections", headers=b)).json() == []
    for method, path, kw in [("get", f"/connections/{cid}", {}), ("patch", f"/connections/{cid}", {"json": {"name": "pwn"}}),
                             ("delete", f"/connections/{cid}", {}), ("post", f"/connections/{cid}/test", {}),
                             ("get", f"/connections/{cid}/health", {})]:
        r = await getattr(client, method)(path, headers=b, **kw)
        assert r.status_code == 404, (method, path, r.status_code)
    assert (await client.get(f"/connections/{cid}", headers=a)).json()["name"] == "main"  # untouched
    assert (await client.get(f"/connections/{uuid.uuid4()}", headers=a)).status_code == 404


# ---------------- connectivity: PostgreSQL ----------------
async def test_unsaved_test_postgres_admin_warns_ro_clean(client, mail):
    h = await _admin(client, mail)
    admin = (await client.post("/connections/test", headers=h, json=PG_ADMIN)).json()
    assert admin["ok"] and admin["latency_ms"] is not None and admin["server_version"].startswith("16")
    assert admin["warnings"] and "read-only" in admin["warnings"][0]
    ro = (await client.post("/connections/test", headers=h, json=PG_RO)).json()
    assert ro["ok"] and ro["warnings"] == []


async def test_postgres_error_classification_and_no_leaks(client, mail):
    h = await _admin(client, mail)
    bad_pw = (await client.post("/connections/test", headers=h, json={**PG_ADMIN, "password": "nope-nope"})).json()
    assert bad_pw["ok"] is False and bad_pw["error_code"] == "AUTH_FAILED"
    no_db = (await client.post("/connections/test", headers=h, json={**PG_ADMIN, "database_name": "does_not_exist"})).json()
    assert no_db["error_code"] == "DATABASE_NOT_FOUND"
    dead = (await client.post("/connections/test", headers=h, json={**PG_ADMIN, "port": 1})).json()
    assert dead["error_code"] == "HOST_UNREACHABLE"
    for r in (bad_pw, no_db, dead):
        assert "nope-nope" not in str(r) and "devpassword" not in str(r) and "Traceback" not in str(r)


async def test_saved_test_records_health(client, mail):
    h = await _admin(client, mail)
    cid = (await client.post("/connections", headers=h, json=_create_body(PG_RO))).json()["id"]
    assert (await client.post(f"/connections/{cid}/test", headers=h)).json()["ok"] is True
    conn = (await client.get(f"/connections/{cid}", headers=h)).json()
    assert conn["status"] == "healthy" and conn["last_checked_at"]
    await client.patch(f"/connections/{cid}", headers=h, json={"password": "wrong-wrong"})
    assert (await client.post(f"/connections/{cid}/test", headers=h)).json()["error_code"] == "AUTH_FAILED"
    assert (await client.get(f"/connections/{cid}", headers=h)).json()["status"] == "unhealthy"
    checks = (await client.get(f"/connections/{cid}/health", headers=h)).json()
    assert [c["ok"] for c in checks] == [False, True]  # newest first


# ---------------- connectivity: MySQL ----------------
async def test_unsaved_test_mysql(client, mail):
    h = await _admin(client, mail)
    admin = (await client.post("/connections/test", headers=h, json=MY_ADMIN)).json()
    assert admin["ok"] and admin["server_version"].startswith("8.4") and admin["warnings"]
    ro = (await client.post("/connections/test", headers=h, json=MY_RO)).json()
    assert ro["ok"] and ro["warnings"] == []
    bad = (await client.post("/connections/test", headers=h, json={**MY_RO, "password": "wrong"})).json()
    assert bad["error_code"] == "AUTH_FAILED" and "wrong" not in str(bad)
    nodb = (await client.post("/connections/test", headers=h, json={**MY_ADMIN, "database_name": "nope"})).json()
    assert nodb["error_code"] == "DATABASE_NOT_FOUND"
    assert (await client.post("/connections/test", headers=h, json={**MY_ADMIN, "port": 1})).json()["error_code"] == "HOST_UNREACHABLE"


async def test_saved_mysql_connection_roundtrip(client, mail):
    h = await _admin(client, mail)
    cid = (await client.post("/connections", headers=h, json=_create_body(MY_RO, "mysql-ro"))).json()["id"]
    assert (await client.post(f"/connections/{cid}/test", headers=h)).json()["ok"] is True
    assert (await client.delete(f"/connections/{cid}", headers=h)).status_code == 204
    assert (await client.get(f"/connections/{cid}", headers=h)).status_code == 404


# ---------------- SSRF ----------------
@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "10.0.0.5", "192.168.1.1", "localhost", "[::1]".strip("[]")])
async def test_ssrf_blocked_in_production_mode(client, mail, monkeypatch, host):
    h = await _admin(client, mail)
    monkeypatch.setattr("app.core.net.get_settings", lambda: types.SimpleNamespace(allow_private_db_hosts=False))
    body = {**PG_ADMIN, "host": host}
    for path, payload in [("/connections/test", body), ("/connections", {**body, "name": "n"})]:
        r = await client.post(path, headers=h, json=payload)
        assert r.status_code == 400 and r.json()["error"]["code"] == "HOST_NOT_ALLOWED", (path, host)
    assert (await client.get("/connections", headers=h)).json() == []


async def test_ssrf_checked_again_on_update_and_saved_test(client, mail, monkeypatch):
    h = await _admin(client, mail)
    cid = (await client.post("/connections", headers=h, json=_create_body(PG_ADMIN))).json()["id"]
    monkeypatch.setattr("app.core.net.get_settings", lambda: types.SimpleNamespace(allow_private_db_hosts=False))
    assert (await client.patch(f"/connections/{cid}", headers=h, json={"host": "169.254.169.254"})).status_code == 400
    assert (await client.post(f"/connections/{cid}/test", headers=h)).status_code == 400  # stored host is internal now


# ---------------- pooling & read-only sessions ----------------
async def test_pool_is_cached_and_postgres_session_is_read_only(client, mail):
    t = Target(**{k: PG_ADMIN[v] for k, v in [("engine", "engine"), ("host", "host"), ("port", "port"), ("username", "username"),
                                              ("password", "password"), ("ssl_mode", "ssl_mode")]},
               database=PG_ADMIN["database_name"], timeout_seconds=5)
    cid = uuid.uuid4()
    p1, p2 = await pool_manager.get(cid, t), await pool_manager.get(cid, t)
    assert p1 is p2 and pool_manager.size() == 1
    async with p1.acquire() as c:
        assert await c.fetchval("show default_transaction_read_only") == "on"
        with pytest.raises(Exception) as e:
            await c.execute("create table pwn(id int)")
        assert "read-only" in str(e.value)
    p3 = await pool_manager.get(cid, Target(**{**t.__dict__, "password": "changed"}))  # new credentials => new pool
    assert p3 is not p1
    await pool_manager.evict(cid)
    assert pool_manager.size() == 0


async def test_mysql_pool_blocks_dml(client, mail):
    t = Target(engine="mysql", host="127.0.0.1", port=53500, database="sampledb", username="root", password="rootpassword",
               ssl_mode="disable", timeout_seconds=5)
    pool = await pool_manager.get(uuid.uuid4(), t)
    async with pool.acquire() as c:
        async with c.cursor() as cur:
            await cur.execute("select count(*) from items")
            with pytest.raises(Exception) as e:
                await cur.execute("insert into items values (1, 'x')")
            assert "read" in str(e.value).lower()
