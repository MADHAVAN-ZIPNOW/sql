"""ai chat messages (persisted AI assistant conversations)

Revision ID: e7a1c3f9aichat
Revises: c4d1a0e5mssql
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'e7a1c3f9aichat'
down_revision = 'c4d1a0e5mssql'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('ai_chat_messages',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('connection_id', sa.UUID(), nullable=False),
    sa.Column('role', sa.String(length=10), nullable=False),
    sa.Column('task', sa.String(length=10), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('question', sa.Text(), nullable=True),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.CheckConstraint("role in ('user','assistant')", name=op.f('ck_ai_chat_messages_role')),
    sa.ForeignKeyConstraint(['organization_id', 'connection_id'], ['database_connections.organization_id', 'database_connections.id'], name='fk_aichat_connection_org', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_ai_chat_messages_organization_id_organizations'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_ai_chat_messages_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ai_chat_messages'))
    )
    op.create_index('ix_aichat_org_user_conn_created', 'ai_chat_messages', ['organization_id', 'user_id', 'connection_id', 'created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_aichat_org_user_conn_created', table_name='ai_chat_messages')
    op.drop_table('ai_chat_messages')
