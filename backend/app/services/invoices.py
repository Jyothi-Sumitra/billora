from collections import defaultdict
from contextlib import nullcontext
import json
from datetime import datetime, timezone
from decimal import Decimal
import threading
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models import (
    AdjustmentType,
    Business,
    Customer,
    CustomerTransaction,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    PaymentAllocation,
    PaymentReceipt,
    PaymentStatus,
    Product,
    TransactionEntryType,
    User,
)
from app.schemas import InvoiceIn
from app.services.audit import assert_period_open
from app.services.gst import amount_in_words, calculate_line, money
from app.services.ledger import record_adjustment
from app.services.vouchers import allocate_invoice_voucher


_SQLITE_ISSUE_LOCKS: dict[int, threading.RLock] = defaultdict(threading.RLock)


def _snapshot(obj, fields):
    return json.dumps({f: str(getattr(obj, f)) if getattr(obj, f) is not None else None for f in fields})


def _apply_invoice_payload(db: Session, business: Business, customer: Customer, invoice: Invoice, data: InvoiceIn) -> None:
    invoice.customer_id = customer.id
    invoice.issue_date = data.issue_date or datetime.now().date()
    invoice.customer_snapshot = _snapshot(
        customer,
        ["company_name", "billing_address", "gstin", "state", "state_code", "phone", "email"],
    )
    invoice.business_snapshot = _snapshot(
        business,
        ["name", "gstin", "address", "state", "state_code", "phone", "email"],
    )
    invoice.place_of_supply = data.place_of_supply or customer.state
    invoice.dc_number = data.dc_number
    invoice.dc_date = data.dc_date
    invoice.lr_number = data.lr_number
    invoice.transport = data.transport
    invoice.vehicle_number = data.vehicle_number
    invoice.delivery_place = data.delivery_place
    invoice.taxable_total = Decimal("0.00")
    invoice.cgst_total = Decimal("0.00")
    invoice.sgst_total = Decimal("0.00")
    invoice.igst_total = Decimal("0.00")
    invoice.grand_total = Decimal("0.00")

    intra = business.state_code == customer.state_code
    for pos, row in enumerate(data.items, 1):
        product = db.query(Product).filter_by(id=row.product_id, business_id=business.id, active=True).first() if row.product_id else None
        custom_desc = (row.description or "").strip()
        if custom_desc:
            desc = custom_desc
        elif product and (row.use_product_description or row.description is None):
            desc = product.description or product.name
        else:
            raise HTTPException(422, "Please enter a custom description or select existing product description")
        rate = row.rate if row.rate is not None else (product.default_rate if product else Decimal("0"))
        gst = row.gst_rate if row.gst_rate is not None else (product.gst_rate if product else Decimal("0"))
        if business.settings and business.settings.tax_inclusive_pricing and gst > Decimal("0"):
            rate = (rate * Decimal("100")) / (Decimal("100") + gst)
        hsn = row.hsn_code or (product.hsn_code if product else None)
        unit = row.unit or (product.unit if product else "Nos")
        tax = calculate_line(row.quantity, rate, gst, intra)
        item = InvoiceItem(
            business_id=business.id,
            invoice_id=invoice.id,
            position=pos,
            product_snapshot=_snapshot(product, ["name", "description", "hsn_code", "unit"]) if product else json.dumps({"name": desc}),
            description=desc,
            hsn_code=hsn,
            unit=unit,
            quantity=row.quantity,
            rate=rate,
            gst_rate=gst,
            taxable_value=tax.taxable,
            cgst_amount=tax.cgst,
            sgst_amount=tax.sgst,
            igst_amount=tax.igst,
        )
        db.add(item)
        invoice.taxable_total += tax.taxable
        invoice.cgst_total += tax.cgst
        invoice.sgst_total += tax.sgst
        invoice.igst_total += tax.igst
    invoice.grand_total = money(invoice.taxable_total + invoice.cgst_total + invoice.sgst_total + invoice.igst_total)
    invoice.amount_words = amount_in_words(invoice.grand_total)


def create_draft(db: Session, business: Business, data: InvoiceIn, user: User | None = None) -> Invoice:
    customer = db.query(Customer).filter_by(id=data.customer_id, business_id=business.id, active=True).first()
    if not customer:
        raise HTTPException(404, "Customer not found or inactive")
    invoice = Invoice(
        business_id=business.id,
        customer_id=customer.id,
        status=InvoiceStatus.DRAFT,
        customer_snapshot="{}",
        business_snapshot="{}",
        place_of_supply=data.place_of_supply or customer.state,
        created_by=user.id if user else None,
    )
    db.add(invoice)
    db.flush()
    _apply_invoice_payload(db, business, customer, invoice, data)
    db.commit()
    db.refresh(invoice)
    return invoice


