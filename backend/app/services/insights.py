from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
import json
from typing import Any

from sqlalchemy.orm import Session

from app.models import Business, Customer, Invoice, InvoiceItem, InvoiceStatus, Product
from app.services.financial_year import date_to_fy_short, fy_date_range
from app.services.gst import money


def _resolve_item_name(item: InvoiceItem) -> tuple[str, bool]:
    """Return (display_name, from_catalog_snapshot)."""
    if item.product_snapshot:
        try:
            snap = json.loads(item.product_snapshot)
            snap_name = (snap.get("name") or "").strip()
            if snap_name:
                return snap_name, True
        except Exception:
            pass
    desc = (item.description or "").strip()
    return (desc or "Unnamed Item"), False


def _period_bounds(
    financial_year: str | None,
    from_date: date | None,
    to_date: date | None,
) -> tuple[date | None, date | None, str]:
    if from_date or to_date:
        label_from = from_date.isoformat() if from_date else "Start"
        label_to = to_date.isoformat() if to_date else "Today"
        return from_date, to_date, f"{label_from} to {label_to}"
    if financial_year and financial_year.upper() != "ALL":
        s, e = fy_date_range(financial_year)
        return s, e, f"FY {financial_year}"
    if financial_year and financial_year.upper() == "ALL":
        return None, None, "All Time"
    active_fy = date_to_fy_short(date.today())
    s, e = fy_date_range(active_fy)
    return s, e, f"FY {active_fy}"


def _aggregate_period(
    db: Session,
    business_id: int,
    start_date: date | None,
    end_date: date | None,
) -> tuple[dict[str, dict[str, Any]], dict[int, dict[str, Any]], int, Decimal, list[Invoice]]:
    inv_q = db.query(Invoice).filter(
        Invoice.business_id == business_id,
        Invoice.status == InvoiceStatus.ISSUED,
    )
    if start_date:
        inv_q = inv_q.filter(Invoice.issue_date >= start_date)
    if end_date:
        inv_q = inv_q.filter(Invoice.issue_date <= end_date)
    invoices = inv_q.all()
    if not invoices:
        return {}, {}, 0, Decimal("0.00"), []

    inv_map = {inv.id: inv for inv in invoices}
    inv_ids = list(inv_map.keys())
    items = (
        db.query(InvoiceItem)
        .filter(
            InvoiceItem.business_id == business_id,
            InvoiceItem.invoice_id.in_(inv_ids),
        )
        .all()
    )

    cust_ids = {inv.customer_id for inv in invoices if inv.customer_id}
    cust_names: dict[int, str] = {}
    if cust_ids:
        for cid, cname in (
            db.query(Customer.id, Customer.company_name)
            .filter(Customer.business_id == business_id, Customer.id.in_(cust_ids))
            .all()
        ):
            cust_names[cid] = cname

    buckets: dict[str, dict[str, Any]] = {}
    total_revenue = Decimal("0.00")

    for it in items:
        inv = inv_map[it.invoice_id]
        name, from_snap = _resolve_item_name(it)
        key = name.lower()
        taxable = money(Decimal(str(it.taxable_value or 0)))
        gst = money(
            Decimal(str(it.cgst_amount or 0))
            + Decimal(str(it.sgst_amount or 0))
            + Decimal(str(it.igst_amount or 0))
        )
        line_total = money(taxable + gst)
        qty = Decimal(str(it.quantity or 0))

        b = buckets.get(key)
        if b is None:
            b = {
                "name": name,
                "is_catalog_product": from_snap,
                "hsn_code": it.hsn_code or "",
                "total_quantity": Decimal("0"),
                "taxable_value": Decimal("0.00"),
                "gst_total": Decimal("0.00"),
                "total_revenue": Decimal("0.00"),
                "invoice_ids": set(),
                "customer_ids": set(),
                "last_sold_date": inv.issue_date,
            }
            buckets[key] = b
        b["total_quantity"] += qty
        b["taxable_value"] = money(b["taxable_value"] + taxable)
        b["gst_total"] = money(b["gst_total"] + gst)
        b["total_revenue"] = money(b["total_revenue"] + line_total)
        b["invoice_ids"].add(inv.id)
        if inv.customer_id:
            b["customer_ids"].add(inv.customer_id)
        if inv.issue_date > b["last_sold_date"]:
            b["last_sold_date"] = inv.issue_date
        if not b["hsn_code"] and it.hsn_code:
            b["hsn_code"] = it.hsn_code
        total_revenue = money(total_revenue + line_total)

    cust_buckets: dict[int, dict[str, Any]] = defaultdict(
        lambda: {"customer_id": 0, "name": "-", "invoice_count": 0, "total_invoiced": Decimal("0.00")}
    )
    for inv in invoices:
        if not inv.customer_id:
            continue
        cb = cust_buckets[inv.customer_id]
        cb["customer_id"] = inv.customer_id
        cb["name"] = cust_names.get(inv.customer_id, f"Customer #{inv.customer_id}")
        cb["invoice_count"] += 1
        cb["total_invoiced"] = money(cb["total_invoiced"] + money(Decimal(str(inv.grand_total or 0))))

    return buckets, dict(cust_buckets), len(invoices), total_revenue, invoices


