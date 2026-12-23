import pyotp
import pytest
from sqlalchemy import text

from app.db.session import get_engine
from tests.conftest import PASSWORD, bearer, login, register_verified


async def test_register_verify_login_me(client, mail):
    await register_verified(client, mail)
    r = await login(client)
    assert r.status_code == 200
    assert "refresh_token" in r.cookies and "refresh_token" not in r.text
    assert r.headers["cache-control"] == "no-store"
    me = await client.get("/auth/me", headers=bearer(r))
    body = me.json()
    assert me.status_code == 200 and body["email"] == "a@example.com" and body["email_verified"]
    assert body["organizations"][0]["role"] == "org_admin"
    assert "connection:create" in body["permissions"] and "admin:platform" not in body["permissions"]
    assert "password" not in me.text


async def test_password_is_stored_as_argon2id(client, mail):
    await register_verified(client, mail)
    async with get_engine().connect() as c:
        h = (await c.execute(text("select password_hash from users"))).scalar_one()
    assert h.startswith("$argon2id$") and PASSWORD not in h


async def test_cookie_is_httponly_and_scoped(client, mail):
    await register_verified(client, mail)
    r = await login(client)
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc and "path=/api/v1/auth" in sc


async def test_duplicate_email_conflict_case_insensitive(client, mail):
    await register_verified(client, mail)
    r = await client.post("/auth/register", json={"email": "A@Example.com", "password": PASSWORD, "full_name": "x"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"


@pytest.mark.parametrize("pw", ["short1A", "alllowercase123", "ALLUPPERCASE123", "NoDigitsHereAtAll"])
async def test_weak_passwords_rejected(client, pw):
    r = await client.post("/auth/register", json={"email": "w@example.com", "password": pw, "full_name": "x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_invalid_email_rejected(client):
    r = await client.post("/auth/register", json={"email": "nope", "password": PASSWORD, "full_name": "x"})
    assert r.status_code == 422


async def test_unverified_login_blocked(client, mail):
    await client.post("/auth/register", json={"email": "u@example.com", "password": PASSWORD, "full_name": "U"})
    assert (await login(client, "u@example.com")).status_code == 403


async def test_wrong_password_and_unknown_user_same_response(client, mail):
    await register_verified(client, mail)
    a = await login(client, password="Wrong-Password1")
    b = await login(client, email="ghost@example.com")
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


async def test_account_lockout_after_failures(client, mail):
    await register_verified(client, mail)
    for _ in range(5):
        assert (await login(client, password="Wrong-Password1")).status_code == 401
    assert (await login(client)).status_code == 401  # correct password but locked
    async with get_engine().begin() as c:
        await c.execute(text("update users set locked_until = now() - interval '1 minute'"))
    assert (await login(client)).status_code == 200


async def test_verification_token_single_use_and_invalid(client, mail):
    await client.post("/auth/register", json={"email": "v@example.com", "password": PASSWORD, "full_name": "V"})
    tok = mail.token_for("v@example.com")
    assert (await client.post("/auth/verify-email", json={"token": tok})).status_code == 200
    assert (await client.post("/auth/verify-email", json={"token": tok})).status_code == 400
    assert (await client.post("/auth/verify-email", json={"token": "bogus"})).status_code == 400


async def test_refresh_rotation_and_reuse_detection(client, mail):
    await register_verified(client, mail)
    r = await login(client)
    old = r.cookies["refresh_token"]
    r2 = await client.post("/auth/refresh")
    assert r2.status_code == 200
    new = client.cookies["refresh_token"]
    assert new != old
    # replay the old (already rotated) token -> family revoked
    client.cookies.clear()
    client.cookies.set("refresh_token", old, path="/api/v1/auth")
    assert (await client.post("/auth/refresh")).status_code == 401
    # the legitimately rotated token is now dead too
    client.cookies.clear()
    client.cookies.set("refresh_token", new, path="/api/v1/auth")
    assert (await client.post("/auth/refresh")).status_code == 401
    async with get_engine().connect() as c:
        n = (await c.execute(text("select count(*) from security_events where type='refresh_token_reuse'"))).scalar_one()
    assert n >= 1


async def test_refresh_without_cookie_and_garbage(client):
    assert (await client.post("/auth/refresh")).status_code == 401
    client.cookies.set("refresh_token", "garbage", path="/api/v1/auth")
    assert (await client.post("/auth/refresh")).status_code == 401


async def test_logout_revokes_refresh(client, mail):
    await register_verified(client, mail)
    r = await login(client)
    tok = r.cookies["refresh_token"]
    assert (await client.post("/auth/logout")).status_code == 204
    client.cookies.set("refresh_token", tok, path="/api/v1/auth")
    assert (await client.post("/auth/refresh")).status_code == 401


async def test_forgot_and_reset_password_flow(client, mail):
    await register_verified(client, mail)
    login_resp = await login(client)
    old_refresh = login_resp.cookies["refresh_token"]
    r = await client.post("/auth/forgot-password", json={"email": "a@example.com"})
    ghost = await client.post("/auth/forgot-password", json={"email": "ghost@example.com"})
    assert r.status_code == ghost.status_code == 202 and r.json() == ghost.json()
    assert not [m for m in mail.sent if m[0] == "ghost@example.com"]
    tok = mail.token_for("a@example.com")
    assert (await client.post("/auth/reset-password", json={"token": tok, "new_password": "weak"})).status_code == 422
    new_pw = "BrandNewPassw0rd"
    assert (await client.post("/auth/reset-password", json={"token": tok, "new_password": new_pw})).status_code == 200
    assert (await client.post("/auth/reset-password", json={"token": tok, "new_password": new_pw})).status_code == 400
    assert (await login(client)).status_code == 401
    assert (await login(client, password=new_pw)).status_code == 200
    client.cookies.clear()
    client.cookies.set("refresh_token", old_refresh, path="/api/v1/auth")
    assert (await client.post("/auth/refresh")).status_code == 401  # sessions revoked on reset


async def test_mfa_flow(client, mail):
    await register_verified(client, mail)
    r = await login(client)
    h = bearer(r)
    setup = await client.post("/auth/mfa/setup", headers=h)
    secret = setup.json()["secret"]
    assert (await client.post("/auth/mfa/verify", headers=h, json={"code": "000000"})).status_code == 400
    assert (await client.post("/auth/mfa/verify", headers=h, json={"code": pyotp.TOTP(secret).now()})).status_code == 200
    assert (await login(client)).status_code == 401  # code required now
    assert (await login(client, mfa_code="000000")).status_code == 401
    assert (await login(client, mfa_code=pyotp.TOTP(secret).now())).status_code == 200


async def test_audit_log_written_without_secrets(client, mail):
    await register_verified(client, mail)
    await login(client)
    async with get_engine().connect() as c:
        rows = (await c.execute(text("select action, metadata::text from audit_logs"))).all()
    actions = {a for a, _ in rows}
    assert {"auth.register", "auth.login", "auth.email_verified"} <= actions
    assert all(PASSWORD not in (m or "") for _, m in rows)


async def test_rate_limit_on_login(client, mail):
    from app.core import rate_limit
    rate_limit.ENABLED = True
    try:
        codes = [(await login(client, "x@example.com")).status_code for _ in range(12)]
    finally:
        rate_limit.ENABLED = False
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]
