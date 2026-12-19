from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import time
from sqlalchemy import func, text
from sqlalchemy.orm import Session
from app.models import (
    Business,
    Customer,
    CustomerTransaction,
    Invoice,
    InvoiceStatus,
    PaymentAllocation,
    PaymentMode,
    PaymentReceipt,
    PaymentStatus,
)
from app.services.financial_year import date_to_fy_short, fy_date_range, short_to_long_fy
from app.services.gst import money
from app.services.ledger import balance_label


def _resolve_period(
    period: str,
    from_date: date | None,
    to_date: date | None,
    financial_year: str | None,
    today: date,
) -> tuple[date, date, str]:
    p = (period or "fy").lower()
    if p == "today":
        return today, today, date_to_fy_short(today)
    if p == "week":
        start = today - timedelta(days=today.weekday())
        return start, today, date_to_fy_short(today)
    if p == "month":
        return today.replace(day=1), today, date_to_fy_short(today)
    if p == "custom" and (from_date or to_date):
        eff_from = from_date or date(today.year, 4, 1)
        eff_to = to_date or today
        return eff_from, eff_to, financial_year or date_to_fy_short(eff_from)

    fy_short = financial_year or date_to_fy_short(today)
    fy_start, fy_end = fy_date_range(fy_short)
    return from_date or fy_start, to_date or fy_end, fy_short


def _month_iter(start_ym: tuple[int, int], count: int) -> list[tuple[int, int]]:
    y, m = start_ym
    out = []
    for _ in range(count):
        out.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def _month_end(y: int, m: int) -> date:
    if m == 12:
        return date(y, 12, 31)
    return date(y, m + 1, 1) - timedelta(days=1)


