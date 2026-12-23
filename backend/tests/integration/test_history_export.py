"""Query history + CSV export against real databases."""
import json

import pytest
from sqlalchemy import text

from app.db.session import get_engine
from tests.conftest import add_member, login_as, register_verified
from tests.integration.test_query import PG, _close_pools, data, run  # noqa: F401  (fixtures: sample data + pool cleanup)

OWNER = "owner@example.com"


async def boot(client, mail, **extra):
    await register_verified(client, mail, OWNER, "Acme")
    h = await login_as(client, OWNER)
    cid = (await client.post("/connections", headers=h, json={**PG, "name": "Main", **extra})).json()["id"]
    return h, cid


async def member(client, mail, email, role):
    await register_verified(client, mail, email, email.split("@")[0] + "-org")
    await add_member(email, OWNER, role)
    return await login_as(client, email, OWNER)


async def hist(client, h, **params):
    r = await client.get("/query-history", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def test_every_outcome_is_recorded_without_result_data(client, mail):
    h, cid = await boot(client, mail, timeout_seconds=1)
    await run(client, h, cid, "select id from q_test.items where id < 4")
    await run(client, h, cid, "select nope from q_test.items")
    await run(client, h, cid, "delete from q_test.items")
    await run(client, h, cid, "select count(*) from generate_series(1, 5000000000)")
    items = (await hist(client, h))["items"]
    by_status = {i["status"]: i for i in items}
    assert set(by_status) == {"success", "error", "blocked", "timeout"} and len(items) == 4
    ok = by_status["success"]
    assert ok["row_count"] == 3 and ok["duration_ms"] >= 0 and ok["sql_text"] == "select id from q_test.items where id < 4"
    assert ok["connection_name"] == "Main" and ok["source"] == "manual" and ok["error_code"] is None
    assert by_status["error"]["error_code"] == "42703"  # PostgreSQL SQLSTATE: undefined_column
    assert by_status["blocked"]["error_code"] == "NOT_READ_ONLY"
    assert by_status["timeout"]["error_code"] == "QUERY_TIMEOUT"
    assert [i["status"] for i in items] == ["timeout", "blocked", "error", "success"]  # newest first
    async with get_engine().connect() as c:  # the table has no column that could hold results
        cols = {r[0] for r in await c.execute(text("select column_name from information_schema.columns where table_name='query_history'"))}
    assert not cols & {"result", "rows", "data", "result_json"}


async def test_ai_source_and_question_are_stored(client, mail):
    h, cid = await boot(client, mail)
    r = await client.post(f"/connections/{cid}/query/execute", headers=h, json={"sql": "select 1 as one", "source": "ai", "question": "give me one"})
    assert r.status_code == 200
    (item,) = (await hist(client, h))["items"]
    assert item["source"] == "ai" and item["question"] == "give me one"
    assert (await client.post(f"/connections/{cid}/query/execute", headers=h, json={"sql": "select 1", "source": "bogus"})).status_code == 422


async def test_filters_search_and_pagination(client, mail):
    h, cid = await boot(client, mail)
    for i in range(5):
        await run(client, h, cid, f"select {i} as n_{i}")
    await run(client, h, cid, "select 'a%b_c' as weird")
    await run(client, h, cid, "select nope")
    p = await hist(client, h, limit=2)
    assert p["total"] == 7 and len(p["items"]) == 2 and p["limit"] == 2 and p["offset"] == 0
    p2 = await hist(client, h, limit=2, offset=2)
    assert not {i["id"] for i in p["items"]} & {i["id"] for i in p2["items"]}
    assert (await hist(client, h, status="error"))["total"] == 1 and (await hist(client, h, status="success"))["total"] == 6
    assert (await hist(client, h, q="n_3"))["total"] == 1
    assert (await hist(client, h, q="a%b_c"))["total"] == 1  # % and _ are literal, not wildcards
    assert (await hist(client, h, q="%"))["total"] == 1
    assert (await hist(client, h, q="N_3"))["total"] == 1  # case-insensitive
    assert (await hist(client, h, source="ai"))["total"] == 0
    assert (await hist(client, h, connection_id=cid))["total"] == 7
    assert (await client.get("/query-history", headers=h, params={"status": "weird"})).status_code == 422
    assert (await client.get("/query-history", headers=h, params={"limit": 1000})).status_code == 422


async def test_users_see_only_their_own_history_admins_can_see_all(client, mail):
    h, cid = await boot(client, mail)
    ah = await member(client, mail, "analyst@example.com", "analyst")
    dh = await member(client, mail, "dbadmin@example.com", "db_admin")
    await run(client, h, cid, "select 1 as owner_query")
    await run(client, ah, cid, "select 2 as analyst_query")
    assert [i["sql_text"] for i in (await hist(client, ah))["items"]] == ["select 2 as analyst_query"]
    assert (await client.get("/query-history", headers=ah, params={"scope": "all"})).status_code == 403
    everything = (await hist(client, dh, scope="all"))["items"]
    assert {i["sql_text"] for i in everything} == {"select 1 as owner_query", "select 2 as analyst_query"}
    assert {i["user_email"] for i in everything} == {OWNER, "analyst@example.com"} and all(i["user_name"] for i in everything)
    assert (await hist(client, dh))["total"] == 0  # "mine" stays mine even for admins
    # get / delete
    hid = (await hist(client, h))["items"][0]["id"]
    assert (await client.get(f"/query-history/{hid}", headers=ah)).status_code == 404  # not yours
    assert (await client.get(f"/query-history/{hid}", headers=dh)).status_code == 200  # admin may read
    assert (await client.delete(f"/query-history/{hid}", headers=dh)).status_code == 404  # but nobody deletes others' entries
    assert (await client.delete(f"/query-history/{hid}", headers=h)).status_code == 204
    assert (await client.get(f"/query-history/{hid}", headers=h)).status_code == 404
    assert (await client.get("/query-history/not-a-uuid", headers=h)).status_code == 422


async def test_history_is_tenant_isolated_and_authenticated(client, mail):
    h, cid = await boot(client, mail)
    await run(client, h, cid, "select 1")
    await register_verified(client, mail, "mallory@example.com", "Evil")
    mh = await login_as(client, "mallory@example.com")
    assert (await hist(client, mh))["total"] == 0 and (await hist(client, mh, connection_id=cid))["total"] == 0
    hid = (await hist(client, h))["items"][0]["id"]
    assert (await client.get(f"/query-history/{hid}", headers=mh)).status_code == 404
    assert (await client.get("/query-history")).status_code == 401
    vh = await member(client, mail, "viewer@example.com", "viewer")
    assert (await hist(client, vh))["total"] == 0  # viewers may use history (own), they just have none


async def test_dashboard_and_export_runs_are_not_in_history(client, mail):
    h, cid = await boot(client, mail)
    r = await client.post(f"/connections/{cid}/query/export", headers=h, json={"sql": "select 1 as one"})
    assert r.status_code == 200
    assert (await hist(client, h))["total"] == 0


# ---------------- export ----------------
async def export(client, h, cid, sql):
    return await client.post(f"/connections/{cid}/query/export", headers=h, json={"sql": sql})


async def test_csv_export_content_and_headers(client, mail):
    h, cid = await boot(client, mail)
    r = await export(client, h, cid, "select id, name, price from q_test.items where id <= 2 order by id")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="query-results.csv"' == r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
    assert r.headers["x-row-count"] == "2" and r.headers["x-truncated"] == "false"
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert r.content.decode("utf-8-sig") == "id,name,price\r\n1,item 1,1.10\r\n2,item 2,2.20\r\n"


async def test_csv_export_neutralizes_formulas_and_handles_nulls_and_unicode(client, mail):
    h, cid = await boot(client, mail)
    r = await export(client, h, cid, "select '=1+1' as f, '@x' as at, '-5' as num, null as nul, 'héllo, \"w\"' as q")
    lines = r.content.decode("utf-8-sig").split("\r\n")
    assert lines[0] == "f,at,num,nul,q" and lines[1] == "'=1+1,'@x,-5,,\"héllo, \"\"w\"\"\""


async def test_csv_export_is_capped_and_says_so(client, mail):
    h, cid = await boot(client, mail, max_rows=10)
    r = await export(client, h, cid, "select id from q_test.items order by id")
    assert r.headers["x-truncated"] == "true" and r.headers["x-row-count"] == "10"
    assert len(r.content.decode("utf-8-sig").strip().split("\r\n")) == 11


async def test_export_goes_through_the_same_gate_and_permissions(client, mail):
    h, cid = await boot(client, mail)
    for sql in ("delete from q_test.items", "select pg_sleep(1)", "select 1; select 2"):
        r = await export(client, h, cid, sql)
        assert r.status_code == 422 and r.json()["error"]["code"] == "QUERY_REJECTED", sql
    assert (await client.post(f"/connections/{cid}/query/export", json={"sql": "select 1"})).status_code == 401
    vh = await member(client, mail, "viewer@example.com", "viewer")
    assert (await export(client, vh, cid, "select 1")).status_code == 403
    await register_verified(client, mail, "mallory@example.com", "Evil")
    mh = await login_as(client, "mallory@example.com")
    assert (await export(client, mh, cid, "select 1")).status_code == 404
    async with get_engine().connect() as c:
        acts = [r[0] for r in await c.execute(text("select action from audit_logs where action like 'query.%' order by created_at"))]
    assert "query.export" not in acts[:3]  # nothing was exported by the rejected calls
    r = await export(client, h, cid, "select 1")
    async with get_engine().connect() as c:
        n = (await c.execute(text("select count(*) from audit_logs where action='query.export'"))).scalar_one()
    assert r.status_code == 200 and n == 1
