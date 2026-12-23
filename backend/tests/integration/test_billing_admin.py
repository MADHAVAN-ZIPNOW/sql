"""Plans & quotas, usage analytics, audit/security viewers and platform administration (Stage 9)."""
import base64
from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.db.session import get_engine
from tests.conftest import add_member, bearer, login, login_as, register_verified
from tests.integration.test_ai import answer, llm, shop  # noqa: F401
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


async def sql(statement, **params):
    async with get_engine().begin() as c:
        r = await c.execute(text(statement), params)
        return r.all() if r.returns_rows else None


async def org_id():
    return str((await sql("select o.id from organizations o join users u on u.id = o.owner_id where u.email = :e", e=OWNER))[0][0])


async def add_usage(metric, qty, period=None):
    await sql("insert into usage_records(organization_id, metric, quantity, period_start) values (:o, :m, :q, :p)",
              o=await org_id(), m=metric, q=qty, p=period or date.today().replace(day=1))


async def execute(client, h, cid, q=SQL):
    return await client.post(f"/connections/{cid}/query/execute", headers=h, json={"sql": q})


# ---------------------------------------------------------------- subscriptions
async def test_new_orgs_start_on_free_and_plans_are_listed(client, mail):
    h, _ = await boot(client, mail)
    plans = (await client.get("/subscriptions/plans", headers=h)).json()
    assert [p["code"] for p in plans] == ["free", "pro", "enterprise"]
    assert plans[0]["limits"]["queries_per_month"] == 500 and "queries_per_month" not in plans[2]["limits"]  # missing = unlimited
    cur = (await client.get("/subscriptions/current", headers=h)).json()
    assert cur["plan"]["code"] == "free" and cur["status"] == "active" and cur["payment_provider"] is None
    lines = {u["key"]: u for u in cur["usage"]}
    assert lines["max_connections"]["used"] == 1 and lines["max_connections"]["limit"] == 2
    assert lines["max_members"]["used"] == 1 and lines["queries_per_month"]["used"] == 0


async def test_organizations_created_later_also_get_a_subscription(client, mail):
    h, _ = await boot(client, mail)
    r = await client.post("/organizations", headers=h, json={"name": "Second"})
    assert r.status_code == 201
    n = (await sql("select count(*) from subscriptions s join subscription_plans p on p.id=s.plan_id where p.code='free' and s.status='active'"))[0][0]
    assert n == 2


async def test_only_billing_managers_change_plans_and_it_is_audited(client, mail):
    h, cid = await boot(client, mail)
    viewer = await member(client, mail, "v@example.com", "viewer")
    admin = await member(client, mail, "dba@example.com", "db_admin")
    assert (await client.get("/subscriptions/current", headers=viewer)).status_code == 200  # everyone can see the plan
    for who in (viewer, admin):
        assert (await client.post("/subscriptions/change-plan", headers=who, json={"plan_code": "pro"})).status_code == 403
    r = await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "pro"})
    assert r.status_code == 200 and r.json()["plan"]["code"] == "pro"
    rows = await sql("select metadata from audit_logs where action='subscription.change'")
    assert len(rows) == 1 and rows[0][0] == {"from": "free", "to": "pro"}
    # exactly one active subscription remains; the old one is kept as history
    q = "select count(*) filter (where status='active'), count(*) filter (where status='canceled') from subscriptions where organization_id = :o"
    assert tuple((await sql(q, o=await org_id()))[0]) == (1, 1)


async def test_change_plan_rules(client, mail, monkeypatch):
    h, cid = await boot(client, mail)
    assert (await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "nope"})).status_code == 404
    assert (await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "free"})).status_code == 409  # already on it
    assert (await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": ""})).status_code == 422
    # no payment provider: with unpaid upgrades off, a paid plan is refused rather than granted for free
    monkeypatch.setattr(get_settings(), "billing_allow_unpaid_upgrades", False)
    r = await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "pro"})
    assert r.status_code == 402 and r.json()["error"]["code"] == "PAYMENT_REQUIRED"
    assert (await client.get("/subscriptions/current", headers=h)).json()["plan"]["code"] == "free"


