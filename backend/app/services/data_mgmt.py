import base64
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
from io import StringIO
import json
import os
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload
from app.models import (
    Business,
    BusinessBackup,
    BusinessSettings,
    Customer,
    CustomerTransaction,
    FinancialAdjustment,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    OpeningBalance,
    PaymentAllocation,
    PaymentReceipt,
    Product,
    TransactionEntryType,
    VoucherSeries,
    VoucherSeriesKind,
)
from app.services.gst import money


def _derive_fernet_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def _json_default(obj):
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    if hasattr(obj, "value"):
        return obj.value
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def export_business_backup(
    db: Session,
    business: Business,
    passphrase: str | None = None,
    label: str = "Manual Backup",
    user_id: int | None = None,
    persist_record: bool = True,
) -> tuple[str, bytes, bool, str]:
    s = business.settings
    payload = {
        "schema_version": 1,
        "application": "Jobills",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "business": {
            "name": business.name,
            "gstin": business.gstin,
            "address": business.address,
            "city": business.city,
            "state": business.state,
            "state_code": business.state_code,
            "pincode": business.pincode,
            "phone": business.phone,
            "email": business.email,
            "website": business.website,
            "business_type": business.business_type,
            "registration_details": business.registration_details,
        },
        "settings": {
            "bank_name": s.bank_name,
            "account_holder_name": s.account_holder_name,
            "ifsc_code": s.ifsc_code,
            "branch": s.branch,
            "invoice_prefix": s.invoice_prefix,
            "invoice_type": s.invoice_type,
            "terms": s.terms,
            "default_notes": s.default_notes,
            "default_payment_terms": s.default_payment_terms,
            "default_due_days": s.default_due_days,
            "invoice_footer": s.invoice_footer,
            "default_place_of_supply": s.default_place_of_supply,
            "gst_registration_type": s.gst_registration_type,
            "default_gst_rate": str(s.default_gst_rate),
            "default_hsn_code": s.default_hsn_code,
            "currency": s.currency,
            "voucher_prefix": s.voucher_prefix,
            "active_financial_year": s.active_financial_year,
            "voucher_padding": s.voucher_padding,
            "date_format": s.date_format,
            "number_format": s.number_format,
            "decimal_precision": s.decimal_precision,
        }
        if s
        else {},
        "voucher_series": [
            {
                "series_kind": v.series_kind.value,
                "prefix": v.prefix,
                "financial_year": v.financial_year,
                "starting_number": v.starting_number,
                "next_number": v.next_number,
                "padding": v.padding,
                "active": v.active,
            }
            for v in db.query(VoucherSeries).filter_by(business_id=business.id).order_by(VoucherSeries.id).all()
        ],
        "products": [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "hsn_code": p.hsn_code,
                "product_type": p.product_type,
                "unit": p.unit,
                "default_rate": str(p.default_rate),
                "gst_rate": str(p.gst_rate),
                "active": p.active,
            }
            for p in db.query(Product).filter_by(business_id=business.id).order_by(Product.id).all()
        ],
        "customers": [
            {
                "id": c.id,
                "company_name": c.company_name,
                "billing_address": c.billing_address,
                "gstin": c.gstin,
                "state": c.state,
                "state_code": c.state_code,
                "area": c.area,
                "phone": c.phone,
                "email": c.email,
                "active": c.active,
            }
            for c in db.query(Customer).filter_by(business_id=business.id).order_by(Customer.id).all()
        ],
        "opening_balances": [
            {
                "customer_id": ob.customer_id,
                "amount": str(ob.amount),
                "balance_type": ob.balance_type.value,
                "effective_date": ob.effective_date.isoformat(),
                "financial_year": ob.financial_year,
                "narration": ob.narration,
            }
            for ob in db.query(OpeningBalance).filter_by(business_id=business.id).order_by(OpeningBalance.id).all()
        ],
        "invoices": [
            {
                "id": inv.id,
                "customer_id": inv.customer_id,
                "number": inv.number,
                "financial_year": inv.financial_year,
                "voucher_type": inv.voucher_type,
                "voucher_number": inv.voucher_number,
                "issue_date": inv.issue_date.isoformat(),
                "status": inv.status.value,
                "place_of_supply": inv.place_of_supply,
                "taxable_total": str(inv.taxable_total),
                "cgst_total": str(inv.cgst_total),
                "sgst_total": str(inv.sgst_total),
                "igst_total": str(inv.igst_total),
                "grand_total": str(inv.grand_total),
                "items": [
                    {
                        "position": it.position,
                        "description": it.description,
                        "hsn_code": it.hsn_code,
                        "unit": it.unit,
                        "quantity": str(it.quantity),
                        "rate": str(it.rate),
                        "gst_rate": str(it.gst_rate),
                        "taxable_value": str(it.taxable_value),
                    }
                    for it in db.query(InvoiceItem).filter_by(invoice_id=inv.id).order_by(InvoiceItem.position).all()
                ],
            }
            for inv in db.query(Invoice).filter_by(business_id=business.id).order_by(Invoice.id).all()
        ],
        "payments": [
            {
                "id": p.id,
                "customer_id": p.customer_id,
                "receipt_date": p.receipt_date.isoformat(),
                "financial_year": p.financial_year,
                "amount": str(p.amount),
                "payment_mode": p.payment_mode.value,
                "account_name": p.account_name,
                "transaction_reference": p.transaction_reference,
                "narration": p.narration,
                "voucher_type": p.voucher_type,
                "voucher_number": p.voucher_number,
                "settlement_status": p.settlement_status.value,
                "status": p.status.value,
                "allocations": [
                    {"invoice_id": a.invoice_id, "allocated_amount": str(a.allocated_amount)}
                    for a in db.query(PaymentAllocation).filter_by(payment_receipt_id=p.id).all()
                ],
            }
            for p in db.query(PaymentReceipt).filter_by(business_id=business.id).order_by(PaymentReceipt.id).all()
        ],
        "adjustments": [
            {
                "id": a.id,
                "customer_id": a.customer_id,
                "adjustment_date": a.adjustment_date.isoformat(),
                "financial_year": a.financial_year,
                "adjustment_type": a.adjustment_type.value,
                "debit_amount": str(a.debit_amount),
                "credit_amount": str(a.credit_amount),
                "voucher_type": a.voucher_type,
                "voucher_number": a.voucher_number,
                "reason": a.reason,
            }
            for a in db.query(FinancialAdjustment).filter_by(business_id=business.id).order_by(FinancialAdjustment.id).all()
        ],
        "ledger_entries": [
            {
                "id": t.id,
                "customer_id": t.customer_id,
                "transaction_date": t.transaction_date.isoformat(),
                "financial_year": t.financial_year,
                "entry_type": t.entry_type.value,
                "voucher_type": t.voucher_type,
                "voucher_number": t.voucher_number,
                "debit_amount": str(t.debit_amount),
                "credit_amount": str(t.credit_amount),
                "narration": t.narration,
            }
            for t in db.query(CustomerTransaction).filter_by(business_id=business.id).order_by(CustomerTransaction.id).all()
        ],
    }

    raw_json = json.dumps(payload, default=_json_default, sort_keys=True).encode("utf-8")
    checksum = hashlib.sha256(raw_json).hexdigest()
    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    if passphrase and passphrase.strip():
        salt = os.urandom(16)
        fernet = Fernet(_derive_fernet_key(passphrase.strip(), salt))
        token = fernet.encrypt(raw_json).decode("utf-8")
        envelope = {
            "encrypted": True,
            "kdf": "pbkdf2-sha256",
            "salt_b64": base64.b64encode(salt).decode("ascii"),
            "checksum_sha256": checksum,
            "ciphertext": token,
        }
        out_bytes = json.dumps(envelope, indent=2).encode("utf-8")
        filename = f"jobills-backup-{ts_slug}.enc.json"
        encrypted = True
    else:
        envelope = {
            "encrypted": False,
            "checksum_sha256": checksum,
            "payload": payload,
        }
        out_bytes = json.dumps(envelope, indent=2).encode("utf-8")
        filename = f"jobills-backup-{ts_slug}.json"
        encrypted = False

    if persist_record:
        counts = {
            "invoices": len(payload["invoices"]),
            "customers": len(payload["customers"]),
            "products": len(payload["products"]),
            "payments": len(payload["payments"]),
            "ledger_entries": len(payload["ledger_entries"]),
        }
        db.add(
            BusinessBackup(
                business_id=business.id,
                label=label,
                checksum_sha256=checksum,
                encrypted=encrypted,
                size_bytes=len(out_bytes),
                record_counts=json.dumps(counts),
                snapshot_bytes=out_bytes,
                created_by=user_id,
            )
        )
        # Keep the newest 20 snapshots stored per business so storage stays bounded while invoices remain forever
        old_rows = (
            db.query(BusinessBackup.id)
            .filter_by(business_id=business.id)
            .order_by(BusinessBackup.id.desc())
            .offset(20)
            .all()
        )
        if old_rows:
            db.query(BusinessBackup).filter(BusinessBackup.id.in_([r[0] for r in old_rows])).delete()

    if s:
        s.last_backup_at = datetime.now(timezone.utc)
    db.commit()

    return filename, out_bytes, encrypted, checksum


