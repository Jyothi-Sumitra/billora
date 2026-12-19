"""Add subscription_payment_requests table for manual plan payment verification.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-19 16:05:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def _has_table(table_name: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return table_name in insp.get_table_names()


def upgrade() -> None:
    if not _has_table("subscription_payment_requests"):
        op.create_table(
            "subscription_payment_requests",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
            sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("plan_id", sa.Integer(), sa.ForeignKey("subscription_plans.id"), nullable=False),
            sa.Column("billing_cycle", sa.String(length=20), nullable=False, server_default="MONTHLY"),
            sa.Column("amount_inr", sa.Numeric(12, 2), nullable=False, server_default="0"),
            sa.Column("payment_mode", sa.String(length=30), nullable=False, server_default="UPI"),
            sa.Column("payment_reference", sa.String(length=120), nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
            sa.Column("reviewed_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("review_notes", sa.Text(), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_sub_pay_req_biz_status", "subscription_payment_requests", ["business_id", "status"])
        op.create_index("ix_subscription_payment_requests_business_id", "subscription_payment_requests", ["business_id"])
        op.create_index("ix_subscription_payment_requests_status", "subscription_payment_requests", ["status"])


def downgrade() -> None:
    if _has_table("subscription_payment_requests"):
        op.drop_index("ix_subscription_payment_requests_status", table_name="subscription_payment_requests")
        op.drop_index("ix_subscription_payment_requests_business_id", table_name="subscription_payment_requests")
        op.drop_index("ix_sub_pay_req_biz_status", table_name="subscription_payment_requests")
        op.drop_table("subscription_payment_requests")
