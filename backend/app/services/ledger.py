from datetime import date
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models import (
    AdjustmentType,
    BalanceType,
    Business,
    Customer,
    CustomerTransaction,
    FinancialAdjustment,
    Invoice,
    InvoiceItem,
    OpeningBalance,
    PaymentAllocation,
    PaymentReceipt,
    TransactionEntryType,
    User,
    VoucherSeriesKind,
)
from app.services.audit import assert_period_open
from app.services.financial_year import date_to_fy_short, fy_date_range
from app.services.gst import money
from app.services.vouchers import allocate_series_number


def balance_label(amount: Decimal) -> str:
    val = money(amount)
    if val > Decimal("0.00"):
        return f"{val:.2f} Dr"
    if val < Decimal("0.00"):
        return f"{abs(val):.2f} Cr"
    return "0.00"


def get_customer_balance(
    db: Session,
    business_id: int,
    customer_id: int,
    up_to_date: date | None = None,
    strictly_before: date | None = None,
) -> Decimal:
    q = db.query(
        func.coalesce(func.sum(CustomerTransaction.debit_amount - CustomerTransaction.credit_amount), 0)
    ).filter(
        CustomerTransaction.business_id == business_id,
        CustomerTransaction.customer_id == customer_id,
    )
    if strictly_before is not None:
        q = q.filter(CustomerTransaction.transaction_date < strictly_before)
    elif up_to_date is not None:
        q = q.filter(CustomerTransaction.transaction_date <= up_to_date)
    raw = q.scalar() or Decimal("0.00")
    return money(Decimal(str(raw)))


def record_opening_balance(
    db: Session,
    business: Business,
    customer_id: int,
    amount: Decimal,
    balance_type: BalanceType,
    effective_date: date,
    narration: str,
    user: User | None = None,
) -> OpeningBalance:
    customer = db.query(Customer).filter_by(id=customer_id, business_id=business.id).with_for_update().first()
    if not customer:
        raise HTTPException(404, "Customer not found")
    existing = db.query(OpeningBalance).filter_by(business_id=business.id, customer_id=customer_id).first()
    if existing:
        raise HTTPException(409, "Opening balance already recorded for this customer. Use an auditable adjustment to modify it.")
    amt = money(amount)
    if amt < Decimal("0.00"):
        raise HTTPException(422, "Opening balance amount cannot be negative")
    assert_period_open(business, effective_date)

    fy = date_to_fy_short(effective_date)
    ob = OpeningBalance(
        business_id=business.id,
        customer_id=customer_id,
        amount=amt,
        balance_type=balance_type,
        effective_date=effective_date,
        financial_year=fy,
        narration=narration.strip() or "Opening Balance",
        created_by=user.id if user else None,
    )
    db.add(ob)
    db.flush()

    debit_amt = amt if balance_type == BalanceType.DR else Decimal("0.00")
    credit_amt = amt if balance_type == BalanceType.CR else Decimal("0.00")
    txn = CustomerTransaction(
        business_id=business.id,
        customer_id=customer_id,
        transaction_date=effective_date,
        financial_year=fy,
        entry_type=TransactionEntryType.OPENING_BALANCE,
        voucher_type="OB",
        voucher_number=f"OB-{customer_id}",
        debit_amount=debit_amt,
        credit_amount=credit_amt,
        narration=ob.narration,
        source_type="OPENING_BALANCE",
        source_id=ob.id,
        created_by=user.id if user else None,
    )
    db.add(txn)
    db.commit()
    db.refresh(ob)
    return ob


