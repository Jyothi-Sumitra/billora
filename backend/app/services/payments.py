from collections import defaultdict
from contextlib import nullcontext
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
    InvoiceStatus,
    PaymentAllocation,
    PaymentMode,
    PaymentReceipt,
    PaymentStatus,
    SettlementStatus,
    TransactionEntryType,
    User,
    VoucherSeriesKind,
)
from app.schemas import PaymentAllocationIn, PaymentIn, PaymentUpdateIn
from app.services.audit import assert_period_open
from app.services.financial_year import date_to_fy_short
from app.services.gst import money
from app.services.ledger import balance_label, get_customer_balance, record_adjustment
from app.services.vouchers import allocate_series_number, get_active_invoice_voucher_type


def get_outstanding_invoices(db: Session, business_id: int, customer_id: int, lock: bool = False) -> list[dict]:
    iq = (
        db.query(Invoice)
        .filter(
            Invoice.business_id == business_id,
            Invoice.customer_id == customer_id,
            Invoice.status == InvoiceStatus.ISSUED,
        )
        .order_by(Invoice.issue_date.asc(), Invoice.id.asc())
    )
    if lock:
        iq = iq.with_for_update()
    invoices = iq.all()
    if not invoices:
        return []

    inv_ids = [inv.id for inv in invoices]
    paid_rows = (
        db.query(
            PaymentAllocation.invoice_id,
            func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0),
        )
        .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
        .filter(
            PaymentAllocation.business_id == business_id,
            PaymentAllocation.invoice_id.in_(inv_ids),
            PaymentReceipt.status == PaymentStatus.RECORDED,
        )
        .group_by(PaymentAllocation.invoice_id)
        .all()
    )
    paid_map = {inv_id: money(Decimal(str(amt))) for inv_id, amt in paid_rows}

    result = []
    for inv in invoices:
        paid = paid_map.get(inv.id, Decimal("0.00"))
        remaining = money(money(inv.grand_total) - paid)
        if remaining > Decimal("0.00"):
            result.append(
                {
                    "invoice": inv,
                    "id": inv.id,
                    "number": inv.number,
                    "issue_date": inv.issue_date,
                    "financial_year": inv.financial_year,
                    "voucher_type": inv.voucher_type or "INV",
                    "voucher_number": inv.voucher_number or inv.number,
                    "grand_total": money(inv.grand_total),
                    "paid_amount": paid,
                    "remaining_balance": remaining,
                }
            )
    return result


def _unique_partial_voucher_number(db: Session, business_id: int, voucher_type: str, base_ref: str) -> str:
    existing_count = (
        db.query(func.count(CustomerTransaction.id))
        .filter(
            CustomerTransaction.business_id == business_id,
            CustomerTransaction.voucher_type == voucher_type,
            CustomerTransaction.entry_type == TransactionEntryType.PAYMENT,
        )
        .scalar()
        or 0
    )
    seq = existing_count + 1
    while True:
        candidate = f"{base_ref}/P{seq}"
        clash_txn = (
            db.query(CustomerTransaction.id)
            .filter_by(business_id=business_id, voucher_type=voucher_type, voucher_number=candidate)
            .first()
        )
        clash_pmt = (
            db.query(PaymentReceipt.id)
            .filter_by(business_id=business_id, voucher_type=voucher_type, voucher_number=candidate)
            .first()
        )
        if not clash_txn and not clash_pmt:
            return candidate
        seq += 1


_SQLITE_LOCKS: dict[int, threading.RLock] = defaultdict(threading.RLock)


