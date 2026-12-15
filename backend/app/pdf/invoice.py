from io import BytesIO
from decimal import Decimal
import json
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib import colors
from app.models import Business, Invoice


def _fit(c: canvas.Canvas, value: object, x: float, y: float, width: float, size: float = 8, right: bool = False) -> None:
    if value is None or value == "": return
    text = str(value).replace("\n", " ")
    while size > 5 and stringWidth(text, "Helvetica", size) > width: size -= .5
    c.setFont("Helvetica", size)
    (c.drawRightString if right else c.drawString)(x + width if right else x, y, text)


def _tax_structure_rows(invoice: Invoice) -> list[tuple[str, Decimal, Decimal, Decimal, Decimal, Decimal]]:
    groups: dict[Decimal, list[Decimal]] = {}
    for item in invoice.items:
        rate = item.gst_rate
        if rate not in groups:
            groups[rate] = [Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")]
        groups[rate][0] += item.taxable_value
        groups[rate][1] += item.cgst_amount
        groups[rate][2] += item.sgst_amount
        groups[rate][3] += item.igst_amount
    rows = []
    for rate in sorted(groups):
        taxable, cgst, sgst, igst = groups[rate]
        total = taxable + cgst + sgst + igst
        rows.append((f"GST @ {rate:g}%", taxable, cgst, sgst, igst, total))
    return rows


def _overlay(
    invoice: Invoice,
    business: Business,
    width: float,
    height: float,
    new_summary_layout: bool = False,
) -> bytes:
    """Fill coordinates for the supplied JK Enterprises A4 invoice PDF."""
    out=BytesIO(); c=canvas.Canvas(out,pagesize=(width,height)); customer=json.loads(invoice.customer_snapshot); s=business.settings
    # The business header is artwork already printed on the approved template.
    # Dynamic values are placed only in its blank cells.
    values=[invoice.number or "DRAFT",invoice.issue_date.strftime("%d-%m-%Y"),invoice.dc_number,invoice.dc_date.strftime("%d-%m-%Y") if invoice.dc_date else "",invoice.lr_number,invoice.transport,invoice.vehicle_number]
    for index,value in enumerate(values): _fit(c,value,426,679.7-(index*9),128)
    _fit(c,invoice.place_of_supply,122,343.0,242,8.5)
    y=661
    for line in [customer.get("company_name"),customer.get("billing_address"),f"GSTIN: {customer.get('gstin') or '-'}",f"State: {customer.get('state') or '-'} ({customer.get('state_code') or '-'})"]:
        _fit(c,line,40,y,300); y-=11
    items=invoice.items[:9]
    step=43.1 if len(items)<=5 else 22.0
    y=563.0
    for item in items:
        _fit(c,item.position,36,y,22,7,True); _fit(c,item.description,66,y,230,7); _fit(c,item.hsn_code,303,y,45,6.5); _fit(c,item.quantity,354,y,61,7,True); _fit(c,f"{item.rate:,.2f}",422,y,61,7,True); _fit(c,f"{item.gst_rate:g}%",490,y,30,6.5,True); _fit(c,f"{item.taxable_value:,.2f}",526,y,32,6.5,True); y-=step
    if new_summary_layout:
        for y,value in [(341.8,invoice.taxable_total),(326.5,invoice.cgst_total),(311.5,invoice.sgst_total),(296.0,invoice.igst_total)]:
            _fit(c,f"{value:,.2f}",435,y,120,8,False)
    else:
        _fit(c,f"{invoice.taxable_total:,.2f}",488,350.5,68,8,False)
        for y,value in [(326.5,invoice.cgst_total),(311.5,invoice.sgst_total),(296.0,invoice.igst_total)]:
            _fit(c,f"{value:,.2f}",415,y,135,8,False)
    _fit(c,f"Rs. {invoice.grand_total:,.2f}",455,264.4,98,9.5,True); _fit(c,invoice.amount_words,122,320.5,242,8.5)

    tax_rows=_tax_structure_rows(invoice)
    if len(tax_rows)==1:
        row_ys=[212.1]
    elif len(tax_rows)==2:
        row_ys=[218.0,203.5]
    else:
        row_ys=[220.0-(idx*9.5) for idx in range(min(len(tax_rows),3))]
    for idx,(row_y,(desc,taxable,cgst,sgst,igst,total)) in enumerate(zip(row_ys,tax_rows),1):
        if idx>1:
            _fit(c,idx,42,row_y,18,6.5,True)
        _fit(c,desc,72,row_y,150,6.5)
        _fit(c,f"{taxable:,.2f}",230,row_y,72,6.5,True)
        _fit(c,f"{cgst:,.2f}",309,row_y,72,6.5,True)
        _fit(c,f"{sgst:,.2f}",388,row_y,72,6.5,True)
        _fit(c,f"{igst:,.2f}",467,row_y,43,6.5,True)
        _fit(c,f"{total:,.2f}",516,row_y,41,6.5,True)
    if s and s.bank_name:
        for y,value in [(169.8,s.bank_name),(160.1,s.account_number),(150.3,s.ifsc_code),(140.6,s.branch)]:
            if value: _fit(c,value,94,y,170,7)
    if s and s.terms:
        _fit(c,s.terms,312,115,245,6)
    c.save(); return out.getvalue()


def _render_template(invoice: Invoice, business: Business, template_path: str | None = None, template_bytes: bytes | None = None) -> bytes:
    if template_bytes:
        reader = PdfReader(BytesIO(template_bytes))
    else:
        source = Path(template_path or "")
        if not source.is_file():
            raise FileNotFoundError("The selected invoice template is no longer available")
        reader = PdfReader(str(source))
    if not reader.pages:
        raise ValueError("The selected invoice template has no pages")
    base = reader.pages[0]
    new_summary_layout = "Goods Value:" in (base.extract_text() or "")
    overlay = PdfReader(BytesIO(_overlay(invoice, business, float(base.mediabox.width), float(base.mediabox.height), new_summary_layout=new_summary_layout))).pages[0]
    writer = PdfWriter()
    writer.add_page(base)
    writer.pages[0].merge_page(overlay)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


from datetime import date as _date
from types import SimpleNamespace


def _render_default(invoice: Invoice, business: Business) -> bytes:
    buf = BytesIO()
    s = business.settings
    biz_snap = {}
    raw_snap = getattr(invoice, "business_snapshot", None)
    if raw_snap:
        try:
            biz_snap = json.loads(raw_snap) or {}
        except Exception:
            biz_snap = {}
    b_name = biz_snap.get("name") or business.name
    b_gstin = biz_snap.get("gstin") or business.gstin or "-"
    b_state = biz_snap.get("state") or business.state
    b_sc = biz_snap.get("state_code") or business.state_code
    b_addr = biz_snap.get("address") or business.address

    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=10 * mm, leftMargin=10 * mm, topMargin=9 * mm, bottomMargin=9 * mm)
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=10)
    p = lambda x: Paragraph(str(x or "-"), normal)
    rcm_badge = " (Reverse Charge Applicable)" if (s and s.reverse_charge_applicable) else ""
    fmt_title = (s.gst_invoice_format.replace("_", " ") if (s and s.gst_invoice_format) else "TAX INVOICE")
    story = [
        Paragraph(f"<b>{b_name}</b><br/>GSTIN: {b_gstin} | {b_state} ({b_sc})<br/>{b_addr}", normal),
        Spacer(1, 3 * mm),
        Paragraph(f"<b>{fmt_title} [{(s.invoice_type if s else 'CREDIT')}]{rcm_badge}</b>", normal),
    ]
    customer = json.loads(invoice.customer_snapshot)
    story += [
        Spacer(1, 2 * mm),
        p(f"<b>Bill To:</b> {customer['company_name']}<br/>{customer['billing_address']}<br/>Invoice: {invoice.number or 'DRAFT'} | {invoice.issue_date.strftime('%d-%m-%Y')} | Place of Supply: {invoice.place_of_supply}"),
    ]
    data = [["#", "Description", "HSN", "Qty", "Rate", "GST", "Taxable"]] + [
        [x.position, x.description, x.hsn_code or "-", x.quantity, f"{x.rate:,.2f}", f"{x.gst_rate:g}%", f"{x.taxable_value:,.2f}"]
        for x in invoice.items
    ]
    table = Table(data, colWidths=[10 * mm, 75 * mm, 20 * mm, 18 * mm, 22 * mm, 17 * mm, 28 * mm])
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#315f8d")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e5d96")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
    ]))
    tax_rows = [["SN", "Description", "Taxable Value", "CGST", "SGST", "IGST", "Total Value"]] + [
        [idx, desc, f"{tx:,.2f}", f"{cg:,.2f}", f"{sg:,.2f}", f"{ig:,.2f}", f"{tot:,.2f}"]
        for idx, (desc, tx, cg, sg, ig, tot) in enumerate(_tax_structure_rows(invoice), 1)
    ]
    tax_table = Table(tax_rows, colWidths=[12 * mm, 54 * mm, 28 * mm, 25 * mm, 25 * mm, 22 * mm, 24 * mm])
    tax_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#315f8d")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7f0fa")),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
    ]))
    story += [
        Spacer(1, 3 * mm),
        table,
        Spacer(1, 3 * mm),
        p(f"Goods value: Rs. {invoice.taxable_total:,.2f}<br/>CGST: Rs. {invoice.cgst_total:,.2f} | SGST: Rs. {invoice.sgst_total:,.2f} | IGST: Rs. {invoice.igst_total:,.2f}<br/><b>Total: Rs. {invoice.grand_total:,.2f}</b><br/>{invoice.amount_words}"),
        Spacer(1, 3 * mm),
        tax_table,
    ]
    if s and s.show_bank_details and s.bank_name:
        story += [Spacer(1, 3 * mm), p(f"<b>Bank Details:</b> {s.bank_name} | A/C: {s.account_number or '-'} | IFSC: {s.ifsc_code or '-'} | Branch: {s.branch or '-'}")]
    if s and (s.terms or s.default_notes or s.invoice_footer):
        extras = "<br/>".join(filter(None, [s.default_notes, f"Terms: {s.terms}" if s.terms else None, s.invoice_footer]))
        story += [Spacer(1, 2 * mm), p(extras)]
    doc.build(story)
    return buf.getvalue()


