"""Add overdue_alert_days setting to business_settings.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-19 15:15:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def _has_column(table_name: str, column_name: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return any(col["name"] == column_name for col in insp.get_columns(table_name))


def upgrade() -> None:
    if not _has_column("business_settings", "overdue_alert_days"):
        op.add_column(
            "business_settings",
            sa.Column("overdue_alert_days", sa.Integer(), nullable=False, server_default="30"),
        )


def downgrade() -> None:
    if _has_column("business_settings", "overdue_alert_days"):
        op.drop_column("business_settings", "overdue_alert_days")