def _resolve_allocations_and_classify(
    db: Session,
    business: Business,
    customer: Customer,
    receipt_date,
    amt: Decimal,
    payment_mode: PaymentMode,
    account_name: str,
    transaction_reference: str | None,
    narration: str | None,
    allocations_in: list[PaymentAllocationIn] | None,
    allocation_mode: str | None = None,
    existing_voucher: tuple[str, str, SettlementStatus] | None = None,
):
    outstanding_before = get_customer_balance(db, business.id, customer.id)
    outstanding_invs = get_outstanding_invoices(db, business.id, customer.id, lock=True)
    inv_map = {row["id"]: row for row in outstanding_invs}

    mode_upper = (allocation_mode or "").strip().upper()
    resolved_allocations: list[tuple[Invoice, Decimal]] = []
    if mode_upper == "UNALLOCATED":
        # User explicitly chose not to allocate to any invoice
        resolved_allocations = []
    elif allocations_in:
        total_req = Decimal("0.00")
        seen_ids: set[int] = set()
        for item in allocations_in:
            if item.invoice_id in seen_ids:
                raise HTTPException(422, f"Duplicate invoice allocation for invoice {item.invoice_id}")
            seen_ids.add(item.invoice_id)
            alloc_amt = money(item.amount)
            if alloc_amt <= Decimal("0.00"):
                raise HTTPException(422, "Allocation amount must be positive")
            row = inv_map.get(item.invoice_id)
            if not row:
                raise HTTPException(
                    422,
                    f"Invoice {item.invoice_id} is not an eligible outstanding issued invoice for this customer and business",
                )
            if alloc_amt > row["remaining_balance"]:
                raise HTTPException(
                    422,
                    f"Allocation ₹{alloc_amt:.2f} exceeds remaining balance ₹{row['remaining_balance']:.2f} on {row['number']}",
                )
            total_req += alloc_amt
            resolved_allocations.append((row["invoice"], alloc_amt))
        if total_req > amt:
            raise HTTPException(422, "Total allocated amount cannot exceed amount received")
    elif mode_upper == "EXPLICIT":
        # Explicit mode with empty selections must NOT silently allocate via FIFO
        resolved_allocations = []
    elif outstanding_before > Decimal("0.00") and outstanding_invs:
        budget = min(amt, outstanding_before)
        for row in outstanding_invs:
            if budget <= Decimal("0.00"):
                break
            take = min(budget, row["remaining_balance"])
            if take > Decimal("0.00"):
                resolved_allocations.append((row["invoice"], money(take)))
                budget = money(budget - take)

    total_allocated = money(sum((a for _, a in resolved_allocations), Decimal("0.00")))
    primary_invoice: Invoice | None = resolved_allocations[0][0] if resolved_allocations else None

    receipt_fy = date_to_fy_short(receipt_date)
    mode_kind = VoucherSeriesKind.CR if payment_mode == PaymentMode.CASH else VoucherSeriesKind.BR
    mode_prefix = "CR" if payment_mode == PaymentMode.CASH else "BR"
    mode_label = payment_mode.value.replace("_", " ").title()
    ref_suffix = f" (Ref: {transaction_reference})" if transaction_reference else ""
    base_narration = (narration or f"Payment received via {mode_label} - {account_name}").strip() + ref_suffix

    def _reuse_or_alloc(target_vtype: str, alloc_fn):
        if existing_voucher and existing_voucher[0] == target_vtype:
            return existing_voucher[0], existing_voucher[1]
        return alloc_fn()

    if outstanding_before <= Decimal("0.00"):
        settlement_status = SettlementStatus.ADVANCE
        vtype, vno = _reuse_or_alloc(
            "ADV",
            lambda: allocate_series_number(db, business.id, VoucherSeriesKind.ADV, "ADV", receipt_fy),
        )
        excess_advance = amt
        ledger_entries = [
            {
                "entry_type": TransactionEntryType.ADVANCE,
                "voucher_type": vtype,
                "voucher_number": vno,
                "credit_amount": amt,
                "invoice_id": None,
                "narration": f"{base_narration} [Advance]",
            }
        ]
    elif amt < outstanding_before:
        settlement_status = SettlementStatus.PARTIAL
        if primary_invoice and primary_invoice.voucher_type:
            vtype = primary_invoice.voucher_type
            base_ref = primary_invoice.voucher_number or str(primary_invoice.id)
        else:
            vtype = get_active_invoice_voucher_type(db, business.id, receipt_date)
            base_ref = f"OB-{customer.id}"
        vno = (
            existing_voucher[1]
            if existing_voucher and existing_voucher[0] == vtype and existing_voucher[2] == SettlementStatus.PARTIAL
            else _unique_partial_voucher_number(db, business.id, vtype, base_ref)
        )
        excess_advance = Decimal("0.00")
        ledger_entries = [
            {
                "entry_type": TransactionEntryType.PAYMENT,
                "voucher_type": vtype,
                "voucher_number": vno,
                "credit_amount": amt,
                "invoice_id": primary_invoice.id if primary_invoice else None,
                "narration": base_narration,
            }
        ]
    elif amt == outstanding_before:
        settlement_status = SettlementStatus.FULL_SETTLEMENT
        vtype, vno = _reuse_or_alloc(
            mode_prefix,
            lambda: allocate_series_number(db, business.id, mode_kind, mode_prefix, receipt_fy),
        )
        excess_advance = Decimal("0.00")
        ledger_entries = [
            {
                "entry_type": TransactionEntryType.PAYMENT,
                "voucher_type": vtype,
                "voucher_number": vno,
                "credit_amount": amt,
                "invoice_id": primary_invoice.id if primary_invoice else None,
                "narration": base_narration,
            }
        ]
    else:
        settlement_status = SettlementStatus.OVERPAYMENT_SPLIT
        settled_portion = outstanding_before
        excess_advance = money(amt - outstanding_before)
        vtype, vno = _reuse_or_alloc(
            mode_prefix,
            lambda: allocate_series_number(db, business.id, mode_kind, mode_prefix, receipt_fy),
        )
        adv_type, adv_no = allocate_series_number(db, business.id, VoucherSeriesKind.ADV, "ADV", receipt_fy)
        ledger_entries = [
            {
                "entry_type": TransactionEntryType.PAYMENT,
                "voucher_type": vtype,
                "voucher_number": vno,
                "credit_amount": settled_portion,
                "invoice_id": primary_invoice.id if primary_invoice else None,
                "narration": f"{base_narration} [Settled Outstanding]",
            },
            {
                "entry_type": TransactionEntryType.ADVANCE,
                "voucher_type": adv_type,
                "voucher_number": adv_no,
                "credit_amount": excess_advance,
                "invoice_id": None,
                "narration": f"{base_narration} [Excess Advance]",
            },
        ]

    return {
        "receipt_fy": receipt_fy,
        "vtype": vtype,
        "vno": vno,
        "settlement_status": settlement_status,
        "total_allocated": total_allocated,
        "excess_advance": excess_advance,
        "resolved_allocations": resolved_allocations,
        "ledger_entries": ledger_entries,
    }