async def test_downgrade_is_refused_while_over_the_smaller_plan(client, mail):
    h, cid = await boot(client, mail)
    assert (await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "pro"})).status_code == 200
    for i in range(2):
        assert (await client.post("/connections", headers=h, json={**PG, "name": f"extra{i}"})).status_code == 201  # 3 > free's 2
    r = await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "free"})
    assert r.status_code == 409 and r.json()["error"]["details"]["limit_key"] == "max_connections"
    assert (await client.get("/subscriptions/current", headers=h)).json()["plan"]["code"] == "pro"


# ---------------------------------------------------------------- quotas
async def test_query_quota_blocks_with_402_and_resets_each_month(client, mail):
    h, cid = await boot(client, mail)
    assert (await execute(client, h, cid)).status_code == 200
    await add_usage("query_executed", 499)  # 1 + 499 = the Free limit of 500
    r = await execute(client, h, cid)
    assert r.status_code == 402
    e = r.json()["error"]
    assert e["code"] == "QUOTA_EXCEEDED" and e["details"] == {"limit_key": "queries_per_month", "limit": 500, "used": 500, "plan": "free"}
    hist = (await sql("select count(*) from query_history"))[0][0]
    assert hist == 1  # the refused attempt did not run and left no history row
    # exports and dashboard widgets are queries too
    assert (await client.post(f"/connections/{cid}/query/export", headers=h, json={"sql": SQL})).status_code == 402
    # last month's usage does not count against this month
    await sql("update usage_records set period_start = (date_trunc('month', now()) - interval '1 month')::date")
    assert (await execute(client, h, cid)).status_code == 200


async def test_rejected_and_failed_validation_do_not_consume_quota(client, mail):
    h, cid = await boot(client, mail)
    assert (await execute(client, h, cid, "delete from q_test.items")).status_code == 422
    assert (await execute(client, h, cid, "select pg_sleep(1)")).status_code == 422
    assert (await client.get("/subscriptions/current", headers=h)).json()["usage"][0]["used"] == 0
    assert (await execute(client, h, cid)).status_code == 200
    assert (await client.get("/subscriptions/current", headers=h)).json()["usage"][0]["used"] == 1


async def test_upgrading_lifts_the_quota(client, mail):
    h, cid = await boot(client, mail)
    await add_usage("query_executed", 500)
    assert (await execute(client, h, cid)).status_code == 402
    assert (await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "pro"})).status_code == 200
    assert (await execute(client, h, cid)).status_code == 200


async def test_quota_is_per_organization(client, mail):
    h, cid = await boot(client, mail)
    await register_verified(client, mail, "other@example.com", "Other")
    h2 = await login_as(client, "other@example.com")
    cid2 = (await client.post("/connections", headers=h2, json={**PG, "name": "M"})).json()["id"]
    await add_usage("query_executed", 500)  # Acme only
    assert (await execute(client, h, cid)).status_code == 402
    assert (await execute(client, h2, cid2)).status_code == 200


async def test_ai_quota_counts_successful_answers_and_tokens_only(client, mail, llm):
    h, cid = await boot(client, mail)
    llm(answer("select 1"))
    r = await client.post(f"/connections/{cid}/ai/generate", headers=h, json={"question": "one"})
    assert r.status_code == 200, r.text
    use = dict((await sql("select metric, sum(quantity) from usage_records group by 1")))
    assert use == {"ai_request": 1, "ai_tokens": 168}  # fake model reports 123 + 45
    await add_usage("ai_request", 49)
    r = await client.post(f"/connections/{cid}/ai/generate", headers=h, json={"question": "two"})
    assert r.status_code == 402 and r.json()["error"]["details"]["limit_key"] == "ai_requests_per_month"


async def test_failed_ai_calls_are_not_charged(client, mail, llm):
    from app.gateways.llm.base import LLMBusy
    h, cid = await boot(client, mail)
    llm(LLMBusy("busy"))
    assert (await client.post(f"/connections/{cid}/ai/generate", headers=h, json={"question": "list everything"})).status_code == 503
    assert (await sql("select count(*) from usage_records"))[0][0] == 0


