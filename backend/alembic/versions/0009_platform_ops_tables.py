"""Add platform_configs and platform_error_events tables for Developer Platform Operations.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-16 22:25:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    schema = "platform" if bind.dialect.name == "postgresql" else None
    if schema:
        op.execute("CREATE SCHEMA IF NOT EXISTS platform")

    op.create_table(
        "platform_configs",
        sa.Column("key", sa.String(length=80), primary_key=True),
        sa.Column("value_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        schema=schema,
    )
    op.create_table(
        "platform_error_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=False, server_default="500"),
        sa.Column("error_type", sa.String(length=100), nullable=False, server_default="Exception"),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        schema=schema,
    )
    op.create_index("ix_platform_error_events_source", "platform_error_events", ["source"], schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    schema = "platform" if bind.dialect.name == "postgresql" else None
    op.drop_index("ix_platform_error_events_source", table_name="platform_error_events", schema=schema)
    op.drop_table("platform_error_events", schema=schema)
    op.drop_table("platform_configs", schema=schema)