def record_payment(db: Session, business: Business, data: PaymentIn, user: User | None = None) -> PaymentReceipt:
    is_sqlite = db.get_bind().dialect.name == "sqlite"
    guard = _SQLITE_LOCKS[business.id] if is_sqlite else nullcontext()
    with guard:
        return _record_payment_locked(db, business, data, user)


def _record_payment_locked(db: Session, business: Business, data: PaymentIn, user: User | None = None) -> PaymentReceipt:
    if data.idempotency_key:
        existing = (
            db.query(PaymentReceipt)
            .filter_by(business_id=business.id, idempotency_key=data.idempotency_key)
            .first()
        )
        if existing:
            return existing

    amt = money(data.amount)
    if amt <= Decimal("0.00"):
        raise HTTPException(422, "Payment amount must be greater than zero")
    assert_period_open(business, data.receipt_date)

    customer = (
        db.query(Customer)
        .filter_by(id=data.customer_id, business_id=business.id)
        .with_for_update()
        .first()
    )
    if not customer:
        raise HTTPException(404, "Customer not found")

    plan = _resolve_allocations_and_classify(
        db=db,
        business=business,
        customer=customer,
        receipt_date=data.receipt_date,
        amt=amt,
        payment_mode=data.payment_mode,
        account_name=data.account_name.strip(),
        transaction_reference=data.transaction_reference.strip() if data.transaction_reference else None,
        narration=data.narration.strip() if data.narration else None,
        allocations_in=data.allocations,
        allocation_mode=getattr(data, "allocation_mode", None),
    )

    receipt = PaymentReceipt(
        business_id=business.id,
        customer_id=customer.id,
        receipt_date=data.receipt_date,
        financial_year=plan["receipt_fy"],
        amount=amt,
        payment_mode=data.payment_mode,
        account_name=data.account_name.strip(),
        transaction_reference=data.transaction_reference.strip() if data.transaction_reference else None,
        narration=data.narration.strip() if data.narration else None,
        voucher_type=plan["vtype"],
        voucher_number=plan["vno"],
        settlement_status=plan["settlement_status"],
        allocated_amount=plan["total_allocated"],
        excess_advance_amount=plan["excess_advance"],
        idempotency_key=data.idempotency_key,
        status=PaymentStatus.RECORDED,
        created_by=user.id if user else None,
    )
    db.add(receipt)
    db.flush()

    for inv, alloc_amt in plan["resolved_allocations"]:
        db.add(
            PaymentAllocation(
                business_id=business.id,
                payment_receipt_id=receipt.id,
                invoice_id=inv.id,
                allocated_amount=alloc_amt,
            )
        )

    for entry in plan["ledger_entries"]:
        db.add(
            CustomerTransaction(
                business_id=business.id,
                customer_id=customer.id,
                transaction_date=data.receipt_date,
                financial_year=plan["receipt_fy"],
                entry_type=entry["entry_type"],
                voucher_type=entry["voucher_type"],
                voucher_number=entry["voucher_number"],
                debit_amount=Decimal("0.00"),
                credit_amount=entry["credit_amount"],
                narration=entry["narration"],
                source_type="PAYMENT_RECEIPT",
                source_id=receipt.id,
                invoice_id=entry["invoice_id"],
                payment_receipt_id=receipt.id,
                created_by=user.id if user else None,
            )
        )

    db.commit()
    db.refresh(receipt)
    return receipt


