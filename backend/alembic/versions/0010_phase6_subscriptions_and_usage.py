"""Add Phase 6 subscription entitlements, grace periods, usage index, and notification dedup table.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-16 22:45:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_invoices_biz_status_created", "invoices", ["business_id", "status", "created_at"])

    op.add_column("subscription_plans", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("subscription_plans", sa.Column("trial_days", sa.Integer(), nullable=False, server_default="14"))
    op.add_column("subscription_plans", sa.Column("grace_period_days", sa.Integer(), nullable=False, server_default="7"))
    op.add_column("subscription_plans", sa.Column("max_customers", sa.Integer(), nullable=True))
    op.add_column("subscription_plans", sa.Column("max_products", sa.Integer(), nullable=True))
    op.add_column("subscription_plans", sa.Column("max_storage_mb", sa.Integer(), nullable=True))

    op.add_column("business_subscriptions", sa.Column("grace_ends_at", sa.DateTime(), nullable=True))
    op.add_column("business_subscriptions", sa.Column("past_due_since", sa.DateTime(), nullable=True))
    op.add_column("business_subscriptions", sa.Column("cancelled_at", sa.DateTime(), nullable=True))
    op.add_column("business_subscriptions", sa.Column("suspended_at", sa.DateTime(), nullable=True))
    op.add_column("business_subscriptions", sa.Column("notes", sa.Text(), nullable=True))

    op.create_table(
        "subscription_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("notification_type", sa.String(length=40), nullable=False),
        sa.Column("dedup_key", sa.String(length=120), nullable=False),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("business_id", "dedup_key", name="uq_sub_notif_biz_dedup"),
    )
    op.create_index("ix_sub_notif_biz_type", "subscription_notifications", ["business_id", "notification_type"])


def downgrade() -> None:
    op.drop_index("ix_sub_notif_biz_type", table_name="subscription_notifications")
    op.drop_table("subscription_notifications")

    op.drop_column("business_subscriptions", "notes")
    op.drop_column("business_subscriptions", "suspended_at")
    op.drop_column("business_subscriptions", "cancelled_at")
    op.drop_column("business_subscriptions", "past_due_since")
    op.drop_column("business_subscriptions", "grace_ends_at")

    op.drop_column("subscription_plans", "max_storage_mb")
    op.drop_column("subscription_plans", "max_products")
    op.drop_column("subscription_plans", "max_customers")
    op.drop_column("subscription_plans", "grace_period_days")
    op.drop_column("subscription_plans", "trial_days")
    op.drop_column("subscription_plans", "description")

    op.drop_index("ix_invoices_biz_status_created", table_name="invoices")