def record_adjustment(
    db: Session,
    business: Business,
    customer_id: int,
    adjustment_date: date,
    adjustment_type: AdjustmentType,
    debit_amount: Decimal,
    credit_amount: Decimal,
    reason: str,
    user: User | None = None,
    reference_type: str | None = None,
    reference_id: int | None = None,
    voucher_type_override: str | None = None,
    voucher_number_override: str | None = None,
    entry_type: TransactionEntryType = TransactionEntryType.ADJUSTMENT,
    invoice_id: int | None = None,
    payment_receipt_id: int | None = None,
    autocommit: bool = True,
) -> FinancialAdjustment:
    customer = db.query(Customer).filter_by(id=customer_id, business_id=business.id).with_for_update().first()
    if not customer:
        raise HTTPException(404, "Customer not found")

    dr = money(debit_amount)
    cr = money(credit_amount)
    if (dr <= 0 and cr <= 0) or (dr > 0 and cr > 0):
        raise HTTPException(422, "Adjustment must specify either a positive debit or a positive credit amount")
    if not reason.strip():
        raise HTTPException(422, "Adjustment reason is required for audit trail")
    assert_period_open(business, adjustment_date)

    fy = date_to_fy_short(adjustment_date)
    if voucher_type_override and voucher_number_override:
        vtype, vno = voucher_type_override, voucher_number_override
    else:
        vtype, vno = allocate_series_number(db, business.id, VoucherSeriesKind.ADJ, "ADJ", fy)

    adj = FinancialAdjustment(
        business_id=business.id,
        customer_id=customer_id,
        adjustment_date=adjustment_date,
        financial_year=fy,
        adjustment_type=adjustment_type,
        debit_amount=dr,
        credit_amount=cr,
        voucher_type=vtype,
        voucher_number=vno,
        reference_type=reference_type,
        reference_id=reference_id,
        reason=reason.strip(),
        created_by=user.id if user else None,
    )
    db.add(adj)
    db.flush()

    txn = CustomerTransaction(
        business_id=business.id,
        customer_id=customer_id,
        transaction_date=adjustment_date,
        financial_year=fy,
        entry_type=entry_type,
        voucher_type=vtype,
        voucher_number=vno,
        debit_amount=dr,
        credit_amount=cr,
        narration=adj.reason,
        source_type="FINANCIAL_ADJUSTMENT",
        source_id=adj.id,
        invoice_id=invoice_id,
        payment_receipt_id=payment_receipt_id,
        created_by=user.id if user else None,
    )
    db.add(txn)
    if autocommit:
        db.commit()
        db.refresh(adj)
    return adj


def resolve_date_filters(
    from_date: date | None,
    to_date: date | None,
    financial_year: str | None,
) -> tuple[date | None, date | None]:
    if financial_year and financial_year.upper() != "ALL":
        fy_start, fy_end = fy_date_range(financial_year)
        return from_date or fy_start, to_date or fy_end
    return from_date, to_date


