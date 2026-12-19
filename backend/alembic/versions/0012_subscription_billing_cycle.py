"""Add billing_cycle (MONTHLY / ANNUAL) to business_subscriptions and subscription_history.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-18 01:05:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def _has_column(table_name: str, column_name: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return any(col["name"] == column_name for col in insp.get_columns(table_name))


def upgrade() -> None:
    if not _has_column("business_subscriptions", "billing_cycle"):
        op.add_column(
            "business_subscriptions",
            sa.Column("billing_cycle", sa.String(length=20), nullable=False, server_default="MONTHLY"),
        )
    if not _has_column("subscription_history", "billing_cycle"):
        op.add_column(
            "subscription_history",
            sa.Column("billing_cycle", sa.String(length=20), nullable=True),
        )


def downgrade() -> None:
    if _has_column("subscription_history", "billing_cycle"):
        op.drop_column("subscription_history", "billing_cycle")
    if _has_column("business_subscriptions", "billing_cycle"):
        op.drop_column("business_subscriptions", "billing_cycle")
