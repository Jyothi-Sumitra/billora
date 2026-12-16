"""Add Phase 7 background jobs, execution history, and notification outbox tables.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-16 23:10:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    schema = "platform" if bind.dialect.name == "postgresql" else None
    if schema:
        op.execute("CREATE SCHEMA IF NOT EXISTS platform")

    op.create_table(
        "background_jobs",
        sa.Column("job_key", sa.String(length=80), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("job_type", sa.String(length=60), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("cron_expression", sa.String(length=60), nullable=False, server_default="*/15 * * * *"),
        sa.Column("interval_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("timezone", sa.String(length=60), nullable=False, server_default="Asia/Kolkata"),
        sa.Column("is_paused", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("next_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_status", sa.String(length=30), nullable=False, server_default="IDLE"),
        sa.Column("last_duration_ms", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lock_token", sa.String(length=64), nullable=True),
        sa.Column("lock_expires_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        schema=schema,
    )
    op.create_index("ix_background_jobs_next_run_at", "background_jobs", ["next_run_at"], schema=schema)

    op.create_table(
        "background_job_executions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_key", sa.String(length=80), nullable=False),
        sa.Column("trigger_source", sa.String(length=30), nullable=False, server_default="CRON"),
        sa.Column("triggered_by_user_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=120), nullable=True, unique=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="RUNNING"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("started_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("summary_json", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(), nullable=True),
        schema=schema,
    )
    op.create_index("ix_bg_job_exec_job_key", "background_job_executions", ["job_key"], schema=schema)
    op.create_index("ix_bg_job_exec_started_at", "background_job_executions", ["started_at"], schema=schema)

    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), nullable=True),
        sa.Column("notification_type", sa.String(length=50), nullable=False),
        sa.Column("dedup_key", sa.String(length=180), nullable=False, unique=True),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("next_retry_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        schema=schema,
    )
    op.create_index("ix_notif_outbox_status_retry", "notification_outbox", ["status", "next_retry_at"], schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    schema = "platform" if bind.dialect.name == "postgresql" else None
    op.drop_index("ix_notif_outbox_status_retry", table_name="notification_outbox", schema=schema)
    op.drop_table("notification_outbox", schema=schema)
    op.drop_index("ix_bg_job_exec_started_at", table_name="background_job_executions", schema=schema)
    op.drop_index("ix_bg_job_exec_job_key", table_name="background_job_executions", schema=schema)
    op.drop_table("background_job_executions", schema=schema)
    op.drop_index("ix_background_jobs_next_run_at", table_name="background_jobs", schema=schema)
    op.drop_table("background_jobs", schema=schema)
