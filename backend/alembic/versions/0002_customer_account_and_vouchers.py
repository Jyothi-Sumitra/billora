"""Customer account, voucher series, payments, and ledger tables.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-14 00:00:00.000000
"""
from datetime import date
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _date_to_fy_short(d: date) -> str:
    start_year = d.year if d.month >= 4 else d.year - 1
    return f"{start_year % 100:02d}-{(start_year + 1) % 100:02d}"


def upgrade() -> None:
    op.add_column("business_settings", sa.Column("voucher_prefix", sa.String(20), nullable=False, server_default="GST"))
    op.add_column("business_settings", sa.Column("active_financial_year", sa.String(10), nullable=False, server_default="26-27"))
    op.add_column("business_settings", sa.Column("voucher_padding", sa.Integer(), nullable=False, server_default="0"))

    op.add_column("customers", sa.Column("area", sa.String(120), nullable=True))
    op.add_column("customers", sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()))
    op.add_column("customers", sa.Column("deactivated_at", sa.DateTime(), nullable=True))
    op.create_index("ix_customers_area", "customers", ["area"])
    op.create_index("ix_customers_business_area", "customers", ["business_id", "area"])

    op.add_column("invoices", sa.Column("financial_year", sa.String(10), nullable=True))
    op.add_column("invoices", sa.Column("voucher_type", sa.String(40), nullable=True))
    op.add_column("invoices", sa.Column("voucher_number", sa.String(40), nullable=True))
    op.add_column("invoices", sa.Column("cancelled_at", sa.DateTime(), nullable=True))
    op.add_column("invoices", sa.Column("cancellation_reason", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True))
    op.create_index("ix_invoices_financial_year", "invoices", ["financial_year"])
    op.create_index("ix_invoices_voucher_type", "invoices", ["voucher_type"])
    op.create_index("ix_invoices_business_fy_date", "invoices", ["business_id", "financial_year", "issue_date"])

    op.create_table(
        "voucher_series",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("series_kind", sa.Enum("INVOICE", "BR", "CR", "ADV", "ADJ", name="voucherserieskind"), nullable=False),
        sa.Column("prefix", sa.String(20), nullable=False),
        sa.Column("financial_year", sa.String(10), nullable=False, server_default="ALL"),
        sa.Column("starting_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("next_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("padding", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("business_id", "series_kind", "prefix", "financial_year", name="uq_voucher_series_biz_kind_prefix_fy"),
    )
    op.create_index("ix_voucher_series_business_id", "voucher_series", ["business_id"])
    op.create_index("ix_voucher_series_biz_kind_fy", "voucher_series", ["business_id", "series_kind", "financial_year"])

    op.create_table(
        "opening_balances",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_type", sa.Enum("DR", "CR", name="balancetype"), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("financial_year", sa.String(10), nullable=False),
        sa.Column("narration", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("business_id", "customer_id", name="uq_opening_balance_biz_customer"),
    )
    op.create_index("ix_opening_balances_business_id", "opening_balances", ["business_id"])
    op.create_index("ix_opening_balances_customer_id", "opening_balances", ["customer_id"])

    op.create_table(
        "payment_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("receipt_date", sa.Date(), nullable=False),
        sa.Column("financial_year", sa.String(10), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("payment_mode", sa.Enum("CASH", "BANK_TRANSFER", "UPI", "CHEQUE", "OTHER", name="paymentmode"), nullable=False),
        sa.Column("account_name", sa.String(150), nullable=False),
        sa.Column("transaction_reference", sa.String(150), nullable=True),
        sa.Column("narration", sa.Text(), nullable=True),
        sa.Column("voucher_type", sa.String(40), nullable=False),
        sa.Column("voucher_number", sa.String(40), nullable=False),
        sa.Column("settlement_status", sa.Enum("PARTIAL", "FULL_SETTLEMENT", "OVERPAYMENT_SPLIT", "ADVANCE", name="settlementstatus"), nullable=False),
        sa.Column("allocated_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("excess_advance_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.Column("status", sa.Enum("RECORDED", "REVERSED", name="paymentstatus"), nullable=False, server_default="RECORDED"),
        sa.Column("reversed_at", sa.DateTime(), nullable=True),
        sa.Column("reversal_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("business_id", "voucher_type", "voucher_number", name="uq_payment_biz_voucher"),
        sa.UniqueConstraint("business_id", "idempotency_key", name="uq_payment_biz_idempotency"),
    )
    op.create_index("ix_payment_receipts_business_id", "payment_receipts", ["business_id"])
    op.create_index("ix_payment_receipts_customer_id", "payment_receipts", ["customer_id"])
    op.create_index("ix_payment_receipts_receipt_date", "payment_receipts", ["receipt_date"])
    op.create_index("ix_payment_receipts_financial_year", "payment_receipts", ["financial_year"])
    op.create_index("ix_payment_receipts_voucher_type", "payment_receipts", ["voucher_type"])
    op.create_index("ix_payment_biz_cust_date", "payment_receipts", ["business_id", "customer_id", "receipt_date"])

    op.create_table(
        "payment_allocations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("payment_receipt_id", sa.Integer(), sa.ForeignKey("payment_receipts.id"), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), nullable=False),
        sa.Column("allocated_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("payment_receipt_id", "invoice_id", name="uq_allocation_payment_invoice"),
    )
    op.create_index("ix_payment_allocations_business_id", "payment_allocations", ["business_id"])
    op.create_index("ix_payment_allocations_payment_receipt_id", "payment_allocations", ["payment_receipt_id"])
    op.create_index("ix_payment_allocations_invoice_id", "payment_allocations", ["invoice_id"])

    op.create_table(
        "financial_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("adjustment_date", sa.Date(), nullable=False),
        sa.Column("financial_year", sa.String(10), nullable=False),
        sa.Column("adjustment_type", sa.Enum("OPENING_BALANCE_ADJUSTMENT", "INVOICE_CANCELLATION", "PAYMENT_REVERSAL", "MANUAL_ADJUSTMENT", name="adjustmenttype"), nullable=False),
        sa.Column("debit_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("credit_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("voucher_type", sa.String(40), nullable=False),
        sa.Column("voucher_number", sa.String(40), nullable=False),
        sa.Column("reference_type", sa.String(40), nullable=True),
        sa.Column("reference_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_financial_adjustments_business_id", "financial_adjustments", ["business_id"])
    op.create_index("ix_financial_adjustments_customer_id", "financial_adjustments", ["customer_id"])
    op.create_index("ix_financial_adjustments_adjustment_date", "financial_adjustments", ["adjustment_date"])
    op.create_index("ix_fin_adj_biz_cust_date", "financial_adjustments", ["business_id", "customer_id", "adjustment_date"])

    op.create_table(
        "customer_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("financial_year", sa.String(10), nullable=False),
        sa.Column("entry_type", sa.Enum("OPENING_BALANCE", "INVOICE", "PAYMENT", "ADVANCE", "ADJUSTMENT", "REVERSAL", name="transactionentrytype"), nullable=False),
        sa.Column("voucher_type", sa.String(40), nullable=False),
        sa.Column("voucher_number", sa.String(40), nullable=False),
        sa.Column("debit_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("credit_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("narration", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), nullable=True),
        sa.Column("payment_receipt_id", sa.Integer(), sa.ForeignKey("payment_receipts.id"), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("business_id", "voucher_type", "voucher_number", "entry_type", name="uq_cust_txn_biz_voucher_entry"),
        sa.UniqueConstraint("source_type", "source_id", "entry_type", name="uq_cust_txn_source_entry"),
    )
    op.create_index("ix_customer_transactions_business_id", "customer_transactions", ["business_id"])
    op.create_index("ix_customer_transactions_customer_id", "customer_transactions", ["customer_id"])
    op.create_index("ix_customer_transactions_transaction_date", "customer_transactions", ["transaction_date"])
    op.create_index("ix_customer_transactions_financial_year", "customer_transactions", ["financial_year"])
    op.create_index("ix_customer_transactions_voucher_type", "customer_transactions", ["voucher_type"])
    op.create_index("ix_customer_transactions_invoice_id", "customer_transactions", ["invoice_id"])
    op.create_index("ix_customer_transactions_payment_receipt_id", "customer_transactions", ["payment_receipt_id"])
    op.create_index("ix_cust_txn_ledger", "customer_transactions", ["business_id", "customer_id", "transaction_date", "id"])
    op.create_index("ix_cust_txn_biz_fy", "customer_transactions", ["business_id", "financial_year"])

    # Backfill existing issued invoices into customer_transactions and populate voucher metadata
    conn = op.get_bind()
    issued_rows = conn.execute(
        sa.text(
            "SELECT id, business_id, customer_id, number, issue_date, grand_total "
            "FROM invoices WHERE status = 'ISSUED' AND customer_id IS NOT NULL ORDER BY id"
        )
    ).mappings().all()

    for row in issued_rows:
        inv_date = row["issue_date"]
        fy = _date_to_fy_short(inv_date)
        number = row["number"] or f"INV-{row['id']}"
        if "/" in number:
            parts = number.rsplit("/", 1)
            vtype, vno = parts[0], parts[1]
        elif "-" in number:
            parts = number.split("-", 1)
            vtype, vno = parts[0], number
        else:
            vtype, vno = "INV", number

        conn.execute(
            sa.text(
                "UPDATE invoices SET financial_year = :fy, voucher_type = :vt, voucher_number = :vn "
                "WHERE id = :id"
            ),
            {"fy": fy, "vt": vtype, "vn": vno, "id": row["id"]},
        )
        conn.execute(
            sa.text(
                "INSERT INTO customer_transactions "
                "(business_id, customer_id, transaction_date, financial_year, entry_type, voucher_type, voucher_number, "
                "debit_amount, credit_amount, narration, source_type, source_id, invoice_id) "
                "VALUES (:bid, :cid, :dt, :fy, 'INVOICE', :vt, :vn, :amt, 0, :nar, 'INVOICE', :sid, :sid) "
                "ON CONFLICT DO NOTHING"
            ),
            {
                "bid": row["business_id"],
                "cid": row["customer_id"],
                "dt": inv_date,
                "fy": fy,
                "vt": vtype,
                "vn": vno,
                "amt": row["grand_total"],
                "nar": f"Sales Invoice {number}",
                "sid": row["id"],
            },
        )


def downgrade() -> None:
    op.drop_table("customer_transactions")
    op.drop_table("financial_adjustments")
    op.drop_table("payment_allocations")
    op.drop_table("payment_receipts")
    op.drop_table("opening_balances")
    op.drop_table("voucher_series")
    op.drop_index("ix_invoices_business_fy_date", table_name="invoices")
    op.drop_index("ix_invoices_voucher_type", table_name="invoices")
    op.drop_index("ix_invoices_financial_year", table_name="invoices")
    op.drop_column("invoices", "created_by")
    op.drop_column("invoices", "cancellation_reason")
    op.drop_column("invoices", "cancelled_at")
    op.drop_column("invoices", "voucher_number")
    op.drop_column("invoices", "voucher_type")
    op.drop_column("invoices", "financial_year")
    op.drop_index("ix_customers_business_area", table_name="customers")
    op.drop_index("ix_customers_area", table_name="customers")
    op.drop_column("customers", "deactivated_at")
    op.drop_column("customers", "created_at")
    op.drop_column("customers", "area")
    op.drop_column("business_settings", "voucher_padding")
    op.drop_column("business_settings", "active_financial_year")
    op.drop_column("business_settings", "voucher_prefix")
