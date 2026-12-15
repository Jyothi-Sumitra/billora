"""Migrate UserRole to three strict roles: DEVELOPER, ADMIN, ACCOUNTANT.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-15 17:30:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'DEVELOPER'")
        op.execute("UPDATE users SET role = 'ADMIN' WHERE role::text = 'OWNER'")
        op.execute("UPDATE users SET role = 'ACCOUNTANT' WHERE role::text IN ('STAFF', 'VIEWER')")


def downgrade() -> None:
    pass
