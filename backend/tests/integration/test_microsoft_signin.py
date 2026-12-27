import time
from urllib.parse import parse_qs, urlsplit

import pytest

from app.api.v1.endpoints import microsoft
from app.core.config import Settings, get_settings


@pytest.fixture
def sso(monkeypatch):
    s = get_settings()
    for key, value in {"azure_tenant_id": "tid", "azure_client_id": "cid", "azure_client_secret": "sec",
                       "allowed_users": "Monika@x.com, m@x.com", "password_login": False}.items():
        monkeypatch.setattr(s, key, value)

    def person(email, **over):
        claims = {"aud": "cid", "tid": "tid", "exp": time.time() + 60, "preferred_username": email, "name": "Some One", **over}

        async def fake(code, verifier):
            return {"nonce": person.nonce, **claims}
        monkeypatch.setattr(microsoft, "exchange_code", fake)
    return person


async def _sign_in(client, person, state=None):
    start = await client.get("/auth/microsoft/login")
    q = parse_qs(urlsplit(start.headers["location"]).query)
    person.nonce = q["nonce"][0]
    return await client.get("/auth/microsoft/callback", params={"code": "c", "state": state or q["state"][0]})


async def test_allowed_people_share_one_workspace(client, sso):
    orgs = []
    for email in ("monika@x.com", "m@x.com", "monika@x.com"):
        client.cookies.clear()
        sso(email)
        r = await _sign_in(client, sso)
        assert r.status_code == 302 and r.headers["location"] == "/"
        token = (await client.post("/auth/refresh")).json()["access_token"]
        me = (await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
        assert me["email"] == email
        orgs.append(me["active_organization_id"])
    assert len(set(orgs)) == 1


@pytest.mark.parametrize("over,state,error", [
    ({"preferred_username": "stranger@x.com"}, None, "denied"), ({"aud": "other"}, None, "failed"),
    ({"tid": "other"}, None, "failed"), ({"exp": 1}, None, "failed"), ({"nonce": "other"}, None, "failed"), ({}, "wrong", "failed")])
async def test_refused(client, sso, over, state, error):
    sso("monika@x.com", **over)
    r = await _sign_in(client, sso, state)
    assert r.headers["location"] == f"/login?error={error}"
    assert (await client.post("/auth/refresh")).status_code == 401


async def test_passwords_and_sign_up_are_closed(client, sso):
    body = {"email": "a@x.com", "password": "Str0ngPassw0rd!", "full_name": "A"}
    assert (await client.post("/auth/register", json=body)).status_code == 403
    assert (await client.post("/auth/login", json=body)).status_code == 403


def test_subscription_in_production_needs_microsoft_only():
    base = dict(_env_file=None, app_env="production", database_url="postgresql://u:p@h/d", jwt_secret="x" * 32,
                encryption_key="y" * 32, billing_allow_unpaid_upgrades=False, llm_provider="claude_subscription",
                allow_subscription_in_production=True, email_backend="log")
    ok = Settings(**base, password_login=False, azure_tenant_id="t", azure_client_id="c", azure_client_secret="s", allowed_users="a@x.com")
    assert ok.database_url.startswith("postgresql+asyncpg://")
    with pytest.raises(ValueError):
        Settings(**base, password_login=True)
