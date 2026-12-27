from fastapi import APIRouter, Depends, Request, Response, status

from app.api.deps import AuthContext, get_auth_context, get_auth_service
from app.core.config import get_settings
from app.core.errors import PermissionDenied
from app.core.rate_limit import client_ip, limit
from app.schemas.auth import (ForgotPasswordRequest, LoginRequest, MeResponse, MessageResponse, MfaSetupResponse,
                              MfaVerifyRequest, RegisterRequest, ResetPasswordRequest, SwitchOrgRequest, TokenResponse,
                              VerifyEmailRequest)
from app.services.auth import AuthService, Session

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "refresh_token"


def _password_only() -> None:
    if not get_settings().password_login:
        raise PermissionDenied("Sign in with Microsoft")


def _set_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(COOKIE, token, max_age=s.refresh_token_days * 86400, httponly=True, secure=s.cookie_secure,
                    samesite="strict", path="/api/v1/auth")


def _token_response(resp: Response, sess: Session) -> TokenResponse:
    _set_cookie(resp, sess.refresh_token)
    resp.headers["Cache-Control"] = "no-store"
    return TokenResponse(access_token=sess.access_token, expires_in=sess.expires_in)


def _meta(request: Request) -> tuple[str | None, str | None]:
    return client_ip(request), request.headers.get("user-agent")


@router.post("/register", response_model=MessageResponse, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(_password_only), Depends(limit("register", 10, 3600))])
async def register(body: RegisterRequest, svc: AuthService = Depends(get_auth_service)):
    await svc.register(body.email, body.password, body.full_name, body.organization_name)
    return MessageResponse(message="Registered. Please verify your email.")


@router.post("/verify-email", response_model=MessageResponse, dependencies=[Depends(_password_only), Depends(limit("verify", 20, 3600))])
async def verify_email(body: VerifyEmailRequest, svc: AuthService = Depends(get_auth_service)):
    await svc.verify_email(body.token)
    return MessageResponse(message="Email verified")


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(_password_only), Depends(limit("login", 10, 60))])
async def login(body: LoginRequest, request: Request, response: Response, svc: AuthService = Depends(get_auth_service)):
    ip, ua = _meta(request)
    sess = await svc.login(body.email, body.password, body.mfa_code, body.organization_id, ip, ua)
    return _token_response(response, sess)


@router.post("/refresh", response_model=TokenResponse, dependencies=[Depends(limit("refresh", 30, 60))])
async def refresh(request: Request, response: Response, svc: AuthService = Depends(get_auth_service)):
    ip, ua = _meta(request)
    try:
        sess = await svc.refresh(request.cookies.get(COOKIE), ip, ua)
    except Exception:
        response.delete_cookie(COOKIE, path="/api/v1/auth")
        raise
    return _token_response(response, sess)


@router.post("/switch-org", response_model=TokenResponse, dependencies=[Depends(limit("switch", 30, 60))])
async def switch_org(body: SwitchOrgRequest, request: Request, response: Response, ctx: AuthContext = Depends(get_auth_context),
                     svc: AuthService = Depends(get_auth_service)):
    ip, ua = _meta(request)
    return _token_response(response, await svc.switch_org(request.cookies.get(COOKIE), ctx.user, body.organization_id, ip, ua))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, svc: AuthService = Depends(get_auth_service)):
    await svc.logout(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/api/v1/auth")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/forgot-password", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED,
             dependencies=[Depends(_password_only), Depends(limit("forgot", 5, 3600))])
async def forgot_password(body: ForgotPasswordRequest, svc: AuthService = Depends(get_auth_service)):
    await svc.forgot_password(body.email)
    return MessageResponse(message="If the account exists, a reset email has been sent.")


@router.post("/reset-password", response_model=MessageResponse, dependencies=[Depends(_password_only), Depends(limit("reset", 10, 3600))])
async def reset_password(body: ResetPasswordRequest, svc: AuthService = Depends(get_auth_service)):
    await svc.reset_password(body.token, body.new_password)
    return MessageResponse(message="Password updated")


@router.get("/me", response_model=MeResponse)
async def me(ctx: AuthContext = Depends(get_auth_context), svc: AuthService = Depends(get_auth_service)):
    return await svc.me(ctx.user, ctx.org_id)


@router.post("/mfa/setup", response_model=MfaSetupResponse)
async def mfa_setup(ctx: AuthContext = Depends(get_auth_context), svc: AuthService = Depends(get_auth_service)):
    secret, uri = await svc.mfa_setup(ctx.user)
    return MfaSetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/mfa/verify", response_model=MessageResponse, dependencies=[Depends(limit("mfa", 10, 60))])
async def mfa_verify(body: MfaVerifyRequest, ctx: AuthContext = Depends(get_auth_context),
                     svc: AuthService = Depends(get_auth_service)):
    await svc.mfa_verify(ctx.user, body.code)
    return MessageResponse(message="MFA enabled")
