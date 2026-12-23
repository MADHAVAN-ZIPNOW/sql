"""Invitations, workspaces, external database connections (Stage 4)."""
import uuid
from datetime import datetime

from sqlalchemy import (Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint,
                        func, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin
from app.models.identity import UUIDFK


class OrganizationInvitation(Base, IdMixin, TimestampMixin):
    __tablename__ = "organization_invitations"
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(320))
    role_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("roles.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # at most one pending invitation per (org, email)
    __table_args__ = (Index("uq_invitation_pending", "organization_id", "email", unique=True,
                            postgresql_where=text("accepted_at is null and revoked_at is null")),)


class Workspace(Base, IdMixin, TimestampMixin):
    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(500), default="", server_default="")


class DatabaseConnection(Base, IdMixin, TimestampMixin):
    __tablename__ = "database_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "name"),
        UniqueConstraint("organization_id", "id", name="uq_connection_org_id"),  # target for composite FKs
        CheckConstraint("engine in ('postgresql','mysql','mssql')", name="engine"),
        CheckConstraint("ssl_mode in ('disable','require','verify-full')", name="ssl_mode"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUIDFK, ForeignKey("workspaces.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(120))
    engine: Mapped[str] = mapped_column(String(20))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    database_name: Mapped[str] = mapped_column(String(255))
    username: Mapped[str] = mapped_column(String(255))
    password_encrypted: Mapped[str] = mapped_column(Text)
    encryption_key_id: Mapped[str] = mapped_column(String(40))
    ssl_mode: Mapped[str] = mapped_column(String(20), default="require", server_default="require")
    allow_writes: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    max_rows: Mapped[int] = mapped_column(Integer, default=1000, server_default="1000")
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    status: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConnectionHealthCheck(Base, IdMixin):
    __tablename__ = "connection_health_checks"
    __table_args__ = (Index("ix_health_conn_checked", "connection_id", "checked_at"),)
    connection_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("database_connections.id", ondelete="CASCADE"))
    ok: Mapped[bool] = mapped_column(Boolean)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(40))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SchemaSnapshot(Base, IdMixin):
    """Latest introspected schema of a connection (cached so the explorer/AI never hit the customer DB per request)."""
    __tablename__ = "schema_snapshots"
    __table_args__ = (
        UniqueConstraint("connection_id"),
        # composite FK: a snapshot can only ever point at a connection of the SAME organization
        ForeignKeyConstraint(["organization_id", "connection_id"], ["database_connections.organization_id", "database_connections.id"],
                             ondelete="CASCADE", name="fk_snapshot_connection_org"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, index=True)
    connection_id: Mapped[uuid.UUID] = mapped_column(UUIDFK)
    schema_json: Mapped[dict] = mapped_column(JSONB)
    content_hash: Mapped[str] = mapped_column(String(64))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
