"""Add role-based access control, active flag, and token versioning to users.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-15 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    userrole = sa.Enum("OWNER", "ADMIN", "ACCOUNTANT", "STAFF", "VIEWER", name="userrole")
    userrole.create(op.get_bind(), checkfirst=True)

    op.add_column("users", sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=True))
    op.add_column("users", sa.Column("role", userrole, nullable=False, server_default="OWNER"))
    op.add_column("users", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True))
    op.create_index("ix_users_business_id", "users", ["business_id"])

    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE users SET business_id = b.id, role = 'OWNER' "
            "FROM businesses b WHERE b.owner_id = users.id AND users.business_id IS NULL"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_users_business_id", table_name="users")
    op.drop_column("users", "created_by")
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "token_version")
    op.drop_column("users", "active")
    op.drop_column("users", "role")
    op.drop_column("users", "business_id")
    sa.Enum(name="userrole").drop(op.get_bind(), checkfirst=True)
