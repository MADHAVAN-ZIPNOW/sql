"""seed roles, permissions and role_permissions

Revision ID: seed_rbac_0001
Revises: 0873c144c334
"""
import uuid

import sqlalchemy as sa
from alembic import op

from app.core.rbac import PERMISSIONS, ROLE_PERMISSIONS

revision = "seed_rbac_0001"
down_revision = "b91fe03f672b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    perm_ids = {}
    for code, desc in PERMISSIONS.items():
        pid = uuid.uuid4()
        perm_ids[code] = pid
        conn.execute(sa.text("INSERT INTO permissions (id, code, description) VALUES (:i,:c,:d)"),
                     {"i": pid, "c": code, "d": desc})
    for (name, scope), perms in ROLE_PERMISSIONS.items():
        rid = uuid.uuid4()
        conn.execute(sa.text("INSERT INTO roles (id, name, scope, is_system) VALUES (:i,:n,:s,true)"),
                     {"i": rid, "n": name, "s": scope})
        for code in perms:
            conn.execute(sa.text("INSERT INTO role_permissions (role_id, permission_id) VALUES (:r,:p)"),
                         {"r": rid, "p": perm_ids[code]})


def downgrade() -> None:
    for t in ("role_permissions", "roles", "permissions"):
        op.execute(f"DELETE FROM {t}")