def get_dashboard_data(
    db: Session,
    business: Business,
    period: str = "fy",
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    chart_range: str = "fy",
) -> dict:
    today = datetime.now(timezone.utc).date()
    settings = business.settings
    active_fy = settings.active_financial_year if settings and settings.active_financial_year else date_to_fy_short(today)
    eff_from, eff_to, selected_fy = _resolve_period(period, from_date, to_date, financial_year or active_fy, today)

    # 1. Financial Overview Cards (strictly SQL-aggregated)
    inv_rows = (
        db.query(Invoice.id, Invoice.grand_total)
        .filter(
            Invoice.business_id == business.id,
            Invoice.status == InvoiceStatus.ISSUED,
            Invoice.issue_date >= eff_from,
            Invoice.issue_date <= eff_to,
        )
        .all()
    )
    inv_ids = [r[0] for r in inv_rows]
    total_invoiced = money(sum((Decimal(str(r[1])) for r in inv_rows), Decimal("0.00")))
    total_invoices_generated = len(inv_rows)

    paid_map: dict[int, Decimal] = {}
    if inv_ids:
        alloc_rows = (
            db.query(
                PaymentAllocation.invoice_id,
                func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0),
            )
            .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
            .filter(
                PaymentAllocation.business_id == business.id,
                PaymentAllocation.invoice_id.in_(inv_ids),
                PaymentReceipt.status == PaymentStatus.RECORDED,
            )
            .group_by(PaymentAllocation.invoice_id)
            .all()
        )
        paid_map = {iid: money(Decimal(str(amt))) for iid, amt in alloc_rows}

    fully_settled_invoices = sum(
        1 for iid, total in inv_rows if paid_map.get(iid, Decimal("0.00")) >= money(Decimal(str(total)))
    )
    pending_invoices = total_invoices_generated - fully_settled_invoices

    pmt_raw = (
        db.query(func.coalesce(func.sum(PaymentReceipt.amount), 0))
        .filter(
            PaymentReceipt.business_id == business.id,
            PaymentReceipt.status == PaymentStatus.RECORDED,
            PaymentReceipt.receipt_date >= eff_from,
            PaymentReceipt.receipt_date <= eff_to,
        )
        .scalar()
        or 0
    )
    payments_received = money(Decimal(str(pmt_raw)))

    # Reconciled total outstanding balance across all customers from CustomerTransaction
    net_out_raw = (
        db.query(func.coalesce(func.sum(CustomerTransaction.debit_amount - CustomerTransaction.credit_amount), 0))
        .filter(CustomerTransaction.business_id == business.id)
        .scalar()
        or 0
    )
    current_outstanding = money(Decimal(str(net_out_raw)))

    # 2. Revenue & Payment Analytics (Monthly series)
    if chart_range == "6m":
        start_m = today.month - 5
        start_y = today.year
        while start_m <= 0:
            start_m += 12
            start_y -= 1
        months = _month_iter((start_y, start_m), 6)
    elif chart_range == "12m":
        start_m = today.month - 11
        start_y = today.year
        while start_m <= 0:
            start_m += 12
            start_y -= 1
        months = _month_iter((start_y, start_m), 12)
    else:
        fy_start, _ = fy_date_range(selected_fy)
        months = _month_iter((fy_start.year, fy_start.month), 12)

    chart_start_date = date(months[0][0], months[0][1], 1)
    chart_end_date = _month_end(months[-1][0], months[-1][1])

    pre_chart_bal_raw = (
        db.query(func.coalesce(func.sum(CustomerTransaction.debit_amount - CustomerTransaction.credit_amount), 0))
        .filter(
            CustomerTransaction.business_id == business.id,
            CustomerTransaction.transaction_date < chart_start_date,
        )
        .scalar()
        or 0
    )
    running_out = money(Decimal(str(pre_chart_bal_raw)))

    inv_month_rows = (
        db.query(Invoice.issue_date, Invoice.grand_total)
        .filter(
            Invoice.business_id == business.id,
            Invoice.status == InvoiceStatus.ISSUED,
            Invoice.issue_date >= chart_start_date,
            Invoice.issue_date <= chart_end_date,
        )
        .all()
    )
    pmt_month_rows = (
        db.query(PaymentReceipt.receipt_date, PaymentReceipt.amount)
        .filter(
            PaymentReceipt.business_id == business.id,
            PaymentReceipt.status == PaymentStatus.RECORDED,
            PaymentReceipt.receipt_date >= chart_start_date,
            PaymentReceipt.receipt_date <= chart_end_date,
        )
        .all()
    )
    txn_month_rows = (
        db.query(CustomerTransaction.transaction_date, CustomerTransaction.debit_amount, CustomerTransaction.credit_amount)
        .filter(
            CustomerTransaction.business_id == business.id,
            CustomerTransaction.transaction_date >= chart_start_date,
            CustomerTransaction.transaction_date <= chart_end_date,
        )
        .all()
    )

    inv_by_ym: dict[tuple[int, int], Decimal] = {}
    for d, amt in inv_month_rows:
        key = (d.year, d.month)
        inv_by_ym[key] = money(inv_by_ym.get(key, Decimal("0.00")) + Decimal(str(amt)))

    pmt_by_ym: dict[tuple[int, int], Decimal] = {}
    for d, amt in pmt_month_rows:
        key = (d.year, d.month)
        pmt_by_ym[key] = money(pmt_by_ym.get(key, Decimal("0.00")) + Decimal(str(amt)))

    net_by_ym: dict[tuple[int, int], Decimal] = {}
    for d, dr, cr in txn_month_rows:
        key = (d.year, d.month)
        net_by_ym[key] = money(net_by_ym.get(key, Decimal("0.00")) + Decimal(str(dr)) - Decimal(str(cr)))

    analytics = []
    for y, m in months:
        key = (y, m)
        running_out = money(running_out + net_by_ym.get(key, Decimal("0.00")))
        label = date(y, m, 1).strftime("%b %y")
        analytics.append(
            {
                "month": f"{y:04d}-{m:02d}",
                "label": label,
                "invoiced": float(inv_by_ym.get(key, Decimal("0.00"))),
                "collected": float(pmt_by_ym.get(key, Decimal("0.00"))),
                "outstanding_trend": float(running_out),
            }
        )

    # 3. Customer Accounts Summary (SQL-grouped per customer)
    cust_list = db.query(Customer).filter(Customer.business_id == business.id).all()
    cust_map = {c.id: c for c in cust_list}

    bal_rows = (
        db.query(
            CustomerTransaction.customer_id,
            func.coalesce(func.sum(CustomerTransaction.debit_amount - CustomerTransaction.credit_amount), 0),
        )
        .filter(CustomerTransaction.business_id == business.id)
        .group_by(CustomerTransaction.customer_id)
        .all()
    )
    bal_by_cust = {cid: money(Decimal(str(val))) for cid, val in bal_rows}

    inv_agg_rows = (
        db.query(
            Invoice.customer_id,
            func.count(Invoice.id),
            func.coalesce(func.sum(Invoice.grand_total), 0),
        )
        .filter(Invoice.business_id == business.id, Invoice.status == InvoiceStatus.ISSUED)
        .group_by(Invoice.customer_id)
        .all()
    )
    inv_agg = {cid: (int(cnt), money(Decimal(str(tot)))) for cid, cnt, tot in inv_agg_rows if cid}

    pmt_agg_rows = (
        db.query(
            PaymentReceipt.customer_id,
            func.coalesce(func.sum(PaymentReceipt.amount), 0),
            func.max(PaymentReceipt.receipt_date),
        )
        .filter(PaymentReceipt.business_id == business.id, PaymentReceipt.status == PaymentStatus.RECORDED)
        .group_by(PaymentReceipt.customer_id)
        .all()
    )
    pmt_agg = {cid: (money(Decimal(str(tot))), last_dt) for cid, tot, last_dt in pmt_agg_rows}

    outstanding_accounts = []
    for c in cust_list:
        out_bal = bal_by_cust.get(c.id, Decimal("0.00"))
        inv_cnt, inv_tot = inv_agg.get(c.id, (0, Decimal("0.00")))
        pmt_tot, last_pmt = pmt_agg.get(c.id, (Decimal("0.00"), None))
        if out_bal != Decimal("0.00") or inv_cnt > 0 or pmt_tot > Decimal("0.00"):
            outstanding_accounts.append(
                {
                    "customer_id": c.id,
                    "customer_name": c.company_name,
                    "area": c.area,
                    "active": c.active,
                    "total_invoiced": str(inv_tot),
                    "total_paid": str(pmt_tot),
                    "outstanding_balance": str(out_bal),
                    "outstanding_balance_num": out_bal,
                    "outstanding_balance_display": balance_label(out_bal),
                    "last_payment_date": last_pmt.isoformat() if last_pmt else None,
                }
            )
    outstanding_accounts.sort(key=lambda x: x["outstanding_balance_num"], reverse=True)
    for acc in outstanding_accounts:
        acc.pop("outstanding_balance_num", None)

    # 4. Recent Transactions (latest 12)
    recent_txns_rows = (
        db.query(CustomerTransaction)
        .filter(CustomerTransaction.business_id == business.id)
        .order_by(CustomerTransaction.transaction_date.desc(), CustomerTransaction.id.desc())
        .limit(12)
        .all()
    )
    pmt_ids = [t.payment_receipt_id for t in recent_txns_rows if t.payment_receipt_id]
    pmt_status_map = {}
    if pmt_ids:
        for pid, st, s_status in (
            db.query(PaymentReceipt.id, PaymentReceipt.status, PaymentReceipt.settlement_status)
            .filter(PaymentReceipt.id.in_(pmt_ids))
            .all()
        ):
            pmt_status_map[pid] = (st.value, s_status.value)

    recent_transactions = []
    for t in recent_txns_rows:
        c = cust_map.get(t.customer_id)
        etype = t.entry_type.value
        dr = money(t.debit_amount)
        cr = money(t.credit_amount)
        amt = dr if dr > Decimal("0.00") else cr
        if etype == "INVOICE":
            tx_status = "Issued"
        elif etype == "REVERSAL":
            tx_status = "Reversed"
        elif etype == "ADJUSTMENT":
            tx_status = "Adjusted"
        elif etype == "OPENING_BALANCE":
            tx_status = "Opening Balance"
        elif t.payment_receipt_id and t.payment_receipt_id in pmt_status_map:
            pst, s_status = pmt_status_map[t.payment_receipt_id]
            if pst == "REVERSED":
                tx_status = "Reversed"
            elif s_status == "FULL_SETTLEMENT":
                tx_status = "Settled"
            elif s_status == "PARTIAL":
                tx_status = "Partial"
            elif s_status == "OVERPAYMENT_SPLIT":
                tx_status = "Advance" if etype == "ADVANCE" else "Settled"
            else:
                tx_status = "Advance"
        else:
            tx_status = etype.title()

        recent_transactions.append(
            {
                "id": t.id,
                "date": t.transaction_date.isoformat(),
                "customer_id": t.customer_id,
                "customer_name": c.company_name if c else "-",
                "voucher_type": t.voucher_type,
                "voucher_number": t.voucher_number,
                "entry_type": etype,
                "direction": "DR" if dr > Decimal("0.00") else "CR",
                "amount": str(amt),
                "status": tx_status,
                "narration": t.narration,
                "invoice_id": t.invoice_id,
                "payment_receipt_id": t.payment_receipt_id,
            }
        )

    # 5. Payment Alerts & Notifications (strictly real DB records, no fake alerts)
    alerts = []
    all_issued = (
        db.query(Invoice)
        .filter(Invoice.business_id == business.id, Invoice.status == InvoiceStatus.ISSUED)
        .order_by(Invoice.issue_date.asc())
        .all()
    )
    all_issued_ids = [i.id for i in all_issued]
    all_paid_map: dict[int, Decimal] = {}
    if all_issued_ids:
        for iid, amt in (
            db.query(
                PaymentAllocation.invoice_id,
                func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0),
            )
            .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
            .filter(
                PaymentAllocation.business_id == business.id,
                PaymentAllocation.invoice_id.in_(all_issued_ids),
                PaymentReceipt.status == PaymentStatus.RECORDED,
            )
            .group_by(PaymentAllocation.invoice_id)
            .all()
        ):
            all_paid_map[iid] = money(Decimal(str(amt)))

    biz_settings = business.settings
    notify_overdue = bool(biz_settings.notify_overdue_invoices) if biz_settings else True
    notify_outstanding = bool(biz_settings.notify_outstanding_balance) if biz_settings else True
    overdue_days_threshold = int(getattr(biz_settings, "overdue_alert_days", None) or 30) if biz_settings else 30

    for inv in all_issued:
        rem = money(money(inv.grand_total) - all_paid_map.get(inv.id, Decimal("0.00")))
        if rem > Decimal("0.00"):
            age_days = (today - inv.issue_date).days
            cname = cust_map[inv.customer_id].company_name if inv.customer_id in cust_map else "-"
            if notify_overdue and age_days > overdue_days_threshold:
                alerts.append(
                    {
                        "severity": "high",
                        "kind": "OVERDUE_INVOICE",
                        "title": f"Overdue invoice {inv.number} ({age_days} days)",
                        "detail": f"{cname} — ₹ {rem:.2f} unpaid for {age_days} days (threshold: {overdue_days_threshold} days, issued {inv.issue_date.isoformat()})",
                        "customer_id": inv.customer_id,
                        "invoice_id": inv.id,
                    }
                )
            elif notify_outstanding:
                alerts.append(
                    {
                        "severity": "medium",
                        "kind": "OUTSTANDING_INVOICE",
                        "title": f"Unpaid invoice {inv.number}",
                        "detail": f"{cname} — ₹ {rem:.2f} outstanding ({inv.issue_date.isoformat()})",
                        "customer_id": inv.customer_id,
                        "invoice_id": inv.id,
                    }
                )

    draft_count = (
        db.query(func.count(Invoice.id))
        .filter(Invoice.business_id == business.id, Invoice.status == InvoiceStatus.DRAFT)
        .scalar()
        or 0
    )
    if draft_count > 0:
        alerts.append(
            {
                "severity": "info",
                "kind": "DRAFT_INVOICES",
                "title": f"{draft_count} draft invoice(s) pending issuance",
                "detail": "Draft invoices are not posted to customer ledgers until issued.",
                "customer_id": None,
                "invoice_id": None,
            }
        )

    unverified_pmts = (
        db.query(PaymentReceipt)
        .filter(
            PaymentReceipt.business_id == business.id,
            PaymentReceipt.status == PaymentStatus.RECORDED,
            PaymentReceipt.payment_mode.in_([PaymentMode.BANK_TRANSFER, PaymentMode.UPI, PaymentMode.CHEQUE]),
            (PaymentReceipt.transaction_reference.is_(None)) | (PaymentReceipt.transaction_reference == ""),
        )
        .order_by(PaymentReceipt.receipt_date.desc())
        .limit(5)
        .all()
    )
    for up in unverified_pmts:
        cname = cust_map[up.customer_id].company_name if up.customer_id in cust_map else "-"
        alerts.append(
            {
                "severity": "medium",
                "kind": "PAYMENT_VERIFICATION",
                "title": f"Payment {up.voucher_type}/{up.voucher_number} missing reference",
                "detail": f"{cname} — ₹ {up.amount:.2f} via {up.payment_mode.value} has no UTR/Cheque ref.",
                "customer_id": up.customer_id,
                "payment_receipt_id": up.id,
            }
        )

    # 6. Customer Insights (Section 7)
    month_start = today.replace(day=1)
    total_active_customers = sum(1 for c in cust_list if c.active)
    new_customers_this_month = sum(
        1 for c in cust_list if c.created_at and c.created_at.date() >= month_start
    )
    customers_with_outstanding = sum(1 for bal in bal_by_cust.values() if bal > Decimal("0.00"))

    frequently_billed = sorted(
        [
            {
                "customer_id": cid,
                "customer_name": cust_map[cid].company_name,
                "invoice_count": cnt,
                "total_billed": str(tot),
            }
            for cid, (cnt, tot) in inv_agg.items()
            if cid in cust_map
        ],
        key=lambda x: (x["invoice_count"], Decimal(x["total_billed"])),
        reverse=True,
    )[:5]

    highest_purchasing = sorted(
        [
            {
                "customer_id": cid,
                "customer_name": cust_map[cid].company_name,
                "total_billed": str(tot),
                "invoice_count": cnt,
            }
            for cid, (cnt, tot) in inv_agg.items()
            if cid in cust_map
        ],
        key=lambda x: Decimal(x["total_billed"]),
        reverse=True,
    )[:5]

    # 7. Database Health Check (Section 9)
    t0 = time.perf_counter()
    db_ok = False
    dialect = db.get_bind().dialect.name
    try:
        db.execute(text("SELECT 1")).scalar()
        db_ok = True
    except Exception:
        db_ok = False
    db_ms = round((time.perf_counter() - t0) * 1000, 1)

    biz_settings = business.settings
    return {
        "as_of_date": today.isoformat(),
        "active_financial_year": active_fy,
        "active_financial_year_label": short_to_long_fy(active_fy),
        "period": {
            "key": period,
            "from_date": eff_from.isoformat(),
            "to_date": eff_to.isoformat(),
            "financial_year": selected_fy,
        },
        "overview": {
            "total_invoiced": str(total_invoiced),
            "payments_received": str(payments_received),
            "current_outstanding": str(current_outstanding),
            "current_outstanding_display": balance_label(current_outstanding),
            "total_invoices_generated": total_invoices_generated,
            "fully_settled_invoices": fully_settled_invoices,
            "pending_invoices": pending_invoices,
        },
        "analytics": analytics,
        "outstanding_accounts": outstanding_accounts,
        "recent_transactions": recent_transactions,
        "alerts": alerts,
        "customer_insights": {
            "total_active_customers": total_active_customers,
            "new_customers_this_month": new_customers_this_month,
            "customers_with_outstanding": customers_with_outstanding,
            "frequently_billed": frequently_billed,
            "highest_purchasing": highest_purchasing,
        },
        "system": {
            "database_connected": db_ok,
            "database_engine": "PostgreSQL" if dialect == "postgresql" else dialect,
            "database_latency_ms": db_ms,
            "backup_configured": bool(biz_settings and biz_settings.last_backup_at),
            "backup_status": (
                f"Last manual backup verified: {biz_settings.last_backup_at.isoformat()}"
                if (biz_settings and biz_settings.last_backup_at)
                else "No automated backup monitoring configured"
            ),
        },
    }
