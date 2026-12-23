import uuid

from sqlalchemy import text

from app.db.session import get_engine
from tests.conftest import add_member, bearer, login, login_as, register_verified


async def _setup(client, mail):
    await register_verified(client, mail, "owner@example.com", "Acme")
    return await login_as(client, "owner@example.com")


async def _org_id(client, h):
    return (await client.get("/auth/me", headers=h)).json()["active_organization_id"]


async def test_create_org_and_switch(client, mail):
    h = await _setup(client, mail)
    r = await client.post("/organizations", headers=h, json={"name": "Second Org"})
    assert r.status_code == 201 and r.json()["slug"] == "second-org"
    new_id = r.json()["id"]
    sw = await client.post("/auth/switch-org", headers=h, json={"organization_id": new_id})
    assert sw.status_code == 200
    me = (await client.get("/auth/me", headers=bearer(sw))).json()
    assert me["active_organization_id"] == new_id and len(me["organizations"]) == 2
    # cannot switch into an org you are not in
    await register_verified(client, mail, "other@example.com", "Other")
    other_org = await _org_id(client, await login_as(client, "other@example.com"))
    await login_as(client, "owner@example.com")
    r = await client.post("/auth/switch-org", headers=bearer(sw), json={"organization_id": other_org})
    assert r.status_code == 403