def update_payment(
    db: Session,
    business: Business,
    payment_id: int,
    data: PaymentUpdateIn,
    user: User | None = None,
) -> PaymentReceipt:
    """Update a recorded payment/credit in place and update its Party Ledger rows directly without adding reversal rows."""
    is_sqlite = db.get_bind().dialect.name == "sqlite"
    guard = _SQLITE_LOCKS[business.id] if is_sqlite else nullcontext()
    with guard:
        receipt = (
            db.query(PaymentReceipt)
            .filter_by(id=payment_id, business_id=business.id)
            .with_for_update()
            .first()
        )
        if not receipt:
            raise HTTPException(404, "Payment receipt not found")
        if receipt.status == PaymentStatus.REVERSED:
            raise HTTPException(409, "Reversed payments cannot be edited")

        amt = money(data.amount)
        if amt <= Decimal("0.00"):
            raise HTTPException(422, "Payment amount must be greater than zero")
        assert_period_open(business, receipt.receipt_date)
        assert_period_open(business, data.receipt_date)

        customer = (
            db.query(Customer)
            .filter_by(id=receipt.customer_id, business_id=business.id)
            .with_for_update()
            .first()
        )
        if not customer:
            raise HTTPException(404, "Customer not found")

        old_voucher = (receipt.voucher_type, receipt.voucher_number, receipt.settlement_status)

        # Remove prior allocations and ledger rows for this payment in place before re-evaluating balances
        db.query(PaymentAllocation).filter_by(business_id=business.id, payment_receipt_id=receipt.id).delete()
        db.query(CustomerTransaction).filter_by(business_id=business.id, payment_receipt_id=receipt.id).delete()
        db.flush()

        plan = _resolve_allocations_and_classify(
            db=db,
            business=business,
            customer=customer,
            receipt_date=data.receipt_date,
            amt=amt,
            payment_mode=data.payment_mode,
            account_name=data.account_name.strip(),
            transaction_reference=data.transaction_reference.strip() if data.transaction_reference else None,
            narration=data.narration.strip() if data.narration else None,
            allocations_in=data.allocations,
            allocation_mode=getattr(data, "allocation_mode", None),
            existing_voucher=old_voucher,
        )

        receipt.receipt_date = data.receipt_date
        receipt.financial_year = plan["receipt_fy"]
        receipt.amount = amt
        receipt.payment_mode = data.payment_mode
        receipt.account_name = data.account_name.strip()
        receipt.transaction_reference = data.transaction_reference.strip() if data.transaction_reference else None
        receipt.narration = data.narration.strip() if data.narration else None
        receipt.voucher_type = plan["vtype"]
        receipt.voucher_number = plan["vno"]
        receipt.settlement_status = plan["settlement_status"]
        receipt.allocated_amount = plan["total_allocated"]
        receipt.excess_advance_amount = plan["excess_advance"]
        db.flush()

        for inv, alloc_amt in plan["resolved_allocations"]:
            db.add(
                PaymentAllocation(
                    business_id=business.id,
                    payment_receipt_id=receipt.id,
                    invoice_id=inv.id,
                    allocated_amount=alloc_amt,
                )
            )

        for entry in plan["ledger_entries"]:
            db.add(
                CustomerTransaction(
                    business_id=business.id,
                    customer_id=customer.id,
                    transaction_date=data.receipt_date,
                    financial_year=plan["receipt_fy"],
                    entry_type=entry["entry_type"],
                    voucher_type=entry["voucher_type"],
                    voucher_number=entry["voucher_number"],
                    debit_amount=Decimal("0.00"),
                    credit_amount=entry["credit_amount"],
                    narration=entry["narration"],
                    source_type="PAYMENT_RECEIPT",
                    source_id=receipt.id,
                    invoice_id=entry["invoice_id"],
                    payment_receipt_id=receipt.id,
                    created_by=user.id if user else receipt.created_by,
                )
            )

        db.commit()
        db.refresh(receipt)
        return receipt


