"""Expand business and settings configuration, audit logs, and login events.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-15 13:15:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("businesses", sa.Column("website", sa.String(length=255), nullable=True))
    op.add_column("businesses", sa.Column("registration_details", sa.Text(), nullable=True))
    op.add_column("businesses", sa.Column("business_type", sa.String(length=80), nullable=True, server_default="Manufacturing"))
    op.add_column("businesses", sa.Column("city", sa.String(length=100), nullable=True))
    op.add_column("businesses", sa.Column("pincode", sa.String(length=10), nullable=True))
    op.add_column("businesses", sa.Column("logo_bytes", sa.LargeBinary(), nullable=True))
    op.add_column("businesses", sa.Column("logo_mime", sa.String(length=80), nullable=True))
    op.add_column("businesses", sa.Column("signature_bytes", sa.LargeBinary(), nullable=True))
    op.add_column("businesses", sa.Column("signature_mime", sa.String(length=80), nullable=True))

    settings_cols = [
        ("account_holder_name", sa.String(length=150), True, None),
        ("manual_numbering", sa.Boolean(), False, sa.false()),
        ("fy_numbering", sa.Boolean(), False, sa.true()),
        ("default_notes", sa.Text(), True, None),
        ("default_payment_terms", sa.String(length=150), True, None),
        ("default_due_days", sa.Integer(), False, "30"),
        ("invoice_footer", sa.Text(), True, None),
        ("pdf_page_size", sa.String(length=20), False, "A4"),
        ("pdf_filename_format", sa.String(length=120), False, "{number}"),
        ("invoice_layout", sa.String(length=40), False, "standard"),
        ("show_dc_fields", sa.Boolean(), False, sa.true()),
        ("show_transport_fields", sa.Boolean(), False, sa.true()),
        ("show_bank_details", sa.Boolean(), False, sa.true()),
        ("show_signature", sa.Boolean(), False, sa.true()),
        ("gst_registration_type", sa.String(length=40), False, "REGULAR"),
        ("default_gst_rate", sa.Numeric(precision=5, scale=2), False, "18.00"),
        ("default_hsn_code", sa.String(length=20), True, None),
        ("tax_inclusive_pricing", sa.Boolean(), False, sa.false()),
        ("reverse_charge_applicable", sa.Boolean(), False, sa.false()),
        ("rounding_mode", sa.String(length=30), False, "ROUND_HALF_UP"),
        ("gst_invoice_format", sa.String(length=40), False, "TAX_INVOICE"),
        ("upi_id", sa.String(length=120), True, None),
        ("upi_name", sa.String(length=120), True, None),
        ("cash_account_name", sa.String(length=150), False, "Cash in Hand"),
        ("cheque_favouring", sa.String(length=150), True, None),
        ("supported_payment_modes", sa.String(length=200), False, "CASH,BANK_TRANSFER,UPI,CHEQUE,OTHER"),
        ("default_payment_mode", sa.String(length=30), False, "BANK_TRANSFER"),
        ("payment_receipt_format", sa.String(length=40), False, "STANDARD"),
        ("require_payment_reference", sa.Boolean(), False, sa.false()),
        ("payment_narration_template", sa.String(length=255), True, None),
        ("allow_customer_advance", sa.Boolean(), False, sa.true()),
        ("auto_allocate_fifo", sa.Boolean(), False, sa.true()),
        ("fy_start_month", sa.Integer(), False, "4"),
        ("fy_start_day", sa.Integer(), False, "1"),
        ("date_format", sa.String(length=20), False, "DD-MM-YYYY"),
        ("number_format", sa.String(length=20), False, "INDIAN"),
        ("decimal_precision", sa.Integer(), False, "2"),
        ("locked_until_date", sa.Date(), True, None),
        ("closed_financial_years", sa.Text(), True, None),
        ("notify_invoice_created", sa.Boolean(), False, sa.true()),
        ("notify_payment_received", sa.Boolean(), False, sa.true()),
        ("notify_overdue_invoices", sa.Boolean(), False, sa.true()),
        ("notify_outstanding_balance", sa.Boolean(), False, sa.true()),
        ("notify_payment_reminders", sa.Boolean(), False, sa.false()),
        ("notify_backup_completion", sa.Boolean(), False, sa.true()),
        ("notify_security_alerts", sa.Boolean(), False, sa.true()),
        ("email_provider", sa.String(length=60), True, None),
        ("email_sender", sa.String(length=255), True, None),
        ("email_enabled", sa.Boolean(), False, sa.false()),
        ("whatsapp_provider", sa.String(length=60), True, None),
        ("whatsapp_number", sa.String(length=30), True, None),
        ("whatsapp_enabled", sa.Boolean(), False, sa.false()),
        ("theme_mode", sa.String(length=20), False, "light"),
        ("accent_color", sa.String(length=20), False, "#175ea8"),
        ("sidebar_collapsed", sa.Boolean(), False, sa.false()),
        ("language", sa.String(length=10), False, "en"),
        ("currency_display", sa.String(length=10), False, "₹"),
        ("default_dashboard_period", sa.String(length=20), False, "fy"),
        ("table_density", sa.String(length=20), False, "comfortable"),
        ("default_landing_page", sa.String(length=40), False, "/dashboard"),
        ("invoice_preview_zoom", sa.Integer(), False, "100"),
        ("session_timeout_minutes", sa.Integer(), False, "480"),
        ("two_factor_ready", sa.Boolean(), False, sa.false()),
        ("recovery_email", sa.String(length=255), True, None),
        ("auto_backup_enabled", sa.Boolean(), False, sa.false()),
        ("last_backup_at", sa.DateTime(), True, None),
    ]
    for name, col_type, nullable, default in settings_cols:
        op.add_column("business_settings", sa.Column(name, col_type, nullable=nullable, server_default=default))

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("user_email", sa.String(length=255), nullable=True),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=60), nullable=False),
        sa.Column("entity_id", sa.String(length=60), nullable=True),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column("previous_values", sa.Text(), nullable=True),
        sa.Column("new_values", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_audit_logs_biz_created", "audit_logs", ["business_id", "created_at"])
    op.create_index("ix_audit_logs_biz_entity", "audit_logs", ["business_id", "entity_type"])

    op.create_table(
        "login_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("failure_reason", sa.String(length=150), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_login_events_email_created", "login_events", ["email", "created_at"])
    op.create_index("ix_login_events_biz_created", "login_events", ["business_id", "created_at"])


def downgrade() -> None:
    op.drop_table("login_events")
    op.drop_table("audit_logs")
