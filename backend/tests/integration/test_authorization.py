"""Authorization (RBAC), authentication guards and tenant isolation."""
import time
import uuid

import jwt
from sqlalchemy import text

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.session import get_engine
from tests.conftest import PASSWORD, bearer, login, register_verified


async def _make_super_admin(email: str):
    async with get_engine().begin() as c:
        await c.execute(text("""insert into user_roles(user_id, role_id)
            select u.id, r.id from users u, roles r where u.email=:e and r.name='super_admin'"""), {"e": email})


async def _add_member(email: str, org_email: str, role: str):
    """Make `email` a member of org owned by `org_email` with the given org role (direct DB setup)."""
    async with get_engine().begin() as c:
        await c.execute(text("""insert into organization_members(organization_id, user_id, role_id)
            select o.id, u.id, r.id from organizations o join users ou on ou.id=o.owner_id and ou.email=:oe,
            users u, roles r where u.email=:e and r.name=:r and r.scope='organization'"""),
                        {"oe": org_email, "e": email, "r": role})


async def test_protected_routes_require_authentication(client):
    for path in ["/auth/me", "/admin/ping", "/_test/org-update"]:
        r = await client.get(path)
        assert r.status_code == 401, path
    assert (await client.get("/auth/me", headers={"Authorization": "Bearer garbage"})).status_code == 401


async def test_org_admin_has_permission_viewer_does_not(client, mail):
    await register_verified(client, mail, "admin@example.com", "OrgOne")
    await register_verified(client, mail, "viewer@example.com", "ViewerOwnOrg")
    await _add_member("viewer@example.com", "admin@example.com", "viewer")
    admin = await login(client, "admin@example.com")
    assert (await client.get("/_test/org-update", headers=bearer(admin))).status_code == 200
    # viewer logs in selecting the *admin's* org where they only have viewer rights
    orgs = (await client.get("/auth/me", headers=bearer(await login(client, "viewer@example.com")))).json()["organizations"]
    target = next(o for o in orgs if o["role"] == "viewer")
    v = await login(client, "viewer@example.com", organization_id=target["id"])
    assert (await client.get("/_test/org-update", headers=bearer(v))).status_code == 403
    me = (await client.get("/auth/me", headers=bearer(v))).json()
    assert "org:read" in me["permissions"] and "connection:create" not in me["permissions"]


async def test_platform_admin_route_only_for_super_admin(client, mail):
    await register_verified(client, mail, "boss@example.com")
    await register_verified(client, mail, "user@example.com")
    await _make_super_admin("boss@example.com")
    assert (await client.get("/admin/ping", headers=bearer(await login(client, "boss@example.com")))).status_code == 200
    # an org admin is NOT a platform admin
    assert (await client.get("/admin/ping", headers=bearer(await login(client, "user@example.com")))).status_code == 403


async def test_super_admin_claim_in_token_is_not_trusted(client, mail):
    """Forging sa=true is impossible without the secret, and the server re-checks the DB anyway."""
    await register_verified(client, mail, "user@example.com")
    uid = (await client.get("/auth/me", headers=bearer(await login(client, "user@example.com")))).json()["id"]
    s = get_settings()
    forged = jwt.encode({"sub": uid, "org": None, "sa": True, "typ": "access", "exp": time.time() + 600},
                        s.jwt_secret, algorithm="HS256")  # valid signature but DB says not super admin
    assert (await client.get("/admin/ping", headers={"Authorization": f"Bearer {forged}"})).status_code == 403


async def test_cannot_select_foreign_organization_at_login(client, mail):
    await register_verified(client, mail, "a@example.com", "OrgA")
    await register_verified(client, mail, "b@example.com", "OrgB")
    b_org = (await client.get("/auth/me", headers=bearer(await login(client, "b@example.com")))).json()["organizations"][0]["id"]
    r = await login(client, "a@example.com", organization_id=b_org)
    assert r.status_code == 403


async def test_token_for_foreign_org_rejected(client, mail):
    """Tenant isolation: a validly signed token naming an org the user is not in is refused on every request."""
    await register_verified(client, mail, "a@example.com", "OrgA")
    await register_verified(client, mail, "b@example.com", "OrgB")
    me_a = (await client.get("/auth/me", headers=bearer(await login(client, "a@example.com")))).json()
    b_org = (await client.get("/auth/me", headers=bearer(await login(client, "b@example.com")))).json()["organizations"][0]["id"]
    tok = create_access_token(uuid.UUID(me_a["id"]), uuid.UUID(b_org), False)
    r = await client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403


async def test_removed_member_loses_access_immediately(client, mail):
    await register_verified(client, mail, "a@example.com", "OrgA")
    r = await login(client, "a@example.com")
    assert (await client.get("/_test/org-update", headers=bearer(r))).status_code == 200
    async with get_engine().begin() as c:
        await c.execute(text("update organization_members set status='removed'"))
    assert (await client.get("/_test/org-update", headers=bearer(r))).status_code == 403


async def test_deactivated_user_token_rejected(client, mail):
    await register_verified(client, mail)
    r = await login(client)
    async with get_engine().begin() as c:
        await c.execute(text("update users set is_active=false"))
    assert (await client.get("/auth/me", headers=bearer(r))).status_code == 401


async def test_refresh_token_cannot_be_used_as_access_token(client, mail):
    await register_verified(client, mail)
    r = await login(client)
    h = {"Authorization": f"Bearer {r.cookies['refresh_token']}"}
    assert (await client.get("/auth/me", headers=h)).status_code == 401


async def test_error_responses_hide_internals(client):
    r = await client.get("/auth/me")
    body = r.json()["error"]
    assert set(body) == {"code", "message", "details", "request_id"} and "Traceback" not in r.text
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-request-id"]


async def test_health_endpoints(client):
    assert (await client.get("/health/live")).status_code == 200
    assert (await client.get("/health/ready")).status_code == 200