def preview_payment_classification(
    db: Session,
    business_id: int,
    customer_id: int,
    amount: Decimal,
    payment_mode: PaymentMode,
    receipt_date,
    primary_invoice_id: int | None = None,
) -> dict:
    outstanding_before = get_customer_balance(db, business_id, customer_id)
    amt = money(amount)
    mode_prefix = "CR" if payment_mode == PaymentMode.CASH else "BR"
    outstanding_after = money(outstanding_before - amt)

    if outstanding_before <= Decimal("0.00"):
        classification = "ADVANCE"
        voucher_type = "ADV"
        message = f"Customer has no receivable balance. ₹{amt:.2f} will be recorded as Customer Advance."
    elif amt < outstanding_before:
        classification = "PARTIAL"
        if primary_invoice_id:
            inv = db.query(Invoice).filter_by(id=primary_invoice_id, business_id=business_id).first()
            voucher_type = inv.voucher_type if inv and inv.voucher_type else get_active_invoice_voucher_type(db, business_id, receipt_date)
        else:
            voucher_type = get_active_invoice_voucher_type(db, business_id, receipt_date)
        message = f"Partial payment under {voucher_type}. Remaining outstanding: {balance_label(outstanding_after)}."
    elif amt == outstanding_before:
        classification = "FULL_SETTLEMENT"
        voucher_type = mode_prefix
        message = f"Final settlement! Outstanding becomes ₹0.00 — classified as {mode_prefix}."
    else:
        classification = "OVERPAYMENT_SPLIT"
        voucher_type = f"{mode_prefix} + ADV"
        excess = money(amt - outstanding_before)
        message = f"Split entry: ₹{outstanding_before:.2f} settled via {mode_prefix}, and ₹{excess:.2f} excess recorded as Customer Advance."

    return {
        "outstanding_before": str(outstanding_before),
        "outstanding_before_display": balance_label(outstanding_before),
        "outstanding_after": str(outstanding_after),
        "outstanding_after_display": balance_label(outstanding_after),
        "classification": classification,
        "voucher_type": voucher_type,
        "message": message,
    }


def reverse_payment(db: Session, business: Business, payment_id: int, reason: str, user: User | None = None) -> PaymentReceipt:
    receipt = db.query(PaymentReceipt).filter_by(id=payment_id, business_id=business.id).with_for_update().first()
    if not receipt:
        raise HTTPException(404, "Payment receipt not found")
    if receipt.status == PaymentStatus.REVERSED:
        return receipt
    if not reason.strip():
        raise HTTPException(422, "Reversal reason is required")
    assert_period_open(business, datetime.now(timezone.utc).date())

    receipt.status = PaymentStatus.REVERSED
    receipt.reversed_at = datetime.now(timezone.utc)
    receipt.reversal_reason = reason.strip()

    record_adjustment(
        db=db,
        business=business,
        customer_id=receipt.customer_id,
        adjustment_date=datetime.now(timezone.utc).date(),
        adjustment_type=AdjustmentType.PAYMENT_REVERSAL,
        debit_amount=money(receipt.amount),
        credit_amount=Decimal("0.00"),
        reason=f"Reversal of {receipt.voucher_type}/{receipt.voucher_number}: {reason.strip()}",
        user=user,
        reference_type="PAYMENT_RECEIPT",
        reference_id=receipt.id,
        voucher_type_override=f"{receipt.voucher_type}/REV",
        voucher_number_override=f"{receipt.voucher_number}/REV",
        entry_type=TransactionEntryType.REVERSAL,
        payment_receipt_id=receipt.id,
        autocommit=False,
    )
    db.commit()
    db.refresh(receipt)
    return receipt
