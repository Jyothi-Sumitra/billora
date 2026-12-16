"""Add multi-tenant memberships, invitations, platform_admins, subscriptions, and composite tenant FKs.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-15 21:20:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _drop_businesses_owner_unique(bind) -> None:
    insp = sa.inspect(bind)
    for uc in insp.get_unique_constraints("businesses"):
        if uc.get("column_names") == ["owner_id"] and uc.get("name"):
            op.drop_constraint(uc["name"], "businesses", type_="unique")
    if bind.dialect.name == "postgresql":
        rows = bind.execute(
            sa.text(
                "SELECT conname FROM pg_constraint "
                "WHERE conrelid = 'businesses'::regclass AND contype = 'u'"
            )
        ).fetchall()
        for (conname,) in rows:
            cols = bind.execute(
                sa.text(
                    "SELECT a.attname FROM pg_constraint c "
                    "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey) "
                    "WHERE c.conname = :name AND c.conrelid = 'businesses'::regclass"
                ),
                {"name": conname},
            ).fetchall()
            if [r[0] for r in cols] == ["owner_id"]:
                op.drop_constraint(conname, "businesses", type_="unique")


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if is_pg:
        business_status = postgresql.ENUM("ACTIVE", "SUSPENDED", "ARCHIVED", name="businessstatus", create_type=False)
        membership_role = postgresql.ENUM("ADMIN", "ACCOUNTANT", name="membershiprole", create_type=False)
        membership_status = postgresql.ENUM("ACTIVE", "DEACTIVATED", "REVOKED", name="membershipstatus", create_type=False)
        invitation_status = postgresql.ENUM("PENDING", "ACCEPTED", "EXPIRED", "REVOKED", "SEND_FAILED", name="invitationstatus", create_type=False)
        subscription_status = postgresql.ENUM("TRIALING", "ACTIVE", "PAST_DUE", "SUSPENDED", "CANCELLED", "LEGACY_EXEMPT", name="subscriptionstatus", create_type=False)
        for enum_obj in (business_status, membership_role, membership_status, invitation_status, subscription_status):
            enum_obj.create(bind, checkfirst=True)
    else:
        business_status = sa.Enum("ACTIVE", "SUSPENDED", "ARCHIVED", name="businessstatus")
        membership_role = sa.Enum("ADMIN", "ACCOUNTANT", name="membershiprole")
        membership_status = sa.Enum("ACTIVE", "DEACTIVATED", "REVOKED", name="membershipstatus")
        invitation_status = sa.Enum("PENDING", "ACCEPTED", "EXPIRED", "REVOKED", "SEND_FAILED", name="invitationstatus")
        subscription_status = sa.Enum("TRIALING", "ACTIVE", "PAST_DUE", "SUSPENDED", "CANCELLED", "LEGACY_EXEMPT", name="subscriptionstatus")

    # 1. Evolve businesses table cleanly
    _drop_businesses_owner_unique(bind)
    op.create_index("ix_businesses_owner_id", "businesses", ["owner_id"], unique=False)
    op.add_column("businesses", sa.Column("slug", sa.String(length=120), nullable=True))
    op.add_column("businesses", sa.Column("status", business_status, nullable=False, server_default="ACTIVE"))
    op.add_column("businesses", sa.Column("suspended_reason", sa.Text(), nullable=True))
    op.add_column("businesses", sa.Column("suspended_at", sa.DateTime(), nullable=True))
    op.create_index("ix_businesses_slug", "businesses", ["slug"], unique=True)
    if is_pg:
        op.execute(
            "UPDATE businesses SET status = CASE WHEN deleted_at IS NOT NULL OR active = FALSE "
            "THEN 'ARCHIVED'::businessstatus ELSE 'ACTIVE'::businessstatus END"
        )

    # 2. Strengthen invoice_items and child financial tables with tenant business_id + composite FKs
    op.add_column("invoice_items", sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=True))
    op.execute(
        "UPDATE invoice_items SET business_id = (SELECT invoices.business_id FROM invoices WHERE invoices.id = invoice_items.invoice_id)"
    )
    if is_pg:
        op.alter_column("invoice_items", "business_id", nullable=False)
    op.create_index("ix_invoice_items_business_id", "invoice_items", ["business_id"])

    if is_pg:
        op.create_unique_constraint("uq_customers_id_biz", "customers", ["id", "business_id"])
        op.create_unique_constraint("uq_invoices_id_biz", "invoices", ["id", "business_id"])
        op.create_unique_constraint("uq_payment_receipts_id_biz", "payment_receipts", ["id", "business_id"])

        op.create_foreign_key(
            "fk_invoice_item_invoice_biz", "invoice_items", "invoices", ["invoice_id", "business_id"], ["id", "business_id"]
        )
        op.create_foreign_key(
            "fk_opening_bal_cust_biz", "opening_balances", "customers", ["customer_id", "business_id"], ["id", "business_id"]
        )
        op.create_foreign_key(
            "fk_payment_cust_biz", "payment_receipts", "customers", ["customer_id", "business_id"], ["id", "business_id"]
        )
        op.create_foreign_key(
            "fk_alloc_payment_biz",
            "payment_allocations",
            "payment_receipts",
            ["payment_receipt_id", "business_id"],
            ["id", "business_id"],
        )
        op.create_foreign_key(
            "fk_alloc_invoice_biz", "payment_allocations", "invoices", ["invoice_id", "business_id"], ["id", "business_id"]
        )
        op.create_foreign_key(
            "fk_fin_adj_cust_biz", "financial_adjustments", "customers", ["customer_id", "business_id"], ["id", "business_id"]
        )
        op.create_foreign_key(
            "fk_cust_txn_cust_biz", "customer_transactions", "customers", ["customer_id", "business_id"], ["id", "business_id"]
        )
        op.create_foreign_key(
            "fk_cust_txn_invoice_biz", "customer_transactions", "invoices", ["invoice_id", "business_id"], ["id", "business_id"]
        )
        op.create_foreign_key(
            "fk_cust_txn_payment_biz",
            "customer_transactions",
            "payment_receipts",
            ["payment_receipt_id", "business_id"],
            ["id", "business_id"],
        )
        insp = sa.inspect(bind)
        existing_ucs = {uc["name"] for uc in insp.get_unique_constraints("customer_transactions")}
        if "uq_cust_txn_source_entry" in existing_ucs:
            op.drop_constraint("uq_cust_txn_source_entry", "customer_transactions", type_="unique")
        op.create_unique_constraint(
            "uq_cust_txn_biz_source_entry", "customer_transactions", ["business_id", "source_type", "source_id", "entry_type"]
        )

    # 3. Create platform_admins, permissions, role_permissions
    op.create_table(
        "platform_admins",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("mfa_enforced", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("provisioned_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "permissions",
        sa.Column("key", sa.String(length=80), primary_key=True),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
    )

    op.create_table(
        "role_permissions",
        sa.Column("role", membership_role, primary_key=True),
        sa.Column("permission_key", sa.String(length=80), sa.ForeignKey("permissions.key"), primary_key=True),
    )

    # 4. Create business_memberships, business_invitations, user_sessions, support_access_sessions
    op.create_table(
        "business_memberships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", membership_role, nullable=False, server_default="ACCOUNTANT"),
        sa.Column("status", membership_status, nullable=False, server_default="ACTIVE"),
        sa.Column("membership_token_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("permission_profile", sa.String(length=40), nullable=False, server_default="FIXED_V1"),
        sa.Column("custom_permissions_json", sa.Text(), nullable=True),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("joined_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("deactivated_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("business_id", "user_id", name="uq_membership_biz_user"),
    )
    op.create_index("ix_business_memberships_business_id", "business_memberships", ["business_id"])
    op.create_index("ix_business_memberships_user_id", "business_memberships", ["user_id"])
    op.create_index("ix_membership_user_status", "business_memberships", ["user_id", "status"])
    op.create_index("ix_membership_biz_role_status", "business_memberships", ["business_id", "role", "status"])

    op.create_table(
        "business_invitations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", membership_role, nullable=False, server_default="ACCOUNTANT"),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("status", invitation_status, nullable=False, server_default="PENDING"),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("accepted_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("resent_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sent_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role = 'ACCOUNTANT'", name="ck_invitation_accountant_only"),
    )
    op.create_index("ix_business_invitations_business_id", "business_invitations", ["business_id"])
    op.create_index("ix_business_invitations_email", "business_invitations", ["email"])
    op.create_index("ix_business_invitations_status", "business_invitations", ["status"])
    op.create_index("ix_business_invitations_token_hash", "business_invitations", ["token_hash"], unique=True)
    if is_pg:
        op.execute(
            "CREATE UNIQUE INDEX uq_invite_biz_email_pending "
            "ON business_invitations (business_id, lower(email)) WHERE status = 'PENDING'"
        )

    op.create_table(
        "user_sessions",
        sa.Column("jti", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=True),
        sa.Column("context_type", sa.String(length=20), nullable=False, server_default="BUSINESS"),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_business_id", "user_sessions", ["business_id"])
    op.create_index("ix_user_sessions_user_biz", "user_sessions", ["user_id", "business_id"])

    op.create_table(
        "support_access_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("developer_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_support_access_dev_biz", "support_access_sessions", ["developer_user_id", "business_id"])

    # 5. Create subscription readiness tables
    op.create_table(
        "subscription_plans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=40), nullable=False, unique=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("price_inr_monthly", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("price_inr_yearly", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("max_users", sa.Integer(), nullable=True),
        sa.Column("max_invoices_per_month", sa.Integer(), nullable=True),
        sa.Column("features_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "business_subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False, unique=True),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("subscription_plans.id"), nullable=False),
        sa.Column("status", subscription_status, nullable=False, server_default="LEGACY_EXEMPT"),
        sa.Column("trial_ends_at", sa.DateTime(), nullable=True),
        sa.Column("current_period_start", sa.DateTime(), nullable=True),
        sa.Column("current_period_end", sa.DateTime(), nullable=True),
        sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "subscription_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("subscription_plans.id"), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("effective_from", sa.DateTime(), nullable=True),
        sa.Column("effective_to", sa.DateTime(), nullable=True),
        sa.Column("payment_reference", sa.String(length=120), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_sub_hist_biz_created", "subscription_history", ["business_id", "created_at"])

    # 6. Platform schema ops tables (single PG DB; safe if schema already exists)
    if is_pg:
        op.execute("CREATE SCHEMA IF NOT EXISTS platform")
        op.create_table(
            "platform_audit_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("actor_user_id", sa.Integer(), nullable=True),
            sa.Column("actor_role", sa.String(length=40), nullable=True),
            sa.Column("target_business_id", sa.Integer(), nullable=True),
            sa.Column("action", sa.String(length=80), nullable=False),
            sa.Column("entity_type", sa.String(length=60), nullable=False),
            sa.Column("entity_id", sa.String(length=80), nullable=True),
            sa.Column("correlation_id", sa.String(length=64), nullable=True),
            sa.Column("details", sa.Text(), nullable=False),
            sa.Column("before_json", sa.Text(), nullable=True),
            sa.Column("after_json", sa.Text(), nullable=True),
            sa.Column("ip_address", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
            schema="platform",
        )
        op.create_table(
            "rate_limit_counters",
            sa.Column("bucket_key", sa.String(length=200), primary_key=True),
            sa.Column("window_start", sa.DateTime(), nullable=False),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("locked_until", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
            schema="platform",
        )
        op.create_table(
            "email_delivery_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("business_id", sa.Integer(), nullable=True),
            sa.Column("event_type", sa.String(length=40), nullable=False),
            sa.Column("recipient_email", sa.String(length=255), nullable=False),
            sa.Column("provider", sa.String(length=30), nullable=False),
            sa.Column("provider_message_id", sa.String(length=120), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("error_summary", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
            schema="platform",
        )

    # 7. Seed V1 Permissions, FREE_LEGACY plan, and backfill any existing memberships/platform admins
    from sqlalchemy.orm import Session
    from app.services.permissions import seed_permissions

    sess = Session(bind=bind)
    seed_permissions(sess)

    op.execute(
        sa.text(
            "INSERT INTO subscription_plans (code, name, price_inr_monthly, price_inr_yearly, features_json, active) "
            "SELECT 'FREE_LEGACY', 'Founder / Free Legacy', 0, 0, '{\"backups\": true, \"reports\": true}', TRUE "
            "WHERE NOT EXISTS (SELECT 1 FROM subscription_plans WHERE code = 'FREE_LEGACY')"
        )
    )
    if is_pg:
        op.execute(
            "INSERT INTO platform_admins (user_id, is_active, mfa_enforced, notes) "
            "SELECT id, active, FALSE, 'Migrated in 0008' FROM users "
            "WHERE role::text = 'DEVELOPER' AND deleted_at IS NULL "
            "ON CONFLICT (user_id) DO NOTHING"
        )
        op.execute(
            "INSERT INTO business_memberships (business_id, user_id, role, status, membership_token_version, permission_profile) "
            "SELECT b.id, b.owner_id, 'ADMIN'::membershiprole, "
            "CASE WHEN u.active THEN 'ACTIVE'::membershipstatus ELSE 'DEACTIVATED'::membershipstatus END, 1, 'FIXED_V1' "
            "FROM businesses b JOIN users u ON u.id = b.owner_id "
            "ON CONFLICT (business_id, user_id) DO NOTHING"
        )
        op.execute(
            "INSERT INTO business_memberships (business_id, user_id, role, status, membership_token_version, permission_profile) "
            "SELECT u.business_id, u.id, "
            "CASE WHEN u.role::text = 'ADMIN' THEN 'ADMIN'::membershiprole ELSE 'ACCOUNTANT'::membershiprole END, "
            "CASE WHEN u.active THEN 'ACTIVE'::membershipstatus ELSE 'DEACTIVATED'::membershipstatus END, 1, 'FIXED_V1' "
            "FROM users u WHERE u.business_id IS NOT NULL AND u.role::text IN ('ADMIN', 'ACCOUNTANT') "
            "ON CONFLICT (business_id, user_id) DO NOTHING"
        )
        op.execute(
            "INSERT INTO business_subscriptions (business_id, plan_id, status, auto_renew) "
            "SELECT b.id, (SELECT id FROM subscription_plans WHERE code = 'FREE_LEGACY' LIMIT 1), 'LEGACY_EXEMPT'::subscriptionstatus, FALSE "
            "FROM businesses b ON CONFLICT (business_id) DO NOTHING"
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if is_pg:
        for t in ("email_delivery_logs", "rate_limit_counters", "platform_audit_logs"):
            op.drop_table(t, schema="platform")

    op.drop_table("subscription_history")
    op.drop_table("business_subscriptions")
    op.drop_table("subscription_plans")
    op.drop_table("support_access_sessions")
    op.drop_table("user_sessions")
    op.drop_table("business_invitations")
    op.drop_table("business_memberships")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
    op.drop_table("platform_admins")

    if is_pg:
        op.drop_constraint("uq_cust_txn_biz_source_entry", "customer_transactions", type_="unique")
        op.create_unique_constraint(
            "uq_cust_txn_source_entry", "customer_transactions", ["source_type", "source_id", "entry_type"]
        )
        for tbl, fk in (
            ("customer_transactions", "fk_cust_txn_payment_biz"),
            ("customer_transactions", "fk_cust_txn_invoice_biz"),
            ("customer_transactions", "fk_cust_txn_cust_biz"),
            ("financial_adjustments", "fk_fin_adj_cust_biz"),
            ("payment_allocations", "fk_alloc_invoice_biz"),
            ("payment_allocations", "fk_alloc_payment_biz"),
            ("payment_receipts", "fk_payment_cust_biz"),
            ("opening_balances", "fk_opening_bal_cust_biz"),
            ("invoice_items", "fk_invoice_item_invoice_biz"),
        ):
            op.drop_constraint(fk, tbl, type_="foreignkey")
        op.drop_constraint("uq_payment_receipts_id_biz", "payment_receipts", type_="unique")
        op.drop_constraint("uq_invoices_id_biz", "invoices", type_="unique")
        op.drop_constraint("uq_customers_id_biz", "customers", type_="unique")

    op.drop_index("ix_invoice_items_business_id", table_name="invoice_items")
    op.drop_column("invoice_items", "business_id")

    op.drop_index("ix_businesses_slug", table_name="businesses")
    op.drop_column("businesses", "suspended_at")
    op.drop_column("businesses", "suspended_reason")
    op.drop_column("businesses", "status")
    op.drop_column("businesses", "slug")
    op.drop_index("ix_businesses_owner_id", table_name="businesses")

    if is_pg:
        for ename in ("subscriptionstatus", "invitationstatus", "membershipstatus", "membershiprole", "businessstatus"):
            postgresql.ENUM(name=ename).drop(bind, checkfirst=True)