def build_product_insights(
    db: Session,
    business: Business,
    financial_year: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> dict[str, Any]:
    start_date, end_date, period_label = _period_bounds(financial_year, from_date, to_date)
    buckets, cust_buckets, invoice_count, total_revenue, _ = _aggregate_period(
        db, business.id, start_date, end_date
    )

    # Previous equal-length period for trend calculation
    prev_buckets: dict[str, dict[str, Any]] = {}
    if start_date and end_date:
        span_days = max(1, (end_date - start_date).days + 1)
        prev_end = start_date - timedelta(days=1)
        prev_start = prev_end - timedelta(days=span_days - 1)
        prev_buckets, _, _, _, _ = _aggregate_period(db, business.id, prev_start, prev_end)

    catalog_products = (
        db.query(Product)
        .filter(Product.business_id == business.id, Product.active.is_(True))
        .order_by(Product.name.asc())
        .all()
    )
    catalog_by_key = {p.name.strip().lower(): p for p in catalog_products}

    products_out: list[dict[str, Any]] = []
    for key, b in buckets.items():
        rev = b["total_revenue"]
        qty = b["total_quantity"]
        share_pct = money((rev / total_revenue) * Decimal("100")) if total_revenue > 0 else Decimal("0.00")
        avg_rate = money(b["taxable_value"] / qty) if qty > 0 else Decimal("0.00")
        prev_rev = prev_buckets.get(key, {}).get("total_revenue", Decimal("0.00"))
        trend_pct: float | None = None
        if prev_rev > 0:
            trend_pct = float(money(((rev - prev_rev) / prev_rev) * Decimal("100")))
        elif prev_buckets and rev > 0:
            trend_pct = 100.0

        status = "STEADY"
        if share_pct >= Decimal("25.00"):
            status = "TOP_DRIVER"
        elif trend_pct is not None and trend_pct >= 15.0:
            status = "RISING"
        elif trend_pct is not None and trend_pct <= -15.0:
            status = "DECLINING"

        products_out.append(
            {
                "name": b["name"],
                "is_catalog_product": b["is_catalog_product"] or (key in catalog_by_key),
                "hsn_code": b["hsn_code"] or (catalog_by_key[key].hsn_code if key in catalog_by_key else ""),
                "total_quantity": str(qty.normalize() if qty == qty.to_integral() else qty.quantize(Decimal("0.001"))),
                "taxable_value": str(b["taxable_value"]),
                "gst_total": str(b["gst_total"]),
                "total_revenue": str(rev),
                "invoice_count": len(b["invoice_ids"]),
                "customer_count": len(b["customer_ids"]),
                "avg_rate": str(avg_rate),
                "revenue_share_pct": float(share_pct),
                "last_sold_date": b["last_sold_date"].isoformat(),
                "prev_revenue": str(prev_rev),
                "trend_pct": trend_pct,
                "status": status,
            }
        )

    products_out.sort(key=lambda r: Decimal(r["total_revenue"]), reverse=True)

    # Catalog products with zero sales in this period
    slow_movers: list[dict[str, Any]] = []
    for key, prod in catalog_by_key.items():
        if key not in buckets:
            slow_movers.append(
                {
                    "product_id": prod.id,
                    "name": prod.name,
                    "hsn_code": prod.hsn_code or "",
                    "default_rate": str(money(prod.default_rate)),
                    "gst_rate": str(prod.gst_rate),
                }
            )

    # Pareto 80/20 concentration
    running_pct = Decimal("0.00")
    pareto_count = 0
    for p in products_out:
        pareto_count += 1
        running_pct += Decimal(str(p["revenue_share_pct"]))
        if running_pct >= Decimal("80.00"):
            break

    top_customers = sorted(
        cust_buckets.values(),
        key=lambda c: c["total_invoiced"],
        reverse=True,
    )[:5]
    top_customers_out = [
        {
            "customer_id": c["customer_id"],
            "name": c["name"],
            "invoice_count": c["invoice_count"],
            "total_invoiced": str(c["total_invoiced"]),
        }
        for c in top_customers
    ]

    # Deterministic, data-backed focus recommendations
    recommendations: list[dict[str, str]] = []
    if products_out:
        top = products_out[0]
        recommendations.append(
            {
                "kind": "FOCUS",
                "title": f"Double down on {top['name']}",
                "detail": (
                    f"Generates {top['revenue_share_pct']:.1f}% of revenue "
                    f"(₹{Decimal(top['total_revenue']):,.2f} across {top['invoice_count']} invoice(s)). "
                    f"Protect stock levels and prioritize repeat outreach to its {top['customer_count']} buyer(s)."
                ),
            }
        )
        if len(products_out) >= 2 and pareto_count <= max(2, len(products_out) // 2):
            recommendations.append(
                {
                    "kind": "CONCENTRATION",
                    "title": f"Top {pareto_count} product(s) drive {min(100.0, float(running_pct)):.0f}% of sales",
                    "detail": (
                        "Your revenue is heavily concentrated. Keep margins healthy on these core winners, "
                        "and cross-sell secondary items to reduce dependency risk."
                    ),
                }
            )
        rising = [p for p in products_out if p["status"] == "RISING"]
        if rising:
            names = ", ".join(p["name"] for p in rising[:3])
            recommendations.append(
                {
                    "kind": "GROWTH",
                    "title": f"Momentum building: {names}",
                    "detail": (
                        f"These products grew ≥15% compared to the previous period. "
                        f"Consider bundling or giving them front-page focus in upcoming quotes."
                    ),
                }
            )
        declining = [p for p in products_out if p["status"] == "DECLINING"]
        if declining:
            names = ", ".join(p["name"] for p in declining[:3])
            recommendations.append(
                {
                    "kind": "WATCH",
                    "title": f"Check declining demand: {names}",
                    "detail": "Sales dropped ≥15% vs the previous period. Check pricing, competitor activity, or follow up with past buyers.",
                }
            )
    if slow_movers:
        names = ", ".join(s["name"] for s in slow_movers[:3])
        extra = f" (+{len(slow_movers) - 3} more)" if len(slow_movers) > 3 else ""
        recommendations.append(
            {
                "kind": "SLOW_MOVER",
                "title": f"{len(slow_movers)} catalog product(s) had zero sales",
                "detail": f"No issued invoices in {period_label} for: {names}{extra}. Review whether to promote, discount, bundle, or retire them.",
            }
        )
    if not products_out and not slow_movers:
        recommendations.append(
            {
                "kind": "INFO",
                "title": "No issued invoices in this period yet",
                "detail": "Issue invoices to unlock product rankings, trends, and focus recommendations.",
            }
        )

    return {
        "period_label": period_label,
        "from_date": start_date.isoformat() if start_date else None,
        "to_date": end_date.isoformat() if end_date else None,
        "invoice_count": invoice_count,
        "total_revenue": str(total_revenue),
        "unique_products_sold": len(products_out),
        "pareto_top_count": pareto_count if products_out else 0,
        "pareto_revenue_pct": round(min(100.0, float(running_pct)), 1) if products_out else 0.0,
        "products": products_out,
        "slow_movers": slow_movers,
        "top_customers": top_customers_out,
        "recommendations": recommendations,
    }


def format_snapshot_for_hindsight(business_name: str, insights: dict[str, Any]) -> str:
    """Build a compact, verified plain-text summary for Hindsight retain()."""
    lines = [
        f"Verified sales snapshot for {business_name} ({insights['period_label']}):",
        f"- Issued invoices: {insights['invoice_count']}",
        f"- Total revenue (incl. GST): INR {insights['total_revenue']}",
        f"- Unique products sold: {insights['unique_products_sold']}",
        f"- Concentration: Top {insights['pareto_top_count']} product(s) generate {insights['pareto_revenue_pct']}% of revenue.",
    ]
    if insights["products"]:
        lines.append("Top products by revenue:")
        for i, p in enumerate(insights["products"][:10], start=1):
            trend = f", trend {p['trend_pct']:+.1f}%" if p["trend_pct"] is not None else ""
            lines.append(
                f"  {i}. {p['name']}: INR {p['total_revenue']} ({p['revenue_share_pct']:.1f}% share), "
                f"qty {p['total_quantity']}, {p['invoice_count']} invoice(s), {p['customer_count']} customer(s){trend}"
            )
    if insights["slow_movers"]:
        names = ", ".join(s["name"] for s in insights["slow_movers"][:10])
        lines.append(f"Dormant catalog products with zero sales in period: {names}")
    if insights["top_customers"]:
        cust_line = ", ".join(
            f"{c['name']} (INR {c['total_invoiced']}, {c['invoice_count']} inv)"
            for c in insights["top_customers"][:5]
        )
        lines.append(f"Top customers: {cust_line}")
    return "\n".join(lines)