async def test_connection_and_member_limits(client, mail):
    h, cid = await boot(client, mail)
    assert (await client.post("/connections", headers=h, json={**PG, "name": "Second"})).status_code == 201
    r = await client.post("/connections", headers=h, json={**PG, "name": "Third"})
    assert r.status_code == 402 and r.json()["error"]["details"]["limit_key"] == "max_connections"
    other = (await client.get("/connections", headers=h)).json()[0]["id"]
    assert (await client.delete(f"/connections/{other}", headers=h)).status_code == 204
    assert (await client.post("/connections", headers=h, json={**PG, "name": "Third"})).status_code == 201  # freed a slot
    # members: Free allows 3 including pending invitations
    for e in ("a@x.com", "b@x.com"):
        assert (await client.post(f"/organizations/{await org_id()}/invitations", headers=h, json={"email": e, "role": "viewer"})).status_code == 201
    r = await client.post(f"/organizations/{await org_id()}/invitations", headers=h, json={"email": "c@x.com", "role": "viewer"})
    assert r.status_code == 402 and r.json()["error"]["details"]["limit_key"] == "max_members"
    assert (await client.get("/subscriptions/current", headers=h)).json()["usage"][3]["used"] == 3


async def test_accepting_an_invitation_uses_its_own_seat(client, mail):
    h, _ = await boot(client, mail)
    oid = await org_id()
    for e in ("a@example.com", "b@example.com"):
        await client.post(f"/organizations/{oid}/invitations", headers=h, json={"email": e, "role": "viewer"})
    await register_verified(client, mail, "a@example.com", "Aorg")
    ha = await login_as(client, "a@example.com")
    tok = mail.token_for("a@example.com") if False else None  # noqa: F841 - invitation token is in the invite email
    inv = [b for t, s, b in mail.sent if t == "a@example.com" and "invited" in s][-1].rsplit("token: ", 1)[1]
    r = await client.post("/invitations/accept", headers=ha, json={"token": inv})
    assert r.status_code in (200, 201), r.text  # full org (3 seats) but the seat was already reserved for this invite


async def test_plan_caps_result_rows(client, mail):
    h, cid = await boot(client, mail)
    await sql("update database_connections set max_rows = 5000")
    big = "select g from generate_series(1, 3000) g"
    r = (await execute(client, h, cid, big)).json()
    assert r["row_count"] == 1000 and r["truncated"] and r["max_rows"] == 1000  # Free plan cap beats the connection's 5000
    assert (await client.post("/subscriptions/change-plan", headers=h, json={"plan_code": "pro"})).status_code == 200
    r = (await execute(client, h, cid, big)).json()
    assert r["row_count"] == 3000 and not r["truncated"]


# ---------------------------------------------------------------- analytics
async def test_analytics_totals_daily_series_and_privacy(client, mail):
    h, cid = await boot(client, mail)
    analyst = await member(client, mail, "an@example.com", "analyst")
    for _ in range(2):
        await execute(client, h, cid)
    await execute(client, analyst, cid, "select nope from q_test.items")  # database error
    await execute(client, analyst, cid, "drop table q_test.items")  # blocked
    await client.post(f"/connections/{cid}/query/execute", headers=h, json={"sql": SQL, "source": "ai", "question": "q"})
    a = (await client.get("/analytics/dashboard", headers=h)).json()
    t = a["totals"]
    assert (t["queries"], t["succeeded"], t["failed"], t["blocked"], t["ai_generated"]) == (5, 3, 1, 1, 1)
    assert t["success_rate"] == 0.6 and t["avg_duration_ms"] is not None
    assert len(a["daily"]) == 30 and a["daily"][-1]["day"] == date.today().isoformat() and a["daily"][-1]["success"] == 3
    assert sum(d["success"] + d["error"] + d["timeout"] + d["blocked"] for d in a["daily"][:-1]) == 0  # zero-filled earlier days
    assert {x["name"]: x["count"] for x in a["by_source"]} == {"manual": 4, "ai": 1}
    assert a["by_connection"] == [{"name": "Main", "count": 5}]
    assert {x["name"] for x in a["top_users"]} == {"Alice"}
    # an analyst sees the aggregates but not who ran what
    assert (await client.get("/analytics/dashboard", headers=analyst)).json()["top_users"] is None
    assert (await client.get("/analytics/dashboard", params={"days": 7}, headers=h)).json()["days"] == 7
    for bad in (0, 6, 91):
        assert (await client.get("/analytics/dashboard", params={"days": bad}, headers=h)).status_code == 422


