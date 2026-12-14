"""Baseline schema for existing Billora tables.

Revision ID: 0001
Revises:
Create Date: 2026-12-13 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(150), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "businesses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("gstin", sa.String(15)),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("state", sa.String(80), nullable=False),
        sa.Column("state_code", sa.String(2), nullable=False),
        sa.Column("phone", sa.String(50)),
        sa.Column("email", sa.String(255)),
        sa.Column("logo_path", sa.String(500)),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )

    op.create_table(
        "business_settings",
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), primary_key=True),
        sa.Column("bank_name", sa.String(150)),
        sa.Column("account_number", sa.String(80)),
        sa.Column("ifsc_code", sa.String(20)),
        sa.Column("branch", sa.String(150)),
        sa.Column("invoice_prefix", sa.String(20), nullable=False, server_default="INV"),
        sa.Column("next_invoice_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("invoice_type", sa.String(20), nullable=False, server_default="CREDIT"),
        sa.Column("terms", sa.Text()),
        sa.Column("default_place_of_supply", sa.String(150)),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
    )

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("hsn_code", sa.String(20)),
        sa.Column("product_type", sa.String(60)),
        sa.Column("unit", sa.String(20), nullable=False, server_default="Nos"),
        sa.Column("default_rate", sa.Numeric(14, 2), nullable=False),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_products_business_name", "products", ["business_id", "name"])

    op.create_table(
        "customers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("company_name", sa.String(200), nullable=False),
        sa.Column("billing_address", sa.Text(), nullable=False),
        sa.Column("gstin", sa.String(15)),
        sa.Column("state", sa.String(80), nullable=False),
        sa.Column("state_code", sa.String(2), nullable=False),
        sa.Column("phone", sa.String(50)),
        sa.Column("email", sa.String(255)),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_customers_business_name", "customers", ["business_id", "company_name"])

    op.create_table(
        "invoices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id")),
        sa.Column("number", sa.String(50)),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("status", sa.Enum("DRAFT", "ISSUED", "CANCELLED", name="invoicestatus"), nullable=False),
        sa.Column("customer_snapshot", sa.Text(), nullable=False),
        sa.Column("business_snapshot", sa.Text(), nullable=False),
        sa.Column("place_of_supply", sa.String(150), nullable=False),
        sa.Column("dc_number", sa.String(60)),
        sa.Column("dc_date", sa.Date()),
        sa.Column("lr_number", sa.String(60)),
        sa.Column("transport", sa.String(150)),
        sa.Column("vehicle_number", sa.String(40)),
        sa.Column("delivery_place", sa.String(150)),
        sa.Column("taxable_total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("cgst_total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("sgst_total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("igst_total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("grand_total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("amount_words", sa.Text()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("issued_at", sa.DateTime()),
        sa.UniqueConstraint("business_id", "number", name="uq_invoice_business_number"),
    )
    op.create_index("ix_invoices_business_status", "invoices", ["business_id", "status"])

    op.create_table(
        "invoice_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("product_snapshot", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("hsn_code", sa.String(20)),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("rate", sa.Numeric(14, 2), nullable=False),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("taxable_value", sa.Numeric(14, 2), nullable=False),
        sa.Column("cgst_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("sgst_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("igst_amount", sa.Numeric(14, 2), nullable=False),
    )

    op.create_table(
        "invoice_templates",
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), primary_key=True),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("storage_path", sa.String(500), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("invoice_templates")
    op.drop_table("invoice_items")
    op.drop_table("invoices")
    op.drop_table("customers")
    op.drop_table("products")
    op.drop_table("business_settings")
    op.drop_table("businesses")
    op.drop_table("users")