def render_invoice(
    invoice: Invoice,
    business: Business,
    template_path: str | None = None,
    template_bytes: bytes | None = None,
) -> bytes:
    if template_bytes or template_path:
        return _render_template(invoice, business, template_path=template_path, template_bytes=template_bytes)
    return _render_default(invoice, business)


def render_sample_invoice(
    business: Business,
    template_path: str | None = None,
    template_bytes: bytes | None = None,
) -> bytes:
    s = business.settings
    prefix = (s.voucher_prefix if s else "GST") or "GST"
    fy = (s.active_financial_year if s else "26-27") or "26-27"
    seq = (s.next_invoice_number if s else 1) or 1
    pad = (s.voucher_padding if s else 0) or 0
    num_str = str(seq).zfill(pad) if pad > 0 else str(seq)
    gst_rate = Decimal(str(s.default_gst_rate)) if (s and s.default_gst_rate is not None) else Decimal("18.00")
    half_tax = Decimal("1000.00") * (gst_rate / Decimal("200"))
    sample_item = SimpleNamespace(
        position=1,
        description="Sample Manufacturing Product (Preview)",
        hsn_code=(s.default_hsn_code if s else None) or "4901",
        quantity=Decimal("1.000"),
        rate=Decimal("1000.00"),
        gst_rate=gst_rate,
        taxable_value=Decimal("1000.00"),
        cgst_amount=half_tax,
        sgst_amount=half_tax,
        igst_amount=Decimal("0.00"),
    )
    grand = Decimal("1000.00") + half_tax + half_tax
    sample_inv = SimpleNamespace(
        number=f"{prefix}/{fy}/{num_str}",
        issue_date=_date.today(),
        dc_number="DC-PREVIEW",
        dc_date=_date.today(),
        lr_number="",
        transport="Sample Logistics",
        vehicle_number="AP16AB1234",
        place_of_supply=(s.default_place_of_supply if s else None) or business.state,
        customer_snapshot=json.dumps({
            "company_name": "Sample Customer Pvt. Ltd.",
            "billing_address": "MG Road, Sample Industrial Area",
            "gstin": "37AABCU9603R1ZM",
            "state": business.state,
            "state_code": business.state_code,
        }),
        items=[sample_item],
        taxable_total=Decimal("1000.00"),
        cgst_total=half_tax,
        sgst_total=half_tax,
        igst_total=Decimal("0.00"),
        grand_total=grand,
        amount_words="Sample Preview Only",
    )
    return render_invoice(sample_inv, business, template_path=template_path, template_bytes=template_bytes)