def get_customer_ledger(
    db: Session,
    business_id: int,
    customer_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    voucher_type: str | None = None,
    transaction_type: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    customer = db.query(Customer).filter_by(id=customer_id, business_id=business_id).first()
    if not customer:
        raise HTTPException(404, "Customer not found")

    eff_from, eff_to = resolve_date_filters(from_date, to_date, financial_year)
    if eff_from and eff_to and eff_from > eff_to:
        raise HTTPException(422, "from_date cannot be after to_date")

    opening_balance = (
        get_customer_balance(db, business_id, customer_id, strictly_before=eff_from)
        if eff_from is not None
        else Decimal("0.00")
    )

    period_q = db.query(CustomerTransaction).filter(
        CustomerTransaction.business_id == business_id,
        CustomerTransaction.customer_id == customer_id,
    )
    if eff_from is not None:
        period_q = period_q.filter(CustomerTransaction.transaction_date >= eff_from)
    if eff_to is not None:
        period_q = period_q.filter(CustomerTransaction.transaction_date <= eff_to)

    period_totals = db.query(
        func.coalesce(func.sum(CustomerTransaction.debit_amount), 0),
        func.coalesce(func.sum(CustomerTransaction.credit_amount), 0),
    ).filter(
        CustomerTransaction.business_id == business_id,
        CustomerTransaction.customer_id == customer_id,
    )
    if eff_from is not None:
        period_totals = period_totals.filter(CustomerTransaction.transaction_date >= eff_from)
    if eff_to is not None:
        period_totals = period_totals.filter(CustomerTransaction.transaction_date <= eff_to)
    tot_dr_raw, tot_cr_raw = period_totals.one()
    total_debit = money(Decimal(str(tot_dr_raw)))
    total_credit = money(Decimal(str(tot_cr_raw)))
    closing_balance = money(opening_balance + total_debit - total_credit)
    current_outstanding = get_customer_balance(db, business_id, customer_id)

    # Compute chronological running balance over the period using window function
    running_subq = period_q.with_entities(
        CustomerTransaction.id.label("id"),
        CustomerTransaction.transaction_date.label("transaction_date"),
        CustomerTransaction.financial_year.label("financial_year"),
        CustomerTransaction.entry_type.label("entry_type"),
        CustomerTransaction.voucher_type.label("voucher_type"),
        CustomerTransaction.voucher_number.label("voucher_number"),
        CustomerTransaction.debit_amount.label("debit_amount"),
        CustomerTransaction.credit_amount.label("credit_amount"),
        CustomerTransaction.narration.label("narration"),
        CustomerTransaction.source_type.label("source_type"),
        CustomerTransaction.source_id.label("source_id"),
        CustomerTransaction.invoice_id.label("invoice_id"),
        CustomerTransaction.payment_receipt_id.label("payment_receipt_id"),
        CustomerTransaction.created_at.label("created_at"),
        (
            opening_balance
            + func.sum(CustomerTransaction.debit_amount - CustomerTransaction.credit_amount).over(
                order_by=(CustomerTransaction.transaction_date.asc(), CustomerTransaction.id.asc())
            )
        ).label("running_balance"),
    ).subquery()

    filtered = db.query(running_subq)
    if voucher_type and voucher_type.upper() != "ALL":
        filtered = filtered.filter(running_subq.c.voucher_type == voucher_type)
    if transaction_type:
        tt = transaction_type.upper()
        if tt == "DEBIT":
            filtered = filtered.filter(running_subq.c.debit_amount > 0)
        elif tt == "CREDIT":
            filtered = filtered.filter(running_subq.c.credit_amount > 0)

    total_rows = filtered.count()
    page = max(1, page)
    page_size = max(1, min(page_size, 500))
    rows = (
        filtered.order_by(running_subq.c.transaction_date.asc(), running_subq.c.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    inv_ids = [
        r.invoice_id
        for r in rows
        if r.invoice_id and (r.entry_type.value if hasattr(r.entry_type, "value") else str(r.entry_type)) == "INVOICE"
    ]
    items_by_inv: dict[int, list[dict]] = {}
    if inv_ids:
        inv_items = (
            db.query(InvoiceItem)
            .filter(InvoiceItem.invoice_id.in_(inv_ids))
            .order_by(InvoiceItem.invoice_id.asc(), InvoiceItem.position.asc())
            .all()
        )
        for it in inv_items:
            items_by_inv.setdefault(it.invoice_id, []).append(
                {
                    "description": it.description,
                    "quantity": f"{it.quantity.normalize():f}" if it.quantity % 1 == 0 else str(it.quantity),
                    "unit": it.unit,
                }
            )

    pmt_ids = list({r.payment_receipt_id for r in rows if r.payment_receipt_id})
    allocs_by_pmt: dict[int, list[dict]] = {}
    pmt_meta: dict[int, PaymentReceipt] = {}
    if pmt_ids:
        pmt_rows = (
            db.query(PaymentReceipt)
            .filter(PaymentReceipt.business_id == business_id, PaymentReceipt.id.in_(pmt_ids))
            .all()
        )
        pmt_meta = {p.id: p for p in pmt_rows}
        alloc_rows = (
            db.query(PaymentAllocation, Invoice)
            .join(Invoice, PaymentAllocation.invoice_id == Invoice.id)
            .filter(
                PaymentAllocation.business_id == business_id,
                PaymentAllocation.payment_receipt_id.in_(pmt_ids),
            )
            .order_by(Invoice.issue_date.asc(), Invoice.id.asc())
            .all()
        )
        for alloc, inv in alloc_rows:
            allocs_by_pmt.setdefault(alloc.payment_receipt_id, []).append(
                {
                    "invoice_id": inv.id,
                    "invoice_number": inv.number or f"#{inv.id}",
                    "voucher_type": inv.voucher_type or "INV",
                    "allocated_amount": str(money(alloc.allocated_amount)),
                }
            )

    items = []
    for r in rows:
        rb = money(Decimal(str(r.running_balance)))
        etype = r.entry_type.value if hasattr(r.entry_type, "value") else str(r.entry_type)
        inv_line_items = items_by_inv.get(r.invoice_id, []) if etype == "INVOICE" and r.invoice_id else []
        particulars = inv_line_items[0]["description"] if inv_line_items else r.narration
        extra_items = inv_line_items[1:] if len(inv_line_items) > 1 else []
        linked_allocs = (
            allocs_by_pmt.get(r.payment_receipt_id, [])
            if r.payment_receipt_id and etype == "PAYMENT"
            else []
        )
        pmt_obj = pmt_meta.get(r.payment_receipt_id) if r.payment_receipt_id else None
        if etype == "PAYMENT" and linked_allocs:
            allocation_label = "Allocated Payment"
        elif etype == "ADVANCE" or r.voucher_type == "ADV":
            allocation_label = "Customer Advance"
        elif etype == "PAYMENT" and Decimal(str(r.credit_amount)) > Decimal("0.00"):
            allocation_label = "Unallocated Credit"
        else:
            allocation_label = None
        items.append(
            {
                "id": r.id,
                "transaction_date": r.transaction_date.isoformat(),
                "financial_year": r.financial_year,
                "entry_type": etype,
                "voucher_type": r.voucher_type,
                "voucher_number": r.voucher_number,
                "particulars": particulars,
                "first_item_qty": inv_line_items[0]["quantity"] if inv_line_items else None,
                "extra_items": extra_items,
                "debit_amount": str(money(Decimal(str(r.debit_amount)))),
                "credit_amount": str(money(Decimal(str(r.credit_amount)))),
                "running_balance": str(rb),
                "running_balance_display": balance_label(rb),
                "source_type": r.source_type,
                "source_id": r.source_id,
                "invoice_id": r.invoice_id,
                "payment_receipt_id": r.payment_receipt_id,
                "allocations": linked_allocs,
                "allocation_label": allocation_label,
                "payment_mode": pmt_obj.payment_mode.value if (pmt_obj and hasattr(pmt_obj.payment_mode, "value")) else (str(pmt_obj.payment_mode) if pmt_obj else None),
                "payment_status": pmt_obj.status.value if (pmt_obj and hasattr(pmt_obj.status, "value")) else (str(pmt_obj.status) if pmt_obj else None),
            }
        )

    distinct_vtypes = [
        v[0]
        for v in db.query(CustomerTransaction.voucher_type)
        .filter_by(business_id=business_id, customer_id=customer_id)
        .distinct()
        .order_by(CustomerTransaction.voucher_type)
        .all()
    ]

    return {
        "customer": {
            "id": customer.id,
            "company_name": customer.company_name,
            "billing_address": customer.billing_address,
            "gstin": customer.gstin,
            "state": customer.state,
            "state_code": customer.state_code,
            "area": customer.area,
            "phone": customer.phone,
            "email": customer.email,
            "active": customer.active,
        },
        "period": {
            "from_date": eff_from.isoformat() if eff_from else None,
            "to_date": eff_to.isoformat() if eff_to else None,
            "financial_year": financial_year,
        },
        "summary": {
            "opening_balance": str(opening_balance),
            "opening_balance_display": balance_label(opening_balance),
            "total_debit": str(total_debit),
            "total_credit": str(total_credit),
            "closing_balance": str(closing_balance),
            "closing_balance_display": balance_label(closing_balance),
            "outstanding_amount": str(current_outstanding),
            "outstanding_amount_display": balance_label(current_outstanding),
        },
        "voucher_types": distinct_vtypes,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_items": total_rows,
            "total_pages": max(1, (total_rows + page_size - 1) // page_size),
        },
        "transactions": items,
    }


def get_outstanding_balances_report(
    db: Session,
    business_id: int,
    area: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    include_inactive: bool = True,
) -> dict:
    eff_from, eff_to = resolve_date_filters(from_date, to_date, financial_year)
    cq = db.query(Customer).filter(Customer.business_id == business_id)
    if area and area.upper() != "ALL":
        cq = cq.filter(Customer.area == area)
    if not include_inactive:
        cq = cq.filter(Customer.active.is_(True))
    customers = cq.order_by(Customer.company_name.asc()).all()

    rows = []
    grand_opening = Decimal("0.00")
    grand_debit = Decimal("0.00")
    grand_credit = Decimal("0.00")
    grand_closing = Decimal("0.00")

    for c in customers:
        ob = (
            get_customer_balance(db, business_id, c.id, strictly_before=eff_from)
            if eff_from is not None
            else Decimal("0.00")
        )
        tq = db.query(
            func.coalesce(func.sum(CustomerTransaction.debit_amount), 0),
            func.coalesce(func.sum(CustomerTransaction.credit_amount), 0),
        ).filter(CustomerTransaction.business_id == business_id, CustomerTransaction.customer_id == c.id)
        if eff_from is not None:
            tq = tq.filter(CustomerTransaction.transaction_date >= eff_from)
        if eff_to is not None:
            tq = tq.filter(CustomerTransaction.transaction_date <= eff_to)
        dr_raw, cr_raw = tq.one()
        dr = money(Decimal(str(dr_raw)))
        cr = money(Decimal(str(cr_raw)))
        cb = money(ob + dr - cr)
        grand_opening += ob
        grand_debit += dr
        grand_credit += cr
        grand_closing += cb
        rows.append(
            {
                "customer_id": c.id,
                "company_name": c.company_name,
                "area": c.area,
                "gstin": c.gstin,
                "active": c.active,
                "opening_balance": str(ob),
                "opening_balance_display": balance_label(ob),
                "total_debit": str(dr),
                "total_credit": str(cr),
                "closing_balance": str(cb),
                "closing_balance_display": balance_label(cb),
            }
        )

    return {
        "period": {
            "from_date": eff_from.isoformat() if eff_from else None,
            "to_date": eff_to.isoformat() if eff_to else None,
            "financial_year": financial_year,
        },
        "totals": {
            "opening_balance": str(money(grand_opening)),
            "total_debit": str(money(grand_debit)),
            "total_credit": str(money(grand_credit)),
            "closing_balance": str(money(grand_closing)),
            "closing_balance_display": balance_label(money(grand_closing)),
        },
        "customers": rows,
    }
