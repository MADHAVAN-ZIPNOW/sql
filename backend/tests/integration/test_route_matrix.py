"""Generated authorization matrix: every route is either deliberately public, authenticated-only, or guarded by a named permission.

A NEW endpoint fails these tests until it is classified here, so it cannot silently ship unprotected.
"""
import importlib
import inspect
import pkgutil
import re
import uuid

import pytest
from fastapi.routing import APIRoute

from app.api import deps
from app.api.v1 import endpoints
from app.core.rbac import ROLE_PERMISSIONS
from tests.conftest import add_member, login_as, register_verified

PREFIX = "/api/v1"
PUBLIC = {
    ("POST", "/auth/register"), ("POST", "/auth/login"), ("POST", "/auth/refresh"), ("POST", "/auth/logout"),
    ("POST", "/auth/verify-email"), ("POST", "/auth/forgot-password"), ("POST", "/auth/reset-password"),
    ("GET", "/health/live"), ("GET", "/health/ready"),
}
AUTHENTICATED_ONLY = {  # any signed-in user; the service layer scopes the result to that user / membership
    ("GET", "/auth/me"), ("POST", "/auth/mfa/setup"), ("POST", "/auth/mfa/verify"), ("POST", "/auth/switch-org"),
    ("POST", "/organizations"), ("POST", "/invitations/accept"),
}


def _calls(dep, out):
    for d in dep.dependencies:
        out.append(d.call)
        _calls(d, out)
    return out


def _perm_of(call) -> str | None:
    name = getattr(call, "__qualname__", "")
    if name.startswith("require_permission."):
        return dict(zip(call.__code__.co_freevars, (c.cell_contents for c in call.__closure__)))["code"]
    if name.startswith("require_org_permission."):
        return _perm_of(inspect.signature(call).parameters["ctx"].default.dependency)  # the wrapped require_permission(...)
    return None


def all_routes() -> list[tuple[str, str, str | None, bool]]:
    """(method, path, permission, authenticated) for every API route of every endpoint module."""
    out = []
    for m in pkgutil.iter_modules(endpoints.__path__):
        router = importlib.import_module(f"app.api.v1.endpoints.{m.name}").router
        for r in router.routes:
            assert isinstance(r, APIRoute), r
            cs = _calls(r.dependant, [])
            perms = {p for c in cs if (p := _perm_of(c))}
            authed = deps.get_auth_context in cs or bool(perms)
            assert len(perms) <= 1, f"{r.path} has several permission guards"
            for method in sorted(r.methods - {"HEAD", "OPTIONS"}):
                out.append((method, r.path, next(iter(perms), None), authed))
    return out


ROUTES = all_routes()
# Routes that check a SECOND permission inside the handler (data they expose is more sensitive than the route guard implies).
EXTRA_PERMISSION = {("GET", "/analytics/query-monitor"): "history:read_all"}


def test_every_route_is_classified():
    assert len(ROUTES) > 60  # the enumeration really found the API
    for method, path, perm, authed in ROUTES:
        key = (method, path)
        if perm:
            assert authed and key not in PUBLIC and key not in AUTHENTICATED_ONLY, key
        elif authed:
            assert key in AUTHENTICATED_ONLY, f"{key} requires login but no permission: add a permission guard or list it as authenticated-only"
        else:
            assert key in PUBLIC, f"{key} is reachable WITHOUT authentication: guard it or list it as public on purpose"
    # the allow-lists must not rot: every entry names a real route
    real = {(m, p) for m, p, _, _ in ROUTES}
    assert PUBLIC <= real and AUTHENTICATED_ONLY <= real, (PUBLIC | AUTHENTICATED_ONLY) - real


def _url(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda m: str(uuid.uuid4()), path)


PROTECTED = [(m, p, perm) for m, p, perm, authed in ROUTES if authed]


@pytest.mark.parametrize("method,path,perm", PROTECTED, ids=[f"{m} {p}" for m, p, _ in PROTECTED])
async def test_anonymous_and_garbage_tokens_are_rejected(client, method, path, perm):
    for headers in ({}, {"Authorization": "Bearer not-a-token"}):
        r = await client.request(method, _url(path), headers=headers, json={} if method in ("POST", "PUT", "PATCH") else None)
        assert r.status_code == 401, (method, path, headers, r.status_code, r.text)


GUARDED = [(m, p, perm) for m, p, perm, _ in ROUTES if perm]


async def test_a_viewer_gets_403_exactly_where_the_permission_is_missing(client, mail):
    await register_verified(client, mail, "owner@example.com", "Acme")
    await register_verified(client, mail, "viewer@example.com", "ViewerOrg")
    await add_member("viewer@example.com", "owner@example.com", "viewer")
    h = await login_as(client, "viewer@example.com", "owner@example.com")
    allowed = ROLE_PERMISSIONS[("viewer", "organization")]
    assert "query:execute" not in allowed and "audit:read" not in allowed  # the matrix below is meaningful
    checked_denied = checked_allowed = 0
    for method, path, perm in GUARDED:
        r = await client.request(method, _url(path), headers=h, json={} if method in ("POST", "PUT", "PATCH") else None)
        needed = {perm, EXTRA_PERMISSION.get((method, path), perm)}
        if needed <= allowed:
            assert r.status_code != 403, (method, path, perm, r.status_code, r.text)  # may be 404/422 for the dummy ids: not a denial
            checked_allowed += 1
        else:
            assert r.status_code == 403, (method, path, perm, r.status_code, r.text)
            checked_denied += 1
    assert checked_denied > 30 and checked_allowed > 5, (checked_denied, checked_allowed)
    assert {k for k in EXTRA_PERMISSION} <= {(m, p) for m, p, _ in GUARDED}
