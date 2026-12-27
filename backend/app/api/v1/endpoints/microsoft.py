"""Sign in with Microsoft (authorization code + PKCE). Only the addresses in ALLOWED_USERS get in."""
import base64
import hashlib
import json
import logging
import secrets
import time
import uuid

import httpx
import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from app.api.deps import get_auth_service
from app.api.v1.endpoints.auth import _meta, _set_cookie
from app.core.config import get_settings
from app.core.errors import NotFound
from app.core.rate_limit import limit
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger("app.auth")
FLOW_COOKIE, FLOW_PATH = "ms_flow", "/api/v1/auth/microsoft"


@router.get("/config")
async def config():
    s = get_settings()
    return {"microsoft": s.microsoft_enabled, "password": s.password_login}


def _authority() -> str:
    return f"https://login.microsoftonline.com/{get_settings().azure_tenant_id}/oauth2/v2.0"


def _redirect_uri() -> str:
    return get_settings().frontend_url.rstrip("/") + "/api/v1/auth/microsoft/callback"


async def exchange_code(code: str, verifier: str) -> dict:
    """Swap the code for an ID token and return its claims. The token comes straight from Microsoft over TLS."""
    s = get_settings()
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.post(f"{_authority()}/token", data={
            "client_id": s.azure_client_id, "client_secret": s.azure_client_secret, "grant_type": "authorization_code",
            "code": code, "redirect_uri": _redirect_uri(), "code_verifier": verifier})
    r.raise_for_status()
    part = r.json()["id_token"].split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


@router.get("/microsoft/login", dependencies=[Depends(limit("mslogin", 30, 60))])
async def microsoft_login():
    s = get_settings()
    if not s.microsoft_enabled:
        raise NotFound("Microsoft sign-in is not configured")
    flow = {"state": secrets.token_urlsafe(16), "nonce": secrets.token_urlsafe(16), "verifier": secrets.token_urlsafe(48),
            "exp": int(time.time()) + 600, "use": "ms_flow"}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(flow["verifier"].encode()).digest()).rstrip(b"=").decode()
    url = httpx.URL(f"{_authority()}/authorize", params={
        "client_id": s.azure_client_id, "response_type": "code", "redirect_uri": _redirect_uri(), "scope": "openid profile",
        "state": flow["state"], "nonce": flow["nonce"], "code_challenge": challenge, "code_challenge_method": "S256",
        "prompt": "select_account"})
    resp = RedirectResponse(str(url), status_code=302)
    # Lax, not strict: the browser must send it when Microsoft redirects back.
    resp.set_cookie(FLOW_COOKIE, jwt.encode(flow, s.jwt_secret, algorithm="HS256"), max_age=600, httponly=True,
                    secure=s.cookie_secure, samesite="lax", path=FLOW_PATH)
    return resp


def _back(error: str = "") -> RedirectResponse:
    resp = RedirectResponse("/login?error=" + error if error else "/", status_code=302)
    resp.delete_cookie(FLOW_COOKIE, path=FLOW_PATH)
    return resp


@router.get("/microsoft/callback", dependencies=[Depends(limit("mscallback", 30, 60))])
async def microsoft_callback(request: Request, code: str = "", state: str = "",
                             svc: AuthService = Depends(get_auth_service)):
    s = get_settings()
    if not s.microsoft_enabled:
        raise NotFound("Microsoft sign-in is not configured")
    try:
        flow = jwt.decode(request.cookies.get(FLOW_COOKIE, ""), s.jwt_secret, algorithms=["HS256"])
        if not code or flow.get("use") != "ms_flow" or not secrets.compare_digest(state, flow["state"]):
            return _back("failed")
        claims = await exchange_code(code, flow["verifier"])
    except (jwt.PyJWTError, httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("Microsoft sign-in failed: %s", type(e).__name__)
        return _back("failed")
    if (claims.get("aud") != s.azure_client_id or claims.get("tid") != s.azure_tenant_id
            or claims.get("nonce") != flow["nonce"] or claims.get("exp", 0) <= time.time()):
        return _back("failed")
    email = str(claims.get("preferred_username", "")).lower()
    if email not in s.allowed_user_list:
        return _back("denied")
    ip, ua = _meta(request)
    session = await svc.sso_login(email, str(claims.get("name") or email.split("@")[0]), ip, ua)
    if session is None:  # the account was switched off in the app
        return _back("denied")
    resp = _back()
    _set_cookie(resp, session.refresh_token)
    return resp
