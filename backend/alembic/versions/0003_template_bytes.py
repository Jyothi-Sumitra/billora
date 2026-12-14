"""Store custom invoice template PDF bytes in PostgreSQL for serverless deployments.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoice_templates", sa.Column("template_bytes", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    op.drop_column("invoice_templates", "template_bytes")
