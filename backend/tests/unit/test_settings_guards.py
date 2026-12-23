import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE = dict(database_url="postgresql+asyncpg://u:p@h/d", jwt_secret="x" * 40, encryption_key="y" * 44)


SMTP = dict(email_backend="smtp", smtp_host="mail.example.com")


def make(**kw) -> Settings:
    return Settings(_env_file=None, **BASE, **kw)


def test_production_cannot_disable_rate_limits():
    with pytest.raises(ValidationError, match="RATE_LIMIT_ENABLED"):
        make(app_env="production", rate_limit_enabled=False, billing_allow_unpaid_upgrades=False, **SMTP)


def test_production_cannot_hand_out_paid_plans_for_free():
    with pytest.raises(ValidationError, match="BILLING_ALLOW_UNPAID_UPGRADES"):
        make(app_env="production", **SMTP)  # the dev default (true) is refused


def test_production_with_safe_values_is_fine_and_dev_keeps_its_defaults():
    ok = make(app_env="production", billing_allow_unpaid_upgrades=False, **SMTP)
    assert ok.rate_limit_enabled is True
    dev = make()
    assert dev.rate_limit_enabled and dev.billing_allow_unpaid_upgrades


async def test_limiter_honours_the_switch(monkeypatch):
    from starlette.requests import Request
    from app.core import rate_limit
    from app.core.config import get_settings
    from app.core.errors import RateLimited

    rate_limit.reset()
    rate_limit.ENABLED = True
    dep = rate_limit.limit("t", 1, 60)
    req = Request({"type": "http", "client": ("1.2.3.4", 1), "headers": [], "method": "GET", "path": "/"})
    await dep(req)
    with pytest.raises(RateLimited):
        await dep(req)
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)
    await dep(req)  # off: no longer limited
    rate_limit.reset()
    rate_limit.ENABLED = False  # conftest runs the suite with the limiter off


def _req(xff: str | None, peer: str = "10.0.0.9"):
    from starlette.requests import Request
    headers = [(b"x-forwarded-for", xff.encode())] if xff is not None else []
    return Request({"type": "http", "client": (peer, 1), "headers": headers, "method": "GET", "path": "/"})


def test_client_ip_ignores_forwarded_for_unless_proxies_are_trusted():
    from app.core.rate_limit import client_ip
    forged = "6.6.6.6, 1.2.3.4"
    assert client_ip(_req(forged), hops=0) == "10.0.0.9"  # no trusted proxy: the header is attacker-controlled


def test_client_ip_counts_trusted_hops_from_the_right():
    from app.core.rate_limit import client_ip
    # caller forged "6.6.6.6"; the real client 1.2.3.4 was appended by our first proxy, that proxy's address by the second
    assert client_ip(_req("6.6.6.6, 1.2.3.4"), hops=1) == "1.2.3.4"
    assert client_ip(_req("6.6.6.6, 1.2.3.4, 10.1.1.1"), hops=2) == "1.2.3.4"
    # configuring MORE hops than really exist trusts caller-supplied entries: that misconfiguration is forgeable by design
    assert client_ip(_req("6.6.6.6, 1.2.3.4, 10.1.1.1"), hops=3) == "6.6.6.6"
    assert client_ip(_req("6.6.6.6, 1.2.3.4, 10.1.1.1, 10.2.2.2"), hops=3) == "1.2.3.4"


def test_client_ip_falls_back_to_the_peer_when_the_header_is_missing_or_short():
    from app.core.rate_limit import client_ip
    assert client_ip(_req(None), hops=2) == "10.0.0.9"
    assert client_ip(_req("1.2.3.4"), hops=2) == "10.0.0.9"  # fewer entries than trusted hops: do not guess
    assert client_ip(_req(" , "), hops=1) == "10.0.0.9"


def test_production_refuses_the_log_email_backend():
    with pytest.raises(ValidationError, match="EMAIL_BACKEND=smtp"):
        make(app_env="production", billing_allow_unpaid_upgrades=False)  # default backend is `log`
    with pytest.raises(ValidationError, match="SMTP_HOST"):
        make(app_env="production", billing_allow_unpaid_upgrades=False, email_backend="smtp")


def test_production_refuses_subscription_llm_provider():
    with pytest.raises(ValidationError, match="LLM_PROVIDER"):
        make(app_env="production", billing_allow_unpaid_upgrades=False, llm_provider="claude_subscription", **SMTP)