def list_business_backups(db: Session, business_id: int) -> list[dict]:
    rows = (
        db.query(BusinessBackup)
        .filter_by(business_id=business_id)
        .order_by(BusinessBackup.id.desc())
        .limit(20)
        .all()
    )
    out = []
    for r in rows:
        try:
            counts = json.loads(r.record_counts)
        except Exception:
            counts = {}
        out.append(
            {
                "id": r.id,
                "label": r.label,
                "checksum_sha256": r.checksum_sha256,
                "encrypted": r.encrypted,
                "size_bytes": r.size_bytes,
                "record_counts": counts,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return out


def verify_invoice_and_data_integrity(db: Session, business_id: int) -> dict:
    invs = db.query(Invoice).options(joinedload(Invoice.items)).filter_by(business_id=business_id).all()
    issued_invs = [x for x in invs if x.status == InvoiceStatus.ISSUED]
    missing_snapshots = 0
    missing_items = 0
    missing_ledger = 0
    issues: list[str] = []

    txn_rows = (
        db.query(CustomerTransaction)
        .filter_by(business_id=business_id, entry_type=TransactionEntryType.INVOICE)
        .all()
    )
    txn_by_inv = {t.invoice_id: t for t in txn_rows if t.invoice_id}

    for inv in issued_invs:
        if not inv.business_snapshot or not inv.customer_snapshot:
            missing_snapshots += 1
            issues.append(f"Invoice {inv.number or inv.id} is missing snapshot JSON.")
        if not inv.items:
            missing_items += 1
            issues.append(f"Invoice {inv.number or inv.id} has no line items.")
        t = txn_by_inv.get(inv.id)
        if not t or money(t.debit_amount) != money(inv.grand_total):
            missing_ledger += 1
            issues.append(f"Invoice {inv.number or inv.id} debit does not match customer ledger.")

    backups = db.query(BusinessBackup).filter_by(business_id=business_id).order_by(BusinessBackup.id.desc()).limit(10).all()
    corrupted_backups = 0
    for bkp in backups:
        try:
            env = json.loads(bkp.snapshot_bytes.decode("utf-8"))
            if env.get("checksum_sha256") != bkp.checksum_sha256:
                corrupted_backups += 1
                issues.append(f"Backup #{bkp.id} checksum mismatch.")
        except Exception:
            corrupted_backups += 1
            issues.append(f"Backup #{bkp.id} payload unreadable.")

    healthy = len(issues) == 0
    return {
        "healthy": healthy,
        "total_invoices": len(invs),
        "issued_invoices": len(issued_invs),
        "verified_snapshots": len(issued_invs) - missing_snapshots,
        "verified_ledger_links": len(issued_invs) - missing_ledger,
        "stored_backups": len(backups),
        "corrupted_backups": corrupted_backups,
        "issues": issues[:20],
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def restore_business_backup(
    db: Session,
    business: Business,
    raw_bytes: bytes,
    passphrase: str | None = None,
) -> dict:
    try:
        envelope = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        raise HTTPException(422, "Invalid backup file: expected UTF-8 JSON")

    if not isinstance(envelope, dict) or "checksum_sha256" not in envelope:
        raise HTTPException(422, "Invalid Jobills backup format")

    if envelope.get("encrypted"):
        if not passphrase or not passphrase.strip():
            raise HTTPException(422, "This backup is encrypted. Please provide the backup passphrase.")
        try:
            salt = base64.b64decode(envelope["salt_b64"])
            fernet = Fernet(_derive_fernet_key(passphrase.strip(), salt))
            decrypted = fernet.decrypt(envelope["ciphertext"].encode("utf-8"))
            if hashlib.sha256(decrypted).hexdigest() != envelope["checksum_sha256"]:
                raise HTTPException(422, "Backup checksum verification failed")
            payload = json.loads(decrypted.decode("utf-8"))
        except InvalidToken:
            raise HTTPException(422, "Incorrect passphrase or corrupted encrypted backup")
    else:
        payload = envelope.get("payload")
        if not isinstance(payload, dict):
            raise HTTPException(422, "Missing backup payload")
        check = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        if check != envelope.get("checksum_sha256"):
            raise HTTPException(422, "Backup integrity checksum mismatch — file may be modified or corrupted")

    restored = {"customers": 0, "products": 0, "voucher_series": 0, "settings_updated": False}
    skipped = {"customers": 0, "products": 0, "voucher_series": 0}

    # Always save a pre-restore safety snapshot before touching business records
    export_business_backup(db, business, label="Pre-Restore Safety Snapshot", persist_record=True)

    # Restore non-destructive master records & safe settings into current business
    existing_cust_names = {
        c.company_name.strip().lower()
        for c in db.query(Customer).filter_by(business_id=business.id).all()
    }
    for c in payload.get("customers", []):
        cname = (c.get("company_name") or "").strip()
        if not cname or cname.lower() in existing_cust_names:
            skipped["customers"] += 1
            continue
        db.add(
            Customer(
                business_id=business.id,
                company_name=cname,
                billing_address=c.get("billing_address") or "-",
                gstin=c.get("gstin"),
                state=c.get("state") or business.state,
                state_code=c.get("state_code") or business.state_code,
                area=c.get("area"),
                phone=c.get("phone"),
                email=c.get("email"),
                active=bool(c.get("active", True)),
            )
        )
        existing_cust_names.add(cname.lower())
        restored["customers"] += 1

    existing_prod_names = {
        p.name.strip().lower()
        for p in db.query(Product).filter_by(business_id=business.id).all()
    }
    for p in payload.get("products", []):
        pname = (p.get("name") or "").strip()
        if not pname or pname.lower() in existing_prod_names:
            skipped["products"] += 1
            continue
        db.add(
            Product(
                business_id=business.id,
                name=pname,
                description=p.get("description"),
                hsn_code=p.get("hsn_code"),
                product_type=p.get("product_type"),
                unit=p.get("unit") or "Nos",
                default_rate=Decimal(str(p.get("default_rate", "0"))),
                gst_rate=Decimal(str(p.get("gst_rate", "0"))),
                active=bool(p.get("active", True)),
            )
        )
        existing_prod_names.add(pname.lower())
        restored["products"] += 1

    for vs in payload.get("voucher_series", []):
        try:
            kind = VoucherSeriesKind(vs["series_kind"])
        except Exception:
            skipped["voucher_series"] += 1
            continue
        exists = db.query(VoucherSeries).filter_by(
            business_id=business.id,
            series_kind=kind,
            prefix=vs.get("prefix", ""),
            financial_year=vs.get("financial_year", "ALL"),
        ).first()
        if exists:
            skipped["voucher_series"] += 1
            continue
        db.add(
            VoucherSeries(
                business_id=business.id,
                series_kind=kind,
                prefix=vs["prefix"],
                financial_year=vs["financial_year"],
                starting_number=int(vs.get("starting_number", 1)),
                next_number=int(vs.get("next_number", 1)),
                padding=int(vs.get("padding", 0)),
                active=bool(vs.get("active", True)),
            )
        )
        restored["voucher_series"] += 1

    s_data = payload.get("settings") or {}
    if s_data and business.settings:
        for k in ("terms", "default_notes", "default_payment_terms", "invoice_footer", "default_place_of_supply", "date_format", "number_format"):
            if k in s_data and s_data[k] is not None:
                setattr(business.settings, k, s_data[k])
        restored["settings_updated"] = True

    db.commit()
    return {"status": "restored", "restored": restored, "skipped": skipped}


def export_invoices_csv(db: Session, business_id: int) -> str:
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(["ID", "Invoice Number", "Customer", "FY", "Voucher Type", "Issue Date", "Status", "Taxable", "CGST", "SGST", "IGST", "Grand Total"])
    custs = {c.id: c.company_name for c in db.query(Customer).filter_by(business_id=business_id).all()}
    rows = db.query(Invoice).filter_by(business_id=business_id).order_by(Invoice.issue_date.desc(), Invoice.id.desc()).all()
    for inv in rows:
        w.writerow([
            inv.id,
            inv.number or "DRAFT",
            custs.get(inv.customer_id or 0, "-"),
            inv.financial_year or "",
            inv.voucher_type or "",
            inv.issue_date.isoformat(),
            inv.status.value,
            f"{money(inv.taxable_total):.2f}",
            f"{money(inv.cgst_total):.2f}",
            f"{money(inv.sgst_total):.2f}",
            f"{money(inv.igst_total):.2f}",
            f"{money(inv.grand_total):.2f}",
        ])
    return buf.getvalue()


def export_customers_csv(db: Session, business_id: int) -> str:
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(["Company Name", "Billing Address", "GSTIN", "State", "State Code", "Area", "Phone", "Email", "Active"])
    for c in db.query(Customer).filter_by(business_id=business_id).order_by(Customer.company_name).all():
        w.writerow([c.company_name, c.billing_address, c.gstin or "", c.state, c.state_code, c.area or "", c.phone or "", c.email or "", "Yes" if c.active else "No"])
    return buf.getvalue()


def export_payments_csv(db: Session, business_id: int) -> str:
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(["Receipt ID", "Date", "Customer", "FY", "Voucher Type", "Voucher Number", "Mode", "Account", "Reference", "Amount", "Settlement Status", "Status", "Narration"])
    custs = {c.id: c.company_name for c in db.query(Customer).filter_by(business_id=business_id).all()}
    rows = db.query(PaymentReceipt).filter_by(business_id=business_id).order_by(PaymentReceipt.receipt_date.desc(), PaymentReceipt.id.desc()).all()
    for p in rows:
        w.writerow([
            p.id,
            p.receipt_date.isoformat(),
            custs.get(p.customer_id, "-"),
            p.financial_year,
            p.voucher_type,
            p.voucher_number,
            p.payment_mode.value,
            p.account_name,
            p.transaction_reference or "",
            f"{money(p.amount):.2f}",
            p.settlement_status.value,
            p.status.value,
            p.narration or "",
        ])
    return buf.getvalue()


def import_customers_csv(db: Session, business_id: int, csv_text: str, commit: bool = True) -> dict:
    reader = csv.DictReader(StringIO(csv_text))
    if not reader.fieldnames:
        raise HTTPException(422, "Empty CSV file")
    existing_names = {
        c.company_name.strip().lower()
        for c in db.query(Customer).filter_by(business_id=business_id).all()
    }
    created = 0
    skipped = 0
    errors: list[str] = []
    for idx, row in enumerate(reader, start=2):
        norm = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        name = norm.get("company name") or norm.get("company_name") or norm.get("name") or ""
        addr = norm.get("billing address") or norm.get("billing_address") or norm.get("address") or ""
        state = norm.get("state") or ""
        sc = norm.get("state code") or norm.get("state_code") or ""
        if not name or not addr or not state or not (len(sc) == 2 and sc.isdigit()):
            errors.append(f"Row {idx}: missing required company_name, billing_address, state, or 2-digit state_code")
            continue
        if name.lower() in existing_names:
            skipped += 1
            continue
        db.add(
            Customer(
                business_id=business_id,
                company_name=name,
                billing_address=addr,
                gstin=norm.get("gstin") or None,
                state=state,
                state_code=sc,
                area=norm.get("area") or None,
                phone=norm.get("phone") or None,
                email=norm.get("email") or None,
                active=True,
            )
        )
        existing_names.add(name.lower())
        created += 1
    if commit:
        db.commit()
    else:
        db.flush()
    return {"created": created, "skipped": skipped, "errors": errors}


def import_products_csv(db: Session, business_id: int, csv_text: str, commit: bool = True) -> dict:
    reader = csv.DictReader(StringIO(csv_text))
    if not reader.fieldnames:
        raise HTTPException(422, "Empty CSV file")
    existing_names = {
        p.name.strip().lower()
        for p in db.query(Product).filter_by(business_id=business_id).all()
    }
    created = 0
    skipped = 0
    errors: list[str] = []
    for idx, row in enumerate(reader, start=2):
        norm = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        name = norm.get("name") or norm.get("product name") or ""
        rate_str = norm.get("default rate") or norm.get("default_rate") or norm.get("rate") or "0"
        gst_str = norm.get("gst rate") or norm.get("gst_rate") or norm.get("gst") or "18"
        if not name:
            errors.append(f"Row {idx}: missing product name")
            continue
        try:
            rate = Decimal(rate_str)
            gst = Decimal(gst_str)
            if rate < 0 or gst < 0 or gst > 100:
                raise ValueError("out of range")
        except Exception:
            errors.append(f"Row {idx}: invalid rate or GST rate")
            continue
        if name.lower() in existing_names:
            skipped += 1
            continue
        db.add(
            Product(
                business_id=business_id,
                name=name,
                description=norm.get("description") or None,
                hsn_code=norm.get("hsn") or norm.get("hsn_code") or None,
                product_type=norm.get("product_type") or None,
                unit=norm.get("unit") or "Nos",
                default_rate=rate,
                gst_rate=gst,
                active=True,
            )
        )
        existing_names.add(name.lower())
        created += 1
    if commit:
        db.commit()
    else:
        db.flush()
    return {"created": created, "skipped": skipped, "errors": errors}
