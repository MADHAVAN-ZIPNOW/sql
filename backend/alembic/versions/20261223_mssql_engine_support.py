"""allow the 'mssql' engine on database connections

Revision ID: c4d1a0e5mssql
Revises: 9fb93be69e86
"""
from alembic import op

revision = 'c4d1a0e5mssql'
down_revision = '9fb93be69e86'
branch_labels = None
depends_on = None

CK = 'ck_database_connections_engine'


def upgrade() -> None:
    op.drop_constraint(op.f(CK), 'database_connections', type_='check')
    op.create_check_constraint(op.f(CK), 'database_connections', "engine in ('postgresql','mysql','mssql')")


def downgrade() -> None:
    op.execute("delete from database_connections where engine = 'mssql'")
    op.drop_constraint(op.f(CK), 'database_connections', type_='check')
    op.create_check_constraint(op.f(CK), 'database_connections', "engine in ('postgresql','mysql')")
