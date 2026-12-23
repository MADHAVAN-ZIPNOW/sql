import re
import uuid

from pydantic import BaseModel, EmailStr, Field, field_validator


def _strong(p: str) -> str:
    if not (re.search(r"[a-z]", p) and re.search(r"[A-Z]", p) and re.search(r"\d", p)):
        raise ValueError("Password must contain upper-case, lower-case letters and a digit")
    return p


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    organization_name: str | None = Field(default=None, min_length=2, max_length=200)
    _v = field_validator("password")(_strong)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)
    mfa_code: str | None = Field(default=None, max_length=10)
    organization_id: uuid.UUID | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class VerifyEmailRequest(BaseModel):
    token: str = Field(max_length=200)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(max_length=200)
    new_password: str = Field(min_length=10, max_length=128)
    _v = field_validator("new_password")(_strong)


class MfaSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MfaVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=6)


class OrgOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: str


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    email_verified: bool
    mfa_enabled: bool
    is_super_admin: bool
    active_organization_id: uuid.UUID | None
    organizations: list[OrgOut]
    permissions: list[str]


class MessageResponse(BaseModel):
    message: str


class SwitchOrgRequest(BaseModel):
    organization_id: uuid.UUID
