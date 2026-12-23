import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

_HOST_RE = re.compile(r"^[A-Za-z0-9._:\-\[\]]+$")
Engine = Literal["postgresql", "mysql", "mssql"]
SslMode = Literal["disable", "require", "verify-full"]
OrgRole = Literal["org_admin", "db_admin", "developer", "analyst", "viewer"]


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)


class OrganizationUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=200)


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    status: str


class RoleChange(BaseModel):
    role: OrgRole


class InviteCreate(BaseModel):
    email: EmailStr
    role: OrgRole = "viewer"


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    expires_at: datetime


class InviteAccept(BaseModel):
    token: str = Field(max_length=200)


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class WorkspaceOut(WorkspaceIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class ConnectionBase(BaseModel):
    engine: Engine
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    database_name: str = Field(min_length=1, max_length=255)
    username: str = Field(min_length=1, max_length=255)
    ssl_mode: SslMode = "require"

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        v = v.strip()
        if not _HOST_RE.match(v):
            raise ValueError("Host contains invalid characters")
        return v


class ConnectionTestIn(ConnectionBase):
    password: str = Field(max_length=500)


class ConnectionCreate(ConnectionTestIn):
    name: str = Field(min_length=1, max_length=120)
    workspace_id: uuid.UUID | None = None
    max_rows: int = Field(default=1000, ge=1, le=100_000)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    allow_writes: bool = False


class ConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database_name: str | None = Field(default=None, min_length=1, max_length=255)
    username: str | None = Field(default=None, min_length=1, max_length=255)
    password: str | None = Field(default=None, max_length=500)  # omit to keep the stored password
    ssl_mode: SslMode | None = None
    workspace_id: uuid.UUID | None = None
    max_rows: int | None = Field(default=None, ge=1, le=100_000)
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    allow_writes: bool | None = None

    @field_validator("host")
    @classmethod
    def _host(cls, v: str | None) -> str | None:
        if v is not None and not _HOST_RE.match(v.strip()):
            raise ValueError("Host contains invalid characters")
        return v.strip() if v else v


class ConnectionOut(BaseModel):
    """Response model. There is intentionally NO password / ciphertext / key-id field."""
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    engine: Engine
    host: str
    port: int
    database_name: str
    username: str
    ssl_mode: str
    workspace_id: uuid.UUID | None
    allow_writes: bool
    max_rows: int
    timeout_seconds: int
    status: str
    last_checked_at: datetime | None
    created_at: datetime


class ConnectionTestOut(BaseModel):
    ok: bool
    latency_ms: int | None
    server_version: str | None
    error_code: str | None
    message: str | None
    warnings: list[str]


class HealthOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    ok: bool
    latency_ms: int | None
    error_code: str | None
    checked_at: datetime


class SchemaOut(BaseModel):
    connection_id: uuid.UUID
    captured_at: datetime
    content_hash: str
    schema_: dict = Field(alias="schema")

    model_config = ConfigDict(populate_by_name=True)
