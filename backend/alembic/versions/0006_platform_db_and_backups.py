"""Add platform schema tables, backup history table, and auth provider columns.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-15 14:15:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("auth_provider", sa.String(length=30), nullable=False, server_default="email"))
    op.add_column("users", sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("google_sub", sa.String(length=120), nullable=True))
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(), nullable=True))
    op.create_index("ix_users_google_sub", "users", ["google_sub"])

    op.add_column("businesses", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("businesses", sa.Column("deleted_at", sa.DateTime(), nullable=True))

    op.create_table(
        "business_backups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False, server_default="Manual Snapshot"),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("encrypted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("record_counts", sa.Text(), nullable=False),
        sa.Column("snapshot_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_business_backups_biz_created", "business_backups", ["business_id", "created_at"])


def downgrade() -> None:
    op.drop_table("business_backups")