async def test_analytics_is_tenant_scoped_and_permissioned(client, mail):
    h, cid = await boot(client, mail)
    await execute(client, h, cid)
    await register_verified(client, mail, "other@example.com", "Other")
    h2 = await login_as(client, "other@example.com")
    assert (await client.get("/analytics/dashboard", headers=h2)).json()["totals"]["queries"] == 0
    assert (await client.get("/analytics/dashboard")).status_code == 401


async def test_usage_report_compares_months(client, mail):
    h, cid = await boot(client, mail)
    await execute(client, h, cid)
    await add_usage("query_executed", 7, (date.today().replace(day=1) - timedelta(days=1)).replace(day=1))
    u = (await client.get("/analytics/usage", headers=h)).json()
    q = next(m for m in u["metrics"] if m["metric"] == "query_executed")
    assert (q["this_month"], q["last_month"]) == (1, 7) and u["month"] == date.today().replace(day=1).isoformat()


async def test_query_monitor_needs_history_read_all_and_truncates_sql(client, mail):
    h, cid = await boot(client, mail)
    analyst = await member(client, mail, "an@example.com", "analyst")
    await execute(client, analyst, cid, "select nope from q_test.items")
    long_q = "select 1 as x /* " + "z" * 800 + " */"
    await execute(client, analyst, cid, long_q)
    assert (await client.get("/analytics/query-monitor", headers=analyst)).status_code == 403
    m = (await client.get("/analytics/query-monitor", headers=h)).json()
    assert m["failing"][0]["status"] == "error" and m["failing"][0]["user_name"] == "Alice"
    assert all(len(i["sql_text"]) <= 500 for i in m["slowest"] + m["failing"]) and m["slowest"]


# ---------------------------------------------------------------- audit & security viewer
async def test_audit_log_viewer_filters_pagination_and_scoping(client, mail):
    h, cid = await boot(client, mail)
    for _ in range(4):
        await execute(client, h, cid)
    analyst = await member(client, mail, "an@example.com", "analyst")
    dba = await member(client, mail, "dba@example.com", "db_admin")
    for who in (analyst, dba):
        assert (await client.get("/admin/audit-logs", headers=who)).status_code == 403  # org_admin only
    page = (await client.get("/admin/audit-logs", headers=h, params={"action": "query.", "limit": 3})).json()
    assert len(page["items"]) == 3 and page["next_cursor"] and all(i["action"].startswith("query.") for i in page["items"])
    assert page["items"][0]["actor_name"] == "Alice" and "sql_sha256" in page["items"][0]["metadata"]
    seen = [i["id"] for i in page["items"]]
    nxt = (await client.get("/admin/audit-logs", headers=h, params={"action": "query.", "limit": 3, "cursor": page["next_cursor"]})).json()
    assert nxt["next_cursor"] is None and len(nxt["items"]) == 1 and not set(seen) & {i["id"] for i in nxt["items"]}
    times = [i["created_at"] for i in page["items"] + nxt["items"]]
    assert times == sorted(times, reverse=True)
    # LIKE wildcards in the filter are literal
    assert (await client.get("/admin/audit-logs", headers=h, params={"action": "%"})).json()["items"] == []
    assert "query.execute" in (await client.get("/admin/audit-logs/actions", headers=h)).json()
    assert (await client.get("/admin/audit-logs", headers=h, params={"cursor": "garbage"})).status_code == 400
    bad = base64.urlsafe_b64encode(b"2026-01-01T00:00:00|not-a-uuid").decode()
    assert (await client.get("/admin/audit-logs", headers=h, params={"cursor": bad})).status_code == 400
    assert (await client.get("/admin/audit-logs", headers=h, params={"limit": 101})).status_code == 422
    future = (await client.get("/admin/audit-logs", headers=h, params={"since": "2999-01-01T00:00:00Z"})).json()
    assert future["items"] == []