def update_draft(db: Session, business: Business, invoice_id: int, data: InvoiceIn, user: User | None = None) -> Invoice:
    invoice = db.query(Invoice).filter_by(id=invoice_id, business_id=business.id).with_for_update().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(409, "Cancelled invoices cannot be edited.")

    customer = db.query(Customer).filter_by(id=data.customer_id, business_id=business.id).first()
    if not customer:
        raise HTTPException(404, "Customer not found")
    if invoice.status == InvoiceStatus.DRAFT and not customer.active:
        raise HTTPException(404, "Customer not found or inactive")

    is_issued = invoice.status == InvoiceStatus.ISSUED
    allocated_paid = Decimal("0.00")
    if is_issued:
        assert_period_open(business, invoice.issue_date)
        assert_period_open(business, data.issue_date or invoice.issue_date)
        allocated_raw = (
            db.query(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
            .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
            .filter(
                PaymentAllocation.business_id == business.id,
                PaymentAllocation.invoice_id == invoice.id,
                PaymentReceipt.status == PaymentStatus.RECORDED,
            )
            .scalar()
            or Decimal("0.00")
        )
        allocated_paid = money(Decimal(str(allocated_raw)))
        if allocated_paid > Decimal("0.00") and invoice.customer_id != customer.id:
            raise HTTPException(
                409,
                "Cannot change customer on an invoice with linked payments. Reverse or edit linked payments first.",
            )

    db.query(InvoiceItem).filter_by(invoice_id=invoice.id, business_id=business.id).delete(synchronize_session=False)
    db.flush()
    _apply_invoice_payload(db, business, customer, invoice, data)
    db.flush()

    if is_issued:
        new_total = money(invoice.grand_total)
        if new_total < allocated_paid:
            # Trim linked allocations (newest first) so the edited invoice stays reconciled.
            # The original payment receipt & CustomerTransaction credit remain untouched,
            # so any excess cleanly becomes a customer advance / credit (Cr) balance.
            excess_to_trim = money(allocated_paid - new_total)
            alloc_rows = (
                db.query(PaymentAllocation)
                .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
                .filter(
                    PaymentAllocation.business_id == business.id,
                    PaymentAllocation.invoice_id == invoice.id,
                    PaymentReceipt.status == PaymentStatus.RECORDED,
                )
                .order_by(PaymentReceipt.receipt_date.desc(), PaymentAllocation.id.desc())
                .all()
            )
            affected_receipt_ids: set[int] = set()
            for alloc in alloc_rows:
                if excess_to_trim <= Decimal("0.00"):
                    break
                alloc_amt = money(Decimal(str(alloc.allocated_amount)))
                reduction = min(alloc_amt, excess_to_trim)
                new_alloc_amt = money(alloc_amt - reduction)
                affected_receipt_ids.add(alloc.payment_receipt_id)
                if new_alloc_amt <= Decimal("0.00"):
                    db.delete(alloc)
                else:
                    alloc.allocated_amount = new_alloc_amt
                excess_to_trim = money(excess_to_trim - reduction)
            db.flush()

            for rid in affected_receipt_ids:
                receipt = (
                    db.query(PaymentReceipt)
                    .filter_by(id=rid, business_id=business.id)
                    .with_for_update()
                    .first()
                )
                if not receipt:
                    continue
                total_alloc_raw = (
                    db.query(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
                    .filter_by(business_id=business.id, payment_receipt_id=receipt.id)
                    .scalar()
                    or Decimal("0.00")
                )
                total_alloc = money(Decimal(str(total_alloc_raw)))
                receipt.allocated_amount = total_alloc
                receipt.excess_advance_amount = money(max(Decimal("0.00"), money(receipt.amount) - total_alloc))

        # Update the linked INVOICE debit entry in Party Ledger in place (same invoice number & voucher series)
        inv_items = (
            db.query(InvoiceItem)
            .filter_by(invoice_id=invoice.id, business_id=business.id)
            .order_by(InvoiceItem.position.asc())
            .all()
        )
        narration = f"Sales Invoice {invoice.number}"
        if inv_items:
            first_desc = inv_items[0].description.strip()
            narration = f"{first_desc} (+{len(inv_items) - 1} more) - {invoice.number}" if len(inv_items) > 1 else f"{first_desc} ({invoice.number})"

        txn = (
            db.query(CustomerTransaction)
            .filter_by(
                business_id=business.id,
                source_type="INVOICE",
                source_id=invoice.id,
                entry_type=TransactionEntryType.INVOICE,
            )
            .first()
        )
        if txn:
            txn.customer_id = invoice.customer_id
            txn.transaction_date = invoice.issue_date
            txn.debit_amount = money(invoice.grand_total)
            txn.narration = narration

    db.commit()
    db.refresh(invoice)
    return invoice


def _invoice_narration(invoice: Invoice) -> str:
    if invoice.items:
        first_desc = invoice.items[0].description.strip()
        if len(invoice.items) > 1:
            return f"{first_desc} (+{len(invoice.items) - 1} more) - {invoice.number}"
        return f"{first_desc} ({invoice.number})"
    return f"Sales Invoice {invoice.number}"


def issue(db: Session, business: Business, invoice_id: int, user: User | None = None) -> Invoice:
    is_sqlite = db.get_bind().dialect.name == "sqlite"
    guard = _SQLITE_ISSUE_LOCKS[business.id] if is_sqlite else nullcontext()
    with guard:
        return _issue_locked(db, business, invoice_id, user)


def _issue_locked(db: Session, business: Business, invoice_id: int, user: User | None = None) -> Invoice:
    invoice = db.query(Invoice).filter_by(id=invoice_id, business_id=business.id).with_for_update().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    if invoice.status == InvoiceStatus.ISSUED:
        return invoice
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(409, "Only drafts can be issued")
    if not invoice.customer_id:
        raise HTTPException(422, "Invoice must belong to a customer")
    assert_period_open(business, invoice.issue_date)

    full_number, fy, voucher_type, voucher_number = allocate_invoice_voucher(db, business, invoice.issue_date)
    invoice.number = full_number
    invoice.financial_year = fy
    invoice.voucher_type = voucher_type
    invoice.voucher_number = voucher_number
    invoice.status = InvoiceStatus.ISSUED
    invoice.issued_at = datetime.now(timezone.utc)

    # Automatically create DEBIT transaction in customer's account
    txn = CustomerTransaction(
        business_id=business.id,
        customer_id=invoice.customer_id,
        transaction_date=invoice.issue_date,
        financial_year=fy,
        entry_type=TransactionEntryType.INVOICE,
        voucher_type=voucher_type,
        voucher_number=voucher_number,
        debit_amount=money(invoice.grand_total),
        credit_amount=Decimal("0.00"),
        narration=_invoice_narration(invoice),
        source_type="INVOICE",
        source_id=invoice.id,
        invoice_id=invoice.id,
        created_by=user.id if user else invoice.created_by,
    )
    db.add(txn)
    db.commit()
    db.refresh(invoice)
    return invoice


def cancel_invoice(db: Session, business: Business, invoice_id: int, reason: str, user: User | None = None) -> Invoice:
    invoice = db.query(Invoice).filter_by(id=invoice_id, business_id=business.id).with_for_update().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    if invoice.status == InvoiceStatus.CANCELLED:
        return invoice
    if invoice.status != InvoiceStatus.ISSUED:
        raise HTTPException(409, "Only issued invoices can be cancelled via reversal")
    if not reason.strip():
        raise HTTPException(422, "Cancellation reason is required")
    assert_period_open(business, datetime.now(timezone.utc).date())

    allocated = (
        db.query(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
        .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
        .filter(
            PaymentAllocation.invoice_id == invoice.id,
            PaymentReceipt.status == PaymentStatus.RECORDED,
        )
        .scalar()
        or Decimal("0.00")
    )
    if Decimal(str(allocated)) > Decimal("0.00"):
        raise HTTPException(409, "Cannot cancel invoice with active payment allocations. Reverse linked payments first.")

    invoice.status = InvoiceStatus.CANCELLED
    invoice.cancelled_at = datetime.now(timezone.utc)
    invoice.cancellation_reason = reason.strip()

    record_adjustment(
        db=db,
        business=business,
        customer_id=invoice.customer_id,
        adjustment_date=datetime.now(timezone.utc).date(),
        adjustment_type=AdjustmentType.INVOICE_CANCELLATION,
        debit_amount=Decimal("0.00"),
        credit_amount=money(invoice.grand_total),
        reason=f"Cancellation of {invoice.number}: {reason.strip()}",
        user=user,
        reference_type="INVOICE",
        reference_id=invoice.id,
        voucher_type_override=invoice.voucher_type or "REV",
        voucher_number_override=f"{invoice.voucher_number or invoice.id}/REV",
        entry_type=TransactionEntryType.REVERSAL,
        invoice_id=invoice.id,
        autocommit=False,
    )
    db.commit()
    db.refresh(invoice)
    return invoice