async def test_org_read_update_and_path_scoping(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    assert (await client.get(f"/organizations/{oid}", headers=h)).json()["name"] == "Acme"
    assert (await client.patch(f"/organizations/{oid}", headers=h, json={"name": "Acme Inc"})).json()["name"] == "Acme Inc"
    assert (await client.patch(f"/organizations/{oid}", headers=h, json={"name": "x"})).status_code == 422
    # another tenant's org id -> 404 (not 403) so ids cannot be probed
    await register_verified(client, mail, "other@example.com", "Other")
    other = await _org_id(client, await login_as(client, "other@example.com"))
    for method, path in [("get", f"/organizations/{other}"), ("get", f"/organizations/{other}/members"),
                         ("get", f"/organizations/{other}/workspaces")]:
        assert (await getattr(client, method)(path, headers=h)).status_code == 404, path
    assert (await client.patch(f"/organizations/{other}", headers=h, json={"name": "Hacked"})).status_code == 404
    assert (await client.get(f"/organizations/{uuid.uuid4()}", headers=h)).status_code == 404


async def test_invite_accept_flow(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    await register_verified(client, mail, "new@example.com", "NewOrg")
    r = await client.post(f"/organizations/{oid}/invitations", headers=h, json={"email": "New@Example.com", "role": "analyst"})
    assert r.status_code == 201 and r.json()["email"] == "new@example.com"
    assert "token" not in r.text
    assert (await client.post(f"/organizations/{oid}/invitations", headers=h, json={"email": "new@example.com"})).status_code == 409
    assert len((await client.get(f"/organizations/{oid}/invitations", headers=h)).json()) == 1
    token = mail.token_for("new@example.com")
    nh = await login_as(client, "new@example.com")
    acc = await client.post("/invitations/accept", headers=nh, json={"token": token})
    assert acc.status_code == 200 and acc.json()["id"] == oid
    members = (await client.get(f"/organizations/{oid}/members", headers=h)).json()
    assert {m["email"]: m["role"] for m in members} == {"owner@example.com": "org_admin", "new@example.com": "analyst"}
    # single use
    assert (await client.post("/invitations/accept", headers=nh, json={"token": token})).status_code == 400
    # already member can't be re-invited
    assert (await client.post(f"/organizations/{oid}/invitations", headers=h, json={"email": "new@example.com"})).status_code == 409


async def test_invitation_bound_to_email_expiry_and_revoke(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    await register_verified(client, mail, "invitee@example.com", "Invitee Org")
    await register_verified(client, mail, "thief@example.com", "Thief Org")
    inv = (await client.post(f"/organizations/{oid}/invitations", headers=h, json={"email": "invitee@example.com"})).json()
    tok = mail.token_for("invitee@example.com")
    thief = await login_as(client, "thief@example.com")
    assert (await client.post("/invitations/accept", headers=thief, json={"token": tok})).status_code == 400  # wrong user
    assert (await client.post("/invitations/accept", headers=thief, json={"token": "bogus"})).status_code == 400
    async with get_engine().begin() as c:
        await c.execute(text("update organization_invitations set expires_at = now() - interval '1 hour'"))
    ih = await login_as(client, "invitee@example.com")
    assert (await client.post("/invitations/accept", headers=ih, json={"token": tok})).status_code == 400  # expired
    # revoke + reinvite works; revoked token dead
    assert (await client.delete(f"/organizations/{oid}/invitations/{inv['id']}", headers=h)).status_code == 204
    assert (await client.post(f"/organizations/{oid}/invitations", headers=h, json={"email": "invitee@example.com"})).status_code == 201
    assert (await client.post("/invitations/accept", headers=ih, json={"token": tok})).status_code == 400
    assert (await client.post("/invitations/accept", headers=ih, json={"token": mail.token_for("invitee@example.com")})).status_code == 200


async def test_cannot_invite_platform_role_or_unknown_role(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    for role in ["super_admin", "root", ""]:
        r = await client.post(f"/organizations/{oid}/invitations", headers=h, json={"email": "x@example.com", "role": role})
        assert r.status_code == 422, role


async def test_role_change_and_last_admin_protection(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    await register_verified(client, mail, "m@example.com", "M Org")
    await add_member("m@example.com", "owner@example.com", "viewer")
    owner_id = (await client.get("/auth/me", headers=h)).json()["id"]
    mid = (await client.get("/auth/me", headers=await login_as(client, "m@example.com", "owner@example.com"))).json()["id"]
    r = await client.patch(f"/organizations/{oid}/members/{mid}", headers=h, json={"role": "developer"})
    assert r.status_code == 200 and r.json()["role"] == "developer"
    assert (await client.patch(f"/organizations/{oid}/members/{mid}", headers=h, json={"role": "super_admin"})).status_code == 422
    # owner / last admin cannot be demoted or removed
    assert (await client.patch(f"/organizations/{oid}/members/{owner_id}", headers=h, json={"role": "viewer"})).status_code == 403
    assert (await client.delete(f"/organizations/{oid}/members/{owner_id}", headers=h)).status_code == 403
    assert (await client.patch(f"/organizations/{oid}/members/{uuid.uuid4()}", headers=h, json={"role": "viewer"})).status_code == 404
    # promote m to admin, then the owner still can't be demoted but m (non-owner admin) can
    await client.patch(f"/organizations/{oid}/members/{mid}", headers=h, json={"role": "org_admin"})
    mh = await login_as(client, "m@example.com", "owner@example.com")
    assert (await client.patch(f"/organizations/{oid}/members/{mid}", headers=mh, json={"role": "viewer"})).status_code == 200
    assert (await client.delete(f"/organizations/{oid}/members/{mid}", headers=h)).status_code == 204
    # removed member loses access immediately
    assert (await client.get(f"/organizations/{oid}/members", headers=mh)).status_code == 403


async def test_last_admin_count_rule_independent_of_owner_rule(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    await register_verified(client, mail, "a2@example.com", "A2 Org")
    await add_member("a2@example.com", "owner@example.com", "org_admin")
    a2 = (await client.get("/auth/me", headers=await login_as(client, "a2@example.com", "owner@example.com"))).json()["id"]
    async with get_engine().begin() as c:  # a2 becomes the owner-less sole admin; original owner becomes a viewer
        await c.execute(text("update organizations set owner_id = (select id from users where email='a2@example.com') where id=:o"), {"o": oid})
        await c.execute(text("update organization_members set role_id=(select id from roles where name='viewer' and scope='organization') "
                             "where organization_id=:o and user_id <> :u"), {"o": oid, "u": a2})
        await c.execute(text("update organizations set owner_id = (select id from users where email='owner@example.com') where id=:o"), {"o": oid})
    h2 = await login_as(client, "a2@example.com", "owner@example.com")
    r = await client.delete(f"/organizations/{oid}/members/{a2}", headers=h2)
    assert r.status_code == 409 and "at least one" in r.json()["error"]["message"]
    assert (await client.patch(f"/organizations/{oid}/members/{a2}", headers=h2, json={"role": "viewer"})).status_code == 409


async def test_rbac_on_member_management(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    await register_verified(client, mail, "v@example.com", "V Org")
    await add_member("v@example.com", "owner@example.com", "developer")
    vh = await login_as(client, "v@example.com", "owner@example.com")
    assert (await client.get(f"/organizations/{oid}/members", headers=vh)).status_code == 200
    assert (await client.post(f"/organizations/{oid}/invitations", headers=vh, json={"email": "z@example.com"})).status_code == 403
    assert (await client.patch(f"/organizations/{oid}", headers=vh, json={"name": "Nope"})).status_code == 403
    assert (await client.post(f"/organizations/{oid}/workspaces", headers=vh, json={"name": "w"})).status_code == 403
    assert (await client.get(f"/organizations/{oid}/invitations", headers=vh)).status_code == 403


async def test_workspaces_crud(client, mail):
    h = await _setup(client, mail)
    oid = await _org_id(client, h)
    w = await client.post(f"/organizations/{oid}/workspaces", headers=h, json={"name": "Analytics", "description": "d"})
    assert w.status_code == 201
    wid = w.json()["id"]
    assert (await client.post(f"/organizations/{oid}/workspaces", headers=h, json={"name": "Analytics"})).status_code == 409
    assert (await client.put(f"/organizations/{oid}/workspaces/{wid}", headers=h, json={"name": "Data", "description": ""})).json()["name"] == "Data"
    assert [x["name"] for x in (await client.get(f"/organizations/{oid}/workspaces", headers=h)).json()] == ["Data"]
    assert (await client.delete(f"/organizations/{oid}/workspaces/{wid}", headers=h)).status_code == 204
    assert (await client.delete(f"/organizations/{oid}/workspaces/{wid}", headers=h)).status_code == 404


async def test_org_creation_requires_auth(client):
    assert (await client.post("/organizations", json={"name": "Nope"})).status_code == 401
