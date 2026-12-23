"""Saved queries (folders, visibility, sharing) and dashboards (widgets, data) against real PostgreSQL."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import get_engine
from tests.conftest import add_member, login_as, register_verified
from tests.integration.test_query import PG, _close_pools, data, run  # noqa: F401

OWNER = "owner@example.com"
SQL = "select id, name from q_test.items where id <= 5 order by id"


async def boot(client, mail):
    await register_verified(client, mail, OWNER, "Acme")
    h = await login_as(client, OWNER)
    cid = (await client.post("/connections", headers=h, json={**PG, "name": "Main"})).json()["id"]
    return h, cid


async def member(client, mail, email, role):
    await register_verified(client, mail, email, email.split("@")[0] + "-org")
    await add_member(email, OWNER, role)
    return await login_as(client, email, OWNER)


async def user_id(email):
    async with get_engine().connect() as c:
        return str((await c.execute(text("select id from users where email=:e"), {"e": email})).scalar_one())


async def save(client, h, cid, **kw):
    body = {"title": "Items", "sql": SQL, "connection_id": cid, **kw}
    r = await client.post("/saved-queries", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def ids(client, h, **params):
    r = await client.get("/saved-queries", headers=h, params=params)
    assert r.status_code == 200, r.text
    return {q["title"] for q in r.json()}


# ---------------- saved queries ----------------
async def test_create_get_update_delete(client, mail):
    h, cid = await boot(client, mail)
    q = await save(client, h, cid, title="  Top items ", description="d", tags=["Sales", " sales ", "Q1"])
    assert q["title"] == "Top items" and q["tags"] == ["sales", "q1"] and q["visibility"] == "private" and q["is_owner"] and q["can_edit"]
    assert q["sql"] == SQL and q["author_name"] == "Alice" and q["folder_id"] is None
    got = (await client.get(f"/saved-queries/{q['id']}", headers=h)).json()
    assert got == q
    r = await client.patch(f"/saved-queries/{q['id']}", headers=h, json={"title": "Renamed", "sql": "select 1 as one", "tags": ["x"]})
    assert r.status_code == 200 and r.json()["title"] == "Renamed" and r.json()["sql"] == "select 1 as one" and r.json()["tags"] == ["x"]
    assert r.json()["updated_at"] >= q["updated_at"]
    assert (await client.delete(f"/saved-queries/{q['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/saved-queries/{q['id']}", headers=h)).status_code == 404


async def test_only_read_only_sql_can_be_saved(client, mail):
    h, cid = await boot(client, mail)
    for sql in ("delete from q_test.items", "select pg_sleep(1)", "select 1; select 2", "garbage ("):
        r = await client.post("/saved-queries", headers=h, json={"title": "x", "sql": sql, "connection_id": cid})
        assert r.status_code == 422 and r.json()["error"]["code"] == "QUERY_REJECTED", sql
    q = await save(client, h, cid)
    r = await client.patch(f"/saved-queries/{q['id']}", headers=h, json={"sql": "drop table q_test.items"})
    assert r.status_code == 422
    assert (await client.get(f"/saved-queries/{q['id']}", headers=h)).json()["sql"] == SQL  # unchanged


async def test_input_validation(client, mail):
    h, cid = await boot(client, mail)
    base = {"title": "x", "sql": "select 1", "connection_id": cid}
    for bad in ({"title": ""}, {"title": "   "}, {"title": "x" * 201}, {"tags": ["t"] * 11}, {"tags": ["x" * 41]}, {"visibility": "public"},
                {"sql": ""}, {"connection_id": "nope"}):
        assert (await client.post("/saved-queries", headers=h, json={**base, **bad})).status_code == 422, bad
    assert (await client.post("/saved-queries", headers=h, json={**base, "connection_id": "00000000-0000-0000-0000-000000000000"})).status_code == 404


async def test_visibility_private_org_and_shared(client, mail):
    h, cid = await boot(client, mail)
    an = await member(client, mail, "analyst@example.com", "analyst")
    vw = await member(client, mail, "viewer@example.com", "viewer")
    priv = await save(client, h, cid, title="priv")
    org = await save(client, h, cid, title="org", visibility="org")
    shr = await save(client, h, cid, title="shr", visibility="shared")
    # private: invisible to others (404, not 403: existence is not revealed)
    assert (await client.get(f"/saved-queries/{priv['id']}", headers=an)).status_code == 404
    assert await ids(client, an) == {"org"} and await ids(client, vw) == {"org"} and await ids(client, h) == {"priv", "org", "shr"}
    # org: everyone reads, nobody but the author edits/deletes/shares
    got = (await client.get(f"/saved-queries/{org['id']}", headers=vw)).json()
    assert got["is_owner"] is False and got["can_edit"] is False and got["author_name"] == "Alice"
    assert (await client.patch(f"/saved-queries/{org['id']}", headers=an, json={"title": "hax"})).status_code == 403
    assert (await client.delete(f"/saved-queries/{org['id']}", headers=an)).status_code == 403
    assert (await client.put(f"/saved-queries/{org['id']}/shares", headers=an, json={"shares": []})).status_code == 403
    # viewers can read but never write
    assert (await client.post("/saved-queries", headers=vw, json={"title": "x", "sql": "select 1", "connection_id": cid})).status_code == 403
    assert (await client.patch(f"/saved-queries/{org['id']}", headers=vw, json={"title": "x"})).status_code == 403
    # shared with nobody -> only the author
    assert (await client.get(f"/saved-queries/{shr['id']}", headers=an)).status_code == 404
    an_id, vw_id = await user_id("analyst@example.com"), await user_id("viewer@example.com")
    r = await client.put(f"/saved-queries/{shr['id']}/shares", headers=h, json={"shares": [{"user_id": an_id, "can_edit": True}, {"user_id": vw_id}]})
    assert r.status_code == 200 and {s["user_email"]: s["can_edit"] for s in r.json()} == {"analyst@example.com": True, "viewer@example.com": False}
    assert await ids(client, an) == {"org", "shr"} and await ids(client, vw) == {"org", "shr"}
    # can_edit share: may edit content, may NOT change visibility/folder/connection, delete or re-share
    r = await client.patch(f"/saved-queries/{shr['id']}", headers=an, json={"title": "edited by analyst", "sql": "select 2 as two"})
    assert r.status_code == 200 and r.json()["can_edit"] is True and r.json()["is_owner"] is False
    assert (await client.patch(f"/saved-queries/{shr['id']}", headers=an, json={"visibility": "org"})).status_code == 403
    assert (await client.patch(f"/saved-queries/{shr['id']}", headers=an, json={"move_to_root": True})).status_code == 403
    assert (await client.delete(f"/saved-queries/{shr['id']}", headers=an)).status_code == 403
    assert (await client.get(f"/saved-queries/{shr['id']}/shares", headers=an)).status_code == 403
    # read-only share
    assert (await client.patch(f"/saved-queries/{shr['id']}", headers=vw, json={"title": "x"})).status_code == 403
    # a share is inert once the query goes back to private
    await client.patch(f"/saved-queries/{shr['id']}", headers=h, json={"visibility": "private"})
    assert (await client.get(f"/saved-queries/{shr['id']}", headers=an)).status_code == 404


async def test_sharing_rules(client, mail):
    h, cid = await boot(client, mail)
    await member(client, mail, "analyst@example.com", "analyst")
    await register_verified(client, mail, "outsider@example.com", "Outsider")
    q = await save(client, h, cid)
    an_id = await user_id("analyst@example.com")
    out_id = await user_id("outsider@example.com")
    r = await client.put(f"/saved-queries/{q['id']}/shares", headers=h, json={"shares": [{"user_id": out_id}]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_INPUT"  # not in this organization
    r = await client.put(f"/saved-queries/{q['id']}/shares", headers=h, json={"shares": [{"user_id": an_id}, {"user_id": await user_id(OWNER)}]})
    assert [s["user_email"] for s in r.json()] == ["analyst@example.com"]  # sharing with yourself is ignored
    assert (await client.get(f"/saved-queries/{q['id']}", headers=h)).json()["visibility"] == "shared"  # auto-upgraded from private
    r = await client.put(f"/saved-queries/{q['id']}/shares", headers=h, json={"shares": []})
    assert r.json() == []


async def test_filters_search_tags_and_scope(client, mail):
    h, cid = await boot(client, mail)
    an = await member(client, mail, "analyst@example.com", "analyst")
    f = (await client.post("/saved-queries/folders", headers=h, json={"name": "Finance"})).json()
    await save(client, h, cid, title="Revenue by month", tags=["finance"], folder_id=f["id"], description="monthly revenue")
    await save(client, h, cid, title="Churn", tags=["product"])
    await save(client, an, cid, title="Analyst own", visibility="org", tags=["finance"])
    assert await ids(client, h, q="revenue") == {"Revenue by month"} and await ids(client, h, q="REVENUE") == {"Revenue by month"}
    assert await ids(client, h, q="monthly") == {"Revenue by month"}  # description
    assert await ids(client, h, q="items") == {"Revenue by month", "Churn", "Analyst own"}  # SQL text
    assert await ids(client, h, q="%") == set() and await ids(client, h, q="q_tes_") == set()  # % and _ are literal, not wildcards
    assert len(await ids(client, h, q="q_test")) == 3
    assert await ids(client, h, tag="finance") == {"Revenue by month", "Analyst own"} and await ids(client, h, tag="FINANCE") == {"Revenue by month", "Analyst own"}
    assert await ids(client, h, folder_id=f["id"]) == {"Revenue by month"} and await ids(client, h, root_only="true") == {"Churn", "Analyst own"}
    assert await ids(client, h, scope="mine") == {"Revenue by month", "Churn"}
    assert await ids(client, h, connection_id=cid) == {"Revenue by month", "Churn", "Analyst own"}


async def test_folders(client, mail):
    h, cid = await boot(client, mail)
    an = await member(client, mail, "analyst@example.com", "analyst")
    a = (await client.post("/saved-queries/folders", headers=h, json={"name": "A"})).json()
    b = (await client.post("/saved-queries/folders", headers=h, json={"name": "B", "parent_id": a["id"]})).json()
    assert b["parent_id"] == a["id"] and {f["name"] for f in (await client.get("/saved-queries/folders", headers=an)).json()} == {"A", "B"}
    # cycles and bad parents
    assert (await client.patch(f"/saved-queries/folders/{a['id']}", headers=h, json={"parent_id": b["id"]})).status_code == 422
    assert (await client.patch(f"/saved-queries/folders/{a['id']}", headers=h, json={"parent_id": a["id"]})).status_code == 422
    assert (await client.post("/saved-queries/folders", headers=h, json={"name": "X", "parent_id": "00000000-0000-0000-0000-000000000000"})).status_code == 404
    # only the creator changes a folder
    assert (await client.patch(f"/saved-queries/folders/{a['id']}", headers=an, json={"name": "hax"})).status_code == 403
    assert (await client.delete(f"/saved-queries/folders/{a['id']}", headers=an)).status_code == 403
    r = await client.patch(f"/saved-queries/folders/{b['id']}", headers=h, json={"name": "B2", "move_to_root": True})
    assert r.json()["name"] == "B2" and r.json()["parent_id"] is None
    await client.patch(f"/saved-queries/folders/{b['id']}", headers=h, json={"parent_id": a["id"]})
    # folder with children cannot be deleted; deleting a folder keeps its queries
    assert (await client.delete(f"/saved-queries/folders/{a['id']}", headers=h)).status_code == 409
    q = await save(client, h, cid, folder_id=b["id"])
    assert (await client.delete(f"/saved-queries/folders/{b['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/saved-queries/{q['id']}", headers=h)).json()["folder_id"] is None
    assert (await client.delete(f"/saved-queries/folders/{a['id']}", headers=h)).status_code == 204
    # moving a query between folders and back to root
    f = (await client.post("/saved-queries/folders", headers=h, json={"name": "F"})).json()
    r = await client.patch(f"/saved-queries/{q['id']}", headers=h, json={"folder_id": f["id"]})
    assert r.json()["folder_id"] == f["id"]
    assert (await client.patch(f"/saved-queries/{q['id']}", headers=h, json={"move_to_root": True})).json()["folder_id"] is None


async def test_saved_queries_are_tenant_isolated(client, mail):
    h, cid = await boot(client, mail)
    q = await save(client, h, cid, visibility="org")
    f = (await client.post("/saved-queries/folders", headers=h, json={"name": "F"})).json()
    await register_verified(client, mail, "mallory@example.com", "Evil")
    mh = await login_as(client, "mallory@example.com")
    assert await ids(client, mh) == set() and (await client.get("/saved-queries/folders", headers=mh)).json() == []
    assert (await client.get(f"/saved-queries/{q['id']}", headers=mh)).status_code == 404
    assert (await client.patch(f"/saved-queries/{q['id']}", headers=mh, json={"title": "x"})).status_code == 404
    assert (await client.delete(f"/saved-queries/{q['id']}", headers=mh)).status_code == 404
    assert (await client.patch(f"/saved-queries/folders/{f['id']}", headers=mh, json={"name": "x"})).status_code == 404
    assert (await client.post("/saved-queries", headers=mh, json={"title": "x", "sql": "select 1", "connection_id": cid})).status_code == 404
    mcid = (await client.post("/connections", headers=mh, json={**PG, "name": "Theirs"})).json()["id"]
    assert (await client.post("/saved-queries", headers=mh, json={"title": "x", "sql": "select 1", "connection_id": mcid, "folder_id": f["id"]})).status_code == 404
    assert (await client.get("/saved-queries")).status_code == 401


async def test_database_refuses_cross_tenant_references(client, mail):
    h, cid = await boot(client, mail)
    f = (await client.post("/saved-queries/folders", headers=h, json={"name": "F"})).json()
    await register_verified(client, mail, "mallory@example.com", "Evil")
    async with get_engine().connect() as c:
        evil_org = (await c.execute(text("select o.id from organizations o join users u on u.id=o.owner_id where u.email='mallory@example.com'"))).scalar_one()
        evil_user = (await c.execute(text("select id from users where email='mallory@example.com'"))).scalar_one()
    for folder, conn in ((f["id"], None), (None, cid)):  # a row of org B pointing at org A's folder / connection
        with pytest.raises(IntegrityError):
            async with get_engine().begin() as c:
                await c.execute(text("""insert into saved_queries(organization_id, author_id, connection_id, folder_id, title, sql_text)
                    values (:o, :u, coalesce(:c, (select id from database_connections limit 1)), :f, 't', 'select 1')"""),
                                {"o": evil_org, "u": evil_user, "c": conn, "f": folder})


# ---------------- dashboards ----------------
async def dash(client, h, name="Sales"):
    r = await client.post("/dashboards", headers=h, json={"name": name, "description": "d"})
    assert r.status_code == 201, r.text
    return r.json()


async def widget(client, h, did, qid, **kw):
    r = await client.post(f"/dashboards/{did}/widgets", headers=h, json={"saved_query_id": qid, "title": "W", "chart_type": "bar",
                                                                          "chart_config": {"x": "name", "y": ["id"]}, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def test_dashboard_crud_and_ownership(client, mail):
    h, cid = await boot(client, mail)
    an = await member(client, mail, "analyst@example.com", "analyst")
    vw = await member(client, mail, "viewer@example.com", "viewer")
    d = await dash(client, h)
    assert d["is_owner"] and d["widgets"] == [] and d["owner_name"] == "Alice"
    assert (await client.post("/dashboards", headers=h, json={"name": "Sales"})).status_code == 409
    assert (await client.post("/dashboards", headers=h, json={"name": ""})).status_code == 422
    assert (await client.post("/dashboards", headers=vw, json={"name": "V"})).status_code == 403
    # org-visible: everyone with dashboard:read sees it, only the owner changes it
    for who in (an, vw):
        assert [x["name"] for x in (await client.get("/dashboards", headers=who)).json()] == ["Sales"]
        got = (await client.get(f"/dashboards/{d['id']}", headers=who)).json()
        assert got["is_owner"] is False
    assert (await client.patch(f"/dashboards/{d['id']}", headers=an, json={"name": "hax"})).status_code == 403
    assert (await client.delete(f"/dashboards/{d['id']}", headers=an)).status_code == 403
    r = await client.patch(f"/dashboards/{d['id']}", headers=h, json={"name": "Revenue", "description": "new"})
    assert r.json()["name"] == "Revenue" and r.json()["description"] == "new"
    await dash(client, an, "Other")
    assert (await client.patch(f"/dashboards/{d['id']}", headers=h, json={"name": "Other"})).status_code == 409
    assert (await client.delete(f"/dashboards/{d['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/dashboards/{d['id']}", headers=h)).status_code == 404


async def test_widgets_and_chart_config_validation(client, mail):
    h, cid = await boot(client, mail)
    an = await member(client, mail, "analyst@example.com", "analyst")
    d = await dash(client, h)
    q = await save(client, h, cid)
    w = await widget(client, h, d["id"], q["id"], title="Items", chart_type="line")
    assert w["chart_type"] == "line" and w["chart_config"] == {"x": "name", "y": ["id"], "stacked": False} and w["saved_query_title"] == "Items"
    assert w["connection_id"] == cid and w["position"] == 0
    assert (await widget(client, h, d["id"], q["id"]))["position"] == 1
    url = f"/dashboards/{d['id']}/widgets"
    for bad in ({"chart_type": "radar"}, {"chart_config": {"y": list("abcdefg")}}, {"chart_config": {"x": "a", "evil": 1}}, {"title": ""}):
        r = await client.post(url, headers=h, json={"saved_query_id": q["id"], "title": "W", "chart_type": "bar", **bad})
        assert r.status_code == 422, bad
    assert (await client.post(url, headers=an, json={"saved_query_id": q["id"], "title": "W", "chart_type": "bar"})).status_code == 403  # not the owner
    # update / reorder / delete
    r = await client.patch(f"{url}/{w['id']}", headers=h, json={"title": "Renamed", "chart_type": "pie", "position": 5, "chart_config": {"x": "a", "y": ["b"], "stacked": True}})
    assert r.json()["title"] == "Renamed" and r.json()["chart_type"] == "pie" and r.json()["position"] == 5 and r.json()["chart_config"]["stacked"] is True
    assert (await client.patch(f"{url}/{w['id']}", headers=an, json={"title": "x"})).status_code == 403
    assert (await client.delete(f"{url}/{w['id']}", headers=h)).status_code == 204
    assert (await client.delete(f"{url}/{w['id']}", headers=h)).status_code == 404
    assert len((await client.get(f"/dashboards/{d['id']}", headers=h)).json()["widgets"]) == 1
    assert (await client.get("/dashboards", headers=h)).json()[0]["widget_count"] == 1


async def test_widget_limit(client, mail):
    h, cid = await boot(client, mail)
    d, q = await dash(client, h), await save(client, h, cid)
    for _ in range(20):
        await widget(client, h, d["id"], q["id"])
    r = await client.post(f"/dashboards/{d['id']}/widgets", headers=h, json={"saved_query_id": q["id"], "title": "W", "chart_type": "bar"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "TOO_MANY_WIDGETS"


async def test_you_can_only_publish_queries_you_can_see(client, mail):
    h, cid = await boot(client, mail)
    an = await member(client, mail, "analyst@example.com", "analyst")
    private = await save(client, h, cid, title="secret")
    d = await dash(client, an, "Analyst board")
    r = await client.post(f"/dashboards/{d['id']}/widgets", headers=an, json={"saved_query_id": private["id"], "title": "W", "chart_type": "table"})
    assert r.status_code == 404
    await client.patch(f"/saved-queries/{private['id']}", headers=h, json={"visibility": "org"})
    assert (await client.post(f"/dashboards/{d['id']}/widgets", headers=an, json={"saved_query_id": private["id"], "title": "W", "chart_type": "table"})).status_code == 201


async def test_dashboard_data_runs_queries_and_isolates_failures(client, mail):
    h, cid = await boot(client, mail)
    vw = await member(client, mail, "viewer@example.com", "viewer")
    d = await dash(client, h)
    good = await save(client, h, cid, title="good")
    broken = await save(client, h, cid, title="broken", sql="select * from q_test.items_that_will_vanish")
    wg = await widget(client, h, d["id"], good["id"], title="Good")
    wb = await widget(client, h, d["id"], broken["id"], title="Broken")
    # the viewer has dashboard:read but NOT query:execute: they still see what the owner published, never the ability to run SQL
    assert (await run(client, vw, cid, "select 1")).status_code == 403
    r = await client.get(f"/dashboards/{d['id']}/data", headers=vw)
    assert r.status_code == 200, r.text
    by = {x["widget_id"]: x for x in r.json()}
    assert by[wg["id"]]["status"] == "ok" and by[wg["id"]]["result"]["row_count"] == 5 and by[wg["id"]]["result"]["columns"][1]["name"] == "name"
    assert by[wb["id"]]["status"] == "error" and "items_that_will_vanish" in by[wb["id"]]["error"] and by[wb["id"]]["result"] is None
    assert [x["widget_id"] for x in r.json()] == [wg["id"], wb["id"]]  # ordered by position
    async with get_engine().connect() as c:
        n_hist = (await c.execute(text("select count(*) from query_history"))).scalar_one()
        acts = {r[0] for r in await c.execute(text("select action from audit_logs"))}
    assert n_hist == 0 and "dashboard.widget_run" in acts  # not in anyone's personal history, but audited


async def test_dashboard_data_rejects_unsafe_sql_even_if_it_got_into_the_table(client, mail):
    h, cid = await boot(client, mail)
    d, q = await dash(client, h), await save(client, h, cid)
    w = await widget(client, h, d["id"], q["id"])
    async with get_engine().begin() as c:  # simulate tampering below the API
        await c.execute(text("update saved_queries set sql_text='delete from q_test.items'"))
    r = await client.get(f"/dashboards/{d['id']}/data", headers=h)
    assert r.json()[0]["status"] == "error" and "rejected by validation" in r.json()[0]["error"]
    async with get_engine().connect() as c:
        assert (await c.execute(text("select count(*) from q_test.items"))).scalar_one() == 50


async def test_deleting_a_saved_query_removes_its_widgets(client, mail):
    h, cid = await boot(client, mail)
    d, q = await dash(client, h), await save(client, h, cid)
    await widget(client, h, d["id"], q["id"])
    await client.delete(f"/saved-queries/{q['id']}", headers=h)
    assert (await client.get(f"/dashboards/{d['id']}", headers=h)).json()["widgets"] == []


async def test_dashboards_are_tenant_isolated(client, mail):
    h, cid = await boot(client, mail)
    d, q = await dash(client, h), await save(client, h, cid, visibility="org")
    w = await widget(client, h, d["id"], q["id"])
    await register_verified(client, mail, "mallory@example.com", "Evil")
    mh = await login_as(client, "mallory@example.com")
    assert (await client.get("/dashboards", headers=mh)).json() == []
    for method, url, body in [("get", f"/dashboards/{d['id']}", None), ("get", f"/dashboards/{d['id']}/data", None),
                              ("patch", f"/dashboards/{d['id']}", {"name": "x"}), ("delete", f"/dashboards/{d['id']}", None),
                              ("post", f"/dashboards/{d['id']}/widgets", {"saved_query_id": q["id"], "title": "x", "chart_type": "bar"}),
                              ("delete", f"/dashboards/{d['id']}/widgets/{w['id']}", None)]:
        r = await client.request(method, url, headers=mh, json=body)
        assert r.status_code == 404, (method, url, r.status_code)
    md = await dash(client, mh, "Mine")  # and a foreign org's saved query cannot be put on my dashboard
    assert (await client.post(f"/dashboards/{md['id']}/widgets", headers=mh, json={"saved_query_id": q["id"], "title": "x", "chart_type": "bar"})).status_code == 404
    assert (await client.get("/dashboards")).status_code == 401