async def test_audit_log_never_crosses_tenants(client, mail):
    h, cid = await boot(client, mail)
    await register_verified(client, mail, "other@example.com", "Other")
    h2 = await login_as(client, "other@example.com")
    cid2 = (await client.post("/connections", headers=h2, json={**PG, "name": "M"})).json()["id"]
    await execute(client, h2, cid2)
    mine = (await client.get("/admin/audit-logs", headers=h, params={"limit": 100})).json()["items"]
    assert mine and not any(i["actor_name"] == "Alice" and i["resource_id"] == cid2 for i in mine)
    assert cid2 not in {i["resource_id"] for i in mine}
    other_user = str((await sql("select id from users where email='other@example.com'"))[0][0])
    assert (await client.get("/admin/audit-logs", headers=h, params={"actor_id": other_user})).json()["items"] == []


async def test_security_events_viewer(client, mail):
    h, cid = await boot(client, mail)
    await execute(client, h, cid, "delete from q_test.items")
    await execute(client, h, cid, "select pg_read_file('/etc/passwd')")
    analyst = await member(client, mail, "an@example.com", "analyst")
    assert (await client.get("/admin/security-events", headers=analyst)).status_code == 403
    ev = (await client.get("/admin/security-events", headers=h)).json()
    assert len(ev["items"]) == 2 and {e["type"] for e in ev["items"]} == {"query.rejected"}
    assert ev["items"][0]["user_name"] == "Alice" and ev["items"][0]["severity"] == "warning"
    codes = {c for e in ev["items"] for c in e["details"]["codes"]}
    assert codes == {"NOT_READ_ONLY", "FORBIDDEN_FUNCTION"}
    assert (await client.get("/admin/security-events", headers=h, params={"severity": "critical"})).json()["items"] == []
    assert (await client.get("/admin/security-events", headers=h, params={"severity": "bogus"})).status_code == 422
    assert (await client.get("/admin/security-events/types", headers=h)).json() == ["query.rejected"]
    assert (await client.get("/admin/security-events", headers=h, params={"type": "query.rejected", "limit": 1})).json()["next_cursor"]


async def test_audit_logs_are_append_only_in_the_database(client, mail):
    await boot(client, mail)
    async with get_engine().connect() as c:
        for stmt in ("update audit_logs set action='tampered'", "delete from audit_logs"):
            with pytest.raises(DBAPIError, match="append-only"):
                await c.execute(text(stmt))
            await c.rollback()
    assert (await sql("select count(*) from audit_logs where action='tampered'"))[0][0] == 0
    assert (await sql("select count(*) from audit_logs"))[0][0] > 0


# ---------------------------------------------------------------- platform admin
async def make_super(email):
    await sql("insert into user_roles(user_id, role_id) select u.id, r.id from users u, roles r where u.email=:e and r.name='super_admin'", e=email)


async def test_platform_endpoints_are_for_super_admins_only(client, mail):
    h, _ = await boot(client, mail)
    for path in ("/admin/platform/summary", "/admin/platform/organizations", "/admin/platform/users"):
        assert (await client.get(path, headers=h)).status_code == 403  # even an org admin
        assert (await client.get(path)).status_code == 401


