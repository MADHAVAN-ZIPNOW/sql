import os
import re
import subprocess
import sys

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://sqlassist:devpassword@127.0.0.1:55432/sqlassist_test")
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-123456"
os.environ["COOKIE_SECURE"] = "false"
os.environ["APP_ENV"] = "test"
os.environ["ENCRYPTION_KEY"] = "dGVzdC1lbmNyeXB0aW9uLWtleS0zMi1ieXRlcy0hISE="
os.environ["ALLOW_PRIVATE_DB_HOSTS"] = "true"

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from fastapi import APIRouter, Depends  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.api.deps import AuthContext, require_permission  # noqa: E402
from app.core import rate_limit  # noqa: E402
from app.db.session import get_engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.email import set_email_sender  # noqa: E402

_test_router = APIRouter(prefix="/api/v1/_test")


@_test_router.get("/org-update")
async def _org_update(_: AuthContext = Depends(require_permission("org:update"))):
    return {"ok": True}


app.include_router(_test_router)


class CapturingSender:
    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to, subject, body):
        self.sent.append((to, subject, body))

    def token_for(self, to: str) -> str:
        body = [b for t, _, b in self.sent if t == to][-1]
        m = re.search(r"token=(\S+)", body)  # verify/reset emails carry a link; invitations also repeat "token: <raw>"
        return m.group(1) if m else body.rsplit(": ", 1)[1]


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    """Rebuild the schema from Alembic migrations (this also verifies the migrations themselves)."""
    import asyncio
    from sqlalchemy.ext.asyncio import create_async_engine

    async def reset():
        eng = create_async_engine(os.environ["DATABASE_URL"])
        async with eng.begin() as c:
            await c.execute(text("drop schema public cascade"))
            await c.execute(text("create schema public"))
        await eng.dispose()

    asyncio.run(reset())
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)


@pytest_asyncio.fixture(autouse=True)
async def clean(migrated_db):
    rate_limit.reset()
    rate_limit.ENABLED = False
    yield
    async with get_engine().begin() as c:
        await c.execute(text("truncate users, organizations, audit_logs, security_events cascade"))


@pytest.fixture
def mail():
    s = CapturingSender()
    set_email_sender(s)
    return s


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as c:
        yield c


PASSWORD = "Str0ngPassw0rd!"


async def register_verified(client, mail, email="a@example.com", org="Acme"):
    r = await client.post("/auth/register", json={"email": email, "password": PASSWORD, "full_name": "Alice",
                                                  "organization_name": org})
    assert r.status_code == 201, r.text
    r = await client.post("/auth/verify-email", json={"token": mail.token_for(email)})
    assert r.status_code == 200, r.text


async def login(client, email="a@example.com", password=PASSWORD, **extra):
    return await client.post("/auth/login", json={"email": email, "password": password, **extra})


def bearer(resp):
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def add_member(email: str, org_owner_email: str, role: str):
    """Direct DB setup: make `email` a member of the org owned by `org_owner_email`."""
    async with get_engine().begin() as c:
        await c.execute(text("""insert into organization_members(organization_id, user_id, role_id)
            select o.id, u.id, r.id from organizations o join users ou on ou.id=o.owner_id and ou.email=:oe,
            users u, roles r where u.email=:e and r.name=:r and r.scope='organization'"""),
                        {"oe": org_owner_email, "e": email, "r": role})


async def login_as(client, email: str, owner_email: str | None = None):
    """Login; when owner_email is given, select that owner's organization."""
    extra = {}
    if owner_email:
        async with get_engine().connect() as c:
            oid = (await c.execute(text("select o.id from organizations o join users u on u.id=o.owner_id where u.email=:e"),
                                   {"e": owner_email})).scalar_one()
        extra["organization_id"] = str(oid)
    r = await login(client, email, **extra)
    assert r.status_code == 200, r.text
    return bearer(r)
