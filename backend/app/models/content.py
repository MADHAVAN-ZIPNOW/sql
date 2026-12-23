"""Query history, saved queries (folders, shares), dashboards and widgets (Stage 8)."""
import uuid
from datetime import datetime

from sqlalchemy import (Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text,
                        UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin
from app.models.identity import UUIDFK

_CONN_FK = ("organization_id", "connection_id"), ("database_connections.organization_id", "database_connections.id")


class QueryHistory(Base, IdMixin):
    """One row per execution attempt. Stores the SQL text the user ran, never any result data."""
    __tablename__ = "query_history"
    __table_args__ = (
        ForeignKeyConstraint(_CONN_FK[0], _CONN_FK[1], ondelete="CASCADE", name="fk_history_connection_org"),
        CheckConstraint("source in ('ai','manual')", name="source"),
        CheckConstraint("status in ('success','error','blocked','timeout')", name="status"),
        Index("ix_history_org_user_created", "organization_id", "user_id", text("created_at desc")),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="CASCADE"))
    connection_id: Mapped[uuid.UUID] = mapped_column(UUIDFK)
    question: Mapped[str | None] = mapped_column(Text)
    sql_text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")
    status: Mapped[str] = mapped_column(String(10))
    error_code: Mapped[str | None] = mapped_column(String(40))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    row_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SavedQueryFolder(Base, IdMixin, TimestampMixin):
    __tablename__ = "saved_query_folders"
    __table_args__ = (UniqueConstraint("organization_id", "id", name="uq_folder_org_id"),
                      ForeignKeyConstraint(["organization_id", "parent_id"], ["saved_query_folders.organization_id", "saved_query_folders.id"],
                                           name="fk_folder_parent_org"))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(UUIDFK)
    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="CASCADE"))


class SavedQuery(Base, IdMixin, TimestampMixin):
    __tablename__ = "saved_queries"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_saved_query_org_id"),
        ForeignKeyConstraint(_CONN_FK[0], _CONN_FK[1], ondelete="CASCADE", name="fk_saved_connection_org"),
        ForeignKeyConstraint(["organization_id", "folder_id"], ["saved_query_folders.organization_id", "saved_query_folders.id"],
                             name="fk_saved_folder_org"),
        CheckConstraint("visibility in ('private','shared','org')", name="visibility"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    folder_id: Mapped[uuid.UUID | None] = mapped_column(UUIDFK)
    author_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    connection_id: Mapped[uuid.UUID] = mapped_column(UUIDFK)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    sql_text: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list, server_default=text("'{}'"))
    visibility: Mapped[str] = mapped_column(String(10), default="private", server_default="private")


class SavedQueryShare(Base, IdMixin):
    __tablename__ = "saved_query_shares"
    __table_args__ = (UniqueConstraint("saved_query_id", "user_id"),)
    saved_query_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("saved_queries.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    can_edit: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class Dashboard(Base, IdMixin, TimestampMixin):
    __tablename__ = "dashboards"
    __table_args__ = (UniqueConstraint("organization_id", "id", name="uq_dashboard_org_id"), UniqueConstraint("organization_id", "name"))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(500), default="", server_default="")


class DashboardWidget(Base, IdMixin, TimestampMixin):
    __tablename__ = "dashboard_widgets"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "dashboard_id"], ["dashboards.organization_id", "dashboards.id"], ondelete="CASCADE",
                             name="fk_widget_dashboard_org"),
        ForeignKeyConstraint(["organization_id", "saved_query_id"], ["saved_queries.organization_id", "saved_queries.id"], ondelete="CASCADE",
                             name="fk_widget_query_org"),
        CheckConstraint("chart_type in ('bar','line','area','pie','number','table')", name="chart_type"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, index=True)
    dashboard_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, index=True)
    saved_query_id: Mapped[uuid.UUID] = mapped_column(UUIDFK)
    title: Mapped[str] = mapped_column(String(120))
    chart_type: Mapped[str] = mapped_column(String(10))
    chart_config: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class AIChatMessage(Base, IdMixin):
    """AI assistant conversation, one row per message, scoped to (organization, user, connection).

    'user' rows hold the question; 'assistant' rows hold the full structured answer in `result` (SQL text and notes only,
    never any query result data) so the chat can be replayed after a page change or a new login.
    """
    __tablename__ = "ai_chat_messages"
    __table_args__ = (
        ForeignKeyConstraint(_CONN_FK[0], _CONN_FK[1], ondelete="CASCADE", name="fk_aichat_connection_org"),
        CheckConstraint("role in ('user','assistant')", name="role"),
        Index("ix_aichat_org_user_conn_created", "organization_id", "user_id", "connection_id", "created_at"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUIDFK, ForeignKey("users.id", ondelete="CASCADE"))
    connection_id: Mapped[uuid.UUID] = mapped_column(UUIDFK)
    role: Mapped[str] = mapped_column(String(10))
    task: Mapped[str] = mapped_column(String(10))  # generate | explain | optimize | fix
    content: Mapped[str] = mapped_column(Text)  # the question (user) or the explanation (assistant)
    question: Mapped[str | None] = mapped_column(Text)  # the question an assistant answer responds to
    result: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