async def test_platform_lists_summaries_and_never_exposes_customer_sql(client, mail):
    h, cid = await boot(client, mail)
    await execute(client, h, cid, "select 'top-secret-marker' as m from q_test.items")
    await register_verified(client, mail, "boss@example.com", "Boss")
    await make_super("boss@example.com")
    hb = await login_as(client, "boss@example.com")
    orgs = (await client.get("/admin/platform/organizations", headers=hb)).json()
    acme = next(o for o in orgs["items"] if o["name"] == "Acme")
    assert orgs["total"] == 2 and acme["plan"] == "free" and acme["members"] == 1 and acme["connections"] == 1
    assert acme["queries_this_month"] == 1 and acme["owner_email"] == OWNER
    assert (await client.get("/admin/platform/organizations", headers=hb, params={"q": "ac%"})).json()["total"] == 0  # wildcard is literal
    assert (await client.get("/admin/platform/organizations", headers=hb, params={"q": "acm"})).json()["total"] == 1
    users = (await client.get("/admin/platform/users", headers=hb, params={"q": "owner@"})).json()
    assert users["total"] == 1 and users["items"][0]["organizations"] == 1 and not users["items"][0]["is_super_admin"]
    s = (await client.get("/admin/platform/summary", headers=hb)).json()
    assert (s["organizations"], s["users"], s["queries_this_month"]) == (2, 2, 1) and {p["name"]: p["count"] for p in s["plans"]} == {"free": 2}
    blob = "".join(r.text for r in [await client.get(p, headers=hb) for p in ("/admin/platform/summary", "/admin/platform/organizations", "/admin/platform/users")])
    assert "top-secret-marker" not in blob and "devpassword" not in blob and "password_hash" not in blob


async def test_suspending_a_user_ends_their_sessions_and_is_audited(client, mail):
    h, _ = await boot(client, mail)
    await register_verified(client, mail, "boss@example.com", "Boss")
    await make_super("boss@example.com")
    hb = await login_as(client, "boss@example.com")
    uid = str((await sql("select id from users where email=:e", e=OWNER))[0][0])
    login_resp = await login(client, OWNER)
    assert login_resp.status_code == 200 and (await client.get("/auth/me", headers=bearer(login_resp))).status_code == 200
    assert (await client.patch(f"/admin/platform/users/{uid}", headers=hb, json={"is_active": False})).status_code == 204
    assert (await client.get("/auth/me", headers=bearer(login_resp))).status_code == 401  # existing access token stops working
    assert (await login(client, OWNER)).status_code in (401, 403)
    assert (await sql("select count(*) from refresh_tokens where user_id=:u and revoked_at is null", u=uid))[0][0] == 0
    users = (await client.get("/admin/platform/users", headers=hb, params={"q": OWNER})).json()
    assert users["items"][0]["is_active"] is False
    assert (await client.patch(f"/admin/platform/users/{uid}", headers=hb, json={"is_active": True})).status_code == 204
    assert (await login(client, OWNER)).status_code == 200
    acts = [r[0] for r in await sql("select action from audit_logs where action like 'admin.%' order by created_at")]
    assert acts == ["admin.user_suspend", "admin.user_reactivate"]


async def test_suspension_guards(client, mail):
    h, _ = await boot(client, mail)
    await register_verified(client, mail, "boss@example.com", "Boss")
    await register_verified(client, mail, "boss2@example.com", "Boss2")
    await make_super("boss@example.com")
    await make_super("boss2@example.com")
    hb = await login_as(client, "boss@example.com")
    me = str((await sql("select id from users where email='boss@example.com'"))[0][0])
    other = str((await sql("select id from users where email='boss2@example.com'"))[0][0])
    assert (await client.patch(f"/admin/platform/users/{me}", headers=hb, json={"is_active": False})).status_code == 409
    assert (await client.patch(f"/admin/platform/users/{other}", headers=hb, json={"is_active": False})).status_code == 403
    assert (await client.patch("/admin/platform/users/00000000-0000-0000-0000-000000000000", headers=hb, json={"is_active": False})).status_code == 404
    assert (await client.patch(f"/admin/platform/users/{me}", headers=h, json={"is_active": False})).status_code == 403
    assert (await client.patch(f"/admin/platform/users/{me}", headers=hb, json={})).status_code == 422
