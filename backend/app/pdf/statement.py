import csv
from io import BytesIO, StringIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from app.models import Business


def render_statement_pdf(business: Business, ledger: dict) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("TitleSm", parent=styles["Normal"], fontSize=12, leading=14, spaceAfter=2)
    normal = ParagraphStyle("NormSm", parent=styles["Normal"], fontSize=8, leading=10.5)
    small = ParagraphStyle("CellSm", parent=styles["Normal"], fontSize=7.2, leading=9)

    c = ledger["customer"]
    p = ledger["period"]
    s = ledger["summary"]
    period_label = (
        f"{p['from_date'] or 'Beginning'} to {p['to_date'] or 'Present'}"
        + (f" (FY {p['financial_year']})" if p.get("financial_year") and p["financial_year"] != "ALL" else " (All-Time)")
    )

    story = [
        Paragraph(f"<b>{escape(business.name)}</b> — Customer Account Statement", title_style),
        Paragraph(
            f"GSTIN: {escape(business.gstin or '-')} | {escape(business.address)} | {escape(business.state)} ({escape(business.state_code)})",
            normal,
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            f"<b>Party / Ledger A/c:</b> {escape(c['company_name'])}"
            + (f" ({escape(c['area'])})" if c.get("area") else "")
            + f"<br/>{escape(c['billing_address'])} | GSTIN: {escape(c.get('gstin') or '-')}"
            + f"<br/><b>Statement Period:</b> {escape(period_label)}",
            normal,
        ),
        Spacer(1, 3 * mm),
    ]

    summary_data = [
        ["Opening Balance", "Total Debit", "Total Credit", "Closing Balance", "Current Outstanding"],
        [
            f"Rs. {s['opening_balance_display']}",
            f"Rs. {s['total_debit']}",
            f"Rs. {s['total_credit']}",
            f"Rs. {s['closing_balance_display']}",
            f"Rs. {s['outstanding_amount_display']}",
        ],
    ]
    summary_tbl = Table(summary_data, colWidths=[38 * mm, 36 * mm, 36 * mm, 40 * mm, 40 * mm])
    summary_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7f0fa")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
            ]
        )
    )
    story.extend([summary_tbl, Spacer(1, 3 * mm)])

    rows = [["Date", "Voucher Type", "Voucher No.", "Particulars", "Debit", "Credit", "Balance"]]
    rows.append(
        [
            p["from_date"] or "-",
            "",
            "",
            Paragraph("<b>Opening Balance</b>", small),
            "",
            "",
            s["opening_balance_display"],
        ]
    )
    for t in ledger["transactions"]:
        part_text = escape(t["particulars"])
        if t.get("first_item_qty"):
            part_text += f" (Qty: {escape(t['first_item_qty'])})"
        rows.append(
            [
                t["transaction_date"],
                t["voucher_type"],
                t["voucher_number"],
                Paragraph(part_text, small),
                t["debit_amount"] if float(t["debit_amount"]) > 0 else "",
                t["credit_amount"] if float(t["credit_amount"]) > 0 else "",
                t["running_balance_display"],
            ]
        )
        for ex in t.get("extra_items") or []:
            ex_text = f"{escape(ex['description'])} (Qty: {escape(ex['quantity'])})"
            rows.append(["", "", t["voucher_number"], Paragraph(ex_text, small), "", "", ""])
    rows.append(
        [
            "",
            "",
            "",
            Paragraph("<b>Closing Balance / Totals</b>", small),
            s["total_debit"],
            s["total_credit"],
            s["closing_balance_display"],
        ]
    )

    txn_tbl = Table(rows, colWidths=[21 * mm, 22 * mm, 22 * mm, 57 * mm, 22 * mm, 22 * mm, 24 * mm], repeatRows=1)
    txn_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#123b68")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f1f5f9")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.2),
                ("ALIGN", (4, 0), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(txn_tbl)
    doc.build(story)
    return buf.getvalue()


def render_statement_csv(business: Business, ledger: dict) -> str:
    buf = StringIO()
    w = csv.writer(buf)
    c = ledger["customer"]
    p = ledger["period"]
    s = ledger["summary"]
    w.writerow(["Business", business.name, "GSTIN", business.gstin or ""])
    w.writerow(["Customer", c["company_name"], "Area", c.get("area") or "", "GSTIN", c.get("gstin") or ""])
    w.writerow(["Period", f"{p['from_date'] or 'Beginning'} to {p['to_date'] or 'Present'}", "Financial Year", p.get("financial_year") or "ALL"])
    w.writerow([])
    w.writerow(["Date", "Voucher Type", "Voucher No.", "Particulars", "Debit", "Credit", "Balance"])
    w.writerow([p["from_date"] or "", "", "", "Opening Balance", "", "", s["opening_balance_display"]])
    for t in ledger["transactions"]:
        part_csv = t["particulars"] + (f" (Qty: {t['first_item_qty']})" if t.get("first_item_qty") else "")
        w.writerow(
            [
                t["transaction_date"],
                t["voucher_type"],
                t["voucher_number"],
                part_csv,
                t["debit_amount"],
                t["credit_amount"],
                t["running_balance_display"],
            ]
        )
        for ex in t.get("extra_items") or []:
            w.writerow(
                [
                    "",
                    "",
                    t["voucher_number"],
                    f"{ex['description']} (Qty: {ex['quantity']})",
                    "",
                    "",
                    "",
                ]
            )
    w.writerow(["", "", "", "Totals / Closing Balance", s["total_debit"], s["total_credit"], s["closing_balance_display"]])
    return buf.getvalue()
