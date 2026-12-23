from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from io import BytesIO
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.platform_db import PlatformBase, get_platform_db
from app.core.security import clear_failed_logins
from app.main import app
from app.models import (
    Business,
    Customer,
    FeedbackEntry,
    Invoice,
    InvoiceStatus,
    PasswordResetToken,
    PlatformRegisteredBusiness,
    PlatformRegisteredUser,
)
from app.pdf.invoice import render_invoice
from app.services.mailer import set_test_mail_hook


@pytest.fixture()
def test_ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    platform_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={"schema_translate_map": {"platform": None}},
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    PlatformTestingSessionLocal = sessionmaker(bind=platform_engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    PlatformBase.metadata.create_all(bind=platform_engine)

    sent_emails: list[dict] = []
    set_test_mail_hook(lambda to, subj, html, txt: sent_emails.append({"to": to, "subject": subj, "html": html, "text": txt}))

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    def override_get_platform_db():
        db = PlatformTestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_platform_db] = override_get_platform_db
    client = TestClient(app)
    client._sent_emails = sent_emails  # type: ignore[attr-defined]
    client._platform_db_factory = PlatformTestingSessionLocal  # type: ignore[attr-defined]
    yield client, TestingSessionLocal
    set_test_mail_hook(None)
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    PlatformBase.metadata.drop_all(bind=platform_engine)


def _setup_business(client: TestClient, email: str, name: str, state_code: str = "37"):
    req_otp = client.post(
        "/api/auth/register/request-otp",
        json={"email": email, "password": "Password123!", "full_name": f"Owner {name}"},
    )
    assert req_otp.status_code == 200, req_otp.text
    last_mail = [m for m in client._sent_emails if m["to"] == email][-1]  # type: ignore[attr-defined]
    m_otp = re.search(r"\b(\d{6})\b", last_mail["text"])
    assert m_otp, f"OTP not found in email: {last_mail['text']}"
    reg = client.post(
        "/api/auth/register/verify-otp",
        json={"email": email, "otp": m_otp.group(1)},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    biz = client.post(
        "/api/business",
        headers=headers,
        json={
            "name": name,
            "gstin": "37AVIPV0643F1ZF",
            "address": "Vijayawada",
            "state": "Andhra Pradesh",
            "state_code": state_code,
            "invoice_prefix": "GST",
            "starting_invoice_number": 505,
        },
    )
    assert biz.status_code == 200, biz.text
    return headers


def _create_customer(client: TestClient, headers: dict, name: str, area: str = "VIJAYAWADA", state_code: str = "37"):
    r = client.post(
        "/api/customers",
        headers=headers,
        json={
            "company_name": name,
            "billing_address": "MG Road",
            "gstin": "37AAFCL5757M1ZU",
            "state": "Andhra Pradesh",
            "state_code": state_code,
            "area": area,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def _create_product(client: TestClient, headers: dict, name: str = "OPD Books", rate: str = "50000.00", gst: str = "0"):
    r = client.post(
        "/api/products",
        headers=headers,
        json={
            "name": name,
            "description": name,
            "hsn_code": "4901",
            "unit": "Nos",
            "default_rate": rate,
            "gst_rate": gst,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def _issue_invoice(client: TestClient, headers: dict, customer_id: int, product_id: int, qty: str, rate: str, issue_date: str):
    d = client.post(
        "/api/invoices",
        headers=headers,
        json={
            "customer_id": customer_id,
            "issue_date": issue_date,
            "items": [{"product_id": product_id, "quantity": qty, "rate": rate}],
        },
    )
    assert d.status_code == 200, d.text
    inv_id = d.json()["id"]
    iss = client.post(f"/api/invoices/{inv_id}/issue", headers=headers)
    assert iss.status_code == 200, iss.text
    return iss.json()


def test_scenarios_a_b_c_d_and_voucher_series(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "owner@jk.com", "JK Enterprises")

    # Configure voucher series GST/26-27 starting at 505
    vs = client.post(
        "/api/voucher-series",
        headers=h,
        json={"series_kind": "INVOICE", "prefix": "GST", "financial_year": "26-27", "starting_number": 505, "padding": 0},
    )
    assert vs.status_code == 200, vs.text

    c1 = _create_customer(client, h, "Andhra Hospitals Pvt Ltd", area="VIJAYAWADA")
    c2 = _create_customer(client, h, "Ladia Diamonds Pvt Ltd", area="GUNTUR")
    p = _create_product(client, h, "OPD Books", "50000.00", "0")

    # Scenario A: Invoice generated for 50,000 -> GST/26-27/505, Debit 50,000, Outstanding 50,000 Dr
    inv1 = _issue_invoice(client, h, c1["id"], p["id"], "1", "50000.00", "2026-04-10")
    assert inv1["number"] == "GST/26-27/505"
    assert inv1["voucher_type"] == "GST/26-27"
    assert inv1["voucher_number"] == "505"

    led = client.get(f"/api/customers/{c1['id']}/ledger", headers=h).json()
    assert led["summary"]["closing_balance"] == "50000.00"
    assert led["summary"]["closing_balance_display"] == "50000.00 Dr"
    assert led["transactions"][0]["voucher_type"] == "GST/26-27"

    # Scenario B: Partial payment 20,000 -> Credit 20,000, Voucher type GST/26-27 (NOT BR/CR), Outstanding 30,000 Dr
    pmt1 = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c1["id"],
            "receipt_date": "2026-04-15",
            "amount": "20000.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI A/c",
            "transaction_reference": "UTR1",
            "allocations": [{"invoice_id": inv1["id"], "amount": "20000.00"}],
        },
    )
    assert pmt1.status_code == 200, pmt1.text
    p1 = pmt1.json()
    assert p1["voucher_type"] == "GST/26-27"
    assert p1["settlement_status"] == "PARTIAL"

    led = client.get(f"/api/customers/{c1['id']}/ledger", headers=h).json()
    assert led["summary"]["closing_balance"] == "30000.00"
    assert led["transactions"][-1]["voucher_type"] == "GST/26-27"

    # Scenario C: Final payment 30,000 via Bank -> BR, Outstanding 0.00
    pmt2 = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c1["id"],
            "receipt_date": "2026-04-20",
            "amount": "30000.00",
            "payment_mode": "UPI",
            "account_name": "SBI A/c",
            "allocations": [{"invoice_id": inv1["id"], "amount": "30000.00"}],
        },
    )
    assert pmt2.status_code == 200, pmt2.text
    p2 = pmt2.json()
    assert p2["voucher_type"] == "BR"
    assert p2["settlement_status"] == "FULL_SETTLEMENT"

    led = client.get(f"/api/customers/{c1['id']}/ledger", headers=h).json()
    assert led["summary"]["closing_balance"] == "0.00"

    # Test CR classification for CASH final settlement on second invoice (with 18% GST)
    p_gst = _create_product(client, h, "Patient File", "1000.00", "18")
    inv2 = _issue_invoice(client, h, c1["id"], p_gst["id"], "10", "1000.00", "2026-05-01")
    assert inv2["number"] == "GST/26-27/506"  # 10000 + 18% GST = 11800.00
    pmt3 = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c1["id"],
            "receipt_date": "2026-05-05",
            "amount": "11800.00",
            "payment_mode": "CASH",
            "account_name": "Cash in Hand",
        },
    )
    assert pmt3.status_code == 200, pmt3.text
    assert pmt3.json()["voucher_type"] == "CR"

    # Scenario D: Payment exceeds outstanding balance (30,000 outstanding, 40,000 paid -> 30k BR + 10k ADV)
    inv3 = _issue_invoice(client, h, c2["id"], p["id"], "1", "30000.00", "2026-05-10")
    pmt4 = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c2["id"],
            "receipt_date": "2026-05-12",
            "amount": "40000.00",
            "payment_mode": "CHEQUE",
            "account_name": "SBI A/c",
            "allocations": [{"invoice_id": inv3["id"], "amount": "30000.00"}],
        },
    )
    assert pmt4.status_code == 200, pmt4.text
    p4 = pmt4.json()
    assert p4["settlement_status"] == "OVERPAYMENT_SPLIT"
    assert p4["allocated_amount"] == "30000.00"
    assert p4["excess_advance_amount"] == "10000.00"

    led_c2 = client.get(f"/api/customers/{c2['id']}/ledger", headers=h).json()
    assert led_c2["summary"]["closing_balance"] == "-10000.00"
    assert led_c2["summary"]["closing_balance_display"] == "10000.00 Cr"
    vtypes = [t["voucher_type"] for t in led_c2["transactions"]]
    assert "BR" in vtypes and "ADV" in vtypes
    # Running balances chronologically: +30k -> 0 -> -10k
    assert [t["running_balance"] for t in led_c2["transactions"]] == ["30000.00", "0.00", "-10000.00"]


def test_multiple_invoices_allocation_does_not_falsely_classify_br(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "multi@jk.com", "Multi Inv Biz")
    c = _create_customer(client, h, "City Care")
    p = _create_product(client, h, "Forms", "10000.00", "0")

    inv_a = _issue_invoice(client, h, c["id"], p["id"], "1", "20000.00", "2026-06-01")
    inv_b = _issue_invoice(client, h, c["id"], p["id"], "1", "30000.00", "2026-06-05")

    # Pay inv_a completely (20,000), leaving inv_b (30,000) unpaid -> MUST NOT be BR/CR!
    r = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c["id"],
            "receipt_date": "2026-06-10",
            "amount": "20000.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI",
            "allocations": [{"invoice_id": inv_a["id"], "amount": "20000.00"}],
        },
    )
    assert r.status_code == 200
    assert r.json()["voucher_type"] == "GST/26-27"
    assert r.json()["settlement_status"] == "PARTIAL"

    # Now pay remaining 30,000 across inv_b -> clears total outstanding -> BR!
    r2 = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c["id"],
            "receipt_date": "2026-06-12",
            "amount": "30000.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI",
            "allocations": [{"invoice_id": inv_b["id"], "amount": "30000.00"}],
        },
    )
    assert r2.status_code == 200
    assert r2.json()["voucher_type"] == "BR"
    assert r2.json()["settlement_status"] == "FULL_SETTLEMENT"


def test_opening_balance_multi_fy_filters_exports_and_deactivation(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "fy@jk.com", "FY Biz")
    c = _create_customer(client, h, "Old Client", area="VIJAYAWADA")
    p = _create_product(client, h, "Files", "1000.00", "0")

    # Opening balance on 2025-04-01: 15,000 Dr
    ob = client.post(
        f"/api/customers/{c['id']}/opening-balance",
        headers=h,
        json={"amount": "15000.00", "balance_type": "DR", "effective_date": "2025-04-01", "narration": "B/F FY 25-26"},
    )
    assert ob.status_code == 200, ob.text

    # Overwriting opening balance directly is rejected; must use adjustment
    ob_dup = client.post(
        f"/api/customers/{c['id']}/opening-balance",
        headers=h,
        json={"amount": "20000.00", "balance_type": "DR", "effective_date": "2025-04-01", "narration": "Retry"},
    )
    assert ob_dup.status_code == 409

    # FY 25-26 invoice (2025-11-10) for 10,000
    _issue_invoice(client, h, c["id"], p["id"], "10", "1000.00", "2025-11-10")
    # FY 26-27 invoice (2026-05-01) for 5,000
    _issue_invoice(client, h, c["id"], p["id"], "5", "1000.00", "2026-05-01")

    # Filter FY 26-27 -> opening balance MUST include 15,000 + 10,000 = 25,000!
    led_26_27 = client.get(f"/api/customers/{c['id']}/ledger?financial_year=26-27", headers=h).json()
    assert led_26_27["summary"]["opening_balance"] == "25000.00"
    assert led_26_27["summary"]["total_debit"] == "5000.00"
    assert led_26_27["summary"]["closing_balance"] == "30000.00"

    # Custom date range pagination test
    all_led = client.get(f"/api/customers/{c['id']}/ledger?page=2&page_size=2", headers=h).json()
    assert all_led["pagination"]["total_items"] == 3
    assert len(all_led["transactions"]) == 1
    assert all_led["transactions"][0]["running_balance"] == "30000.00"

    # Deactivate customer -> historical ledger & PDF/CSV exports still work!
    deact = client.post(f"/api/customers/{c['id']}/deactivate", headers=h)
    assert deact.status_code == 200
    assert deact.json()["active"] is False

    # Cannot create new invoice for deactivated customer
    blocked = client.post(
        "/api/invoices",
        headers=h,
        json={"customer_id": c["id"], "items": [{"product_id": p["id"], "quantity": 1}]},
    )
    assert blocked.status_code == 404

    pdf_resp = client.get(f"/api/customers/{c['id']}/statement/pdf?financial_year=26-27", headers=h)
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")

    csv_resp = client.get(f"/api/customers/{c['id']}/statement/csv?financial_year=26-27", headers=h)
    assert csv_resp.status_code == 200
    assert "Opening Balance" in csv_resp.text and "30000.00 Dr" in csv_resp.text


def test_duplicate_prevention_reversal_cancellation_and_isolation(test_ctx):
    client, _ = test_ctx
    h1 = _setup_business(client, "biz1@jk.com", "Biz One")
    h2 = _setup_business(client, "biz2@jk.com", "Biz Two")

    c1 = _create_customer(client, h1, "Customer One")
    p1 = _create_product(client, h1, "Item 1", "1000.00", "18")
    inv = _issue_invoice(client, h1, c1["id"], p1["id"], "1", "1000.00", "2026-08-01")  # 1180.00

    # Business isolation: h2 cannot see c1's ledger or invoices
    assert client.get(f"/api/customers/{c1['id']}/ledger", headers=h2).status_code == 404
    assert client.get(f"/api/invoices/{inv['id']}", headers=h2).status_code == 404

    # Duplicate payment prevention via idempotency_key
    payload = {
        "customer_id": c1["id"],
        "receipt_date": "2026-08-05",
        "amount": "500.00",
        "payment_mode": "BANK_TRANSFER",
        "account_name": "SBI",
        "idempotency_key": "unique-key-123",
    }
    r1 = client.post("/api/payments", headers=h1, json=payload)
    r2 = client.post("/api/payments", headers=h1, json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]

    # Cannot cancel invoice with active payment allocation
    cant_cancel = client.post(f"/api/invoices/{inv['id']}/cancel", headers=h1, json={"reason": "Wrong bill"})
    assert cant_cancel.status_code == 409

    # Reverse payment -> restores balance to 1180.00 -> then invoice can be cancelled -> balance becomes 0.00
    rev = client.post(f"/api/payments/{r1.json()['id']}/reverse", headers=h1, json={"reason": "Bounced"})
    assert rev.status_code == 200
    assert rev.json()["status"] == "REVERSED"
    assert client.get(f"/api/customers/{c1['id']}/ledger", headers=h1).json()["summary"]["closing_balance"] == "1180.00"

    canc = client.post(f"/api/invoices/{inv['id']}/cancel", headers=h1, json={"reason": "Wrong bill"})
    assert canc.status_code == 200
    assert canc.json()["status"] == "cancelled"
    assert client.get(f"/api/customers/{c1['id']}/ledger", headers=h1).json()["summary"]["closing_balance"] == "0.00"


def test_concurrent_payments_consistency(tmp_path):
    db_file = tmp_path / "conc.db"
    plat_file = tmp_path / "conc_platform.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    platform_engine = create_engine(
        f"sqlite:///{plat_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
        execution_options={"schema_translate_map": {"platform": None}},
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    PlatformTestingSessionLocal = sessionmaker(bind=platform_engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    PlatformBase.metadata.create_all(bind=platform_engine)

    sent_emails: list[dict] = []
    set_test_mail_hook(lambda to, subj, html, txt: sent_emails.append({"to": to, "subject": subj, "html": html, "text": txt}))

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    def override_get_platform_db():
        db = PlatformTestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_platform_db] = override_get_platform_db
    client = TestClient(app)
    client._sent_emails = sent_emails  # type: ignore[attr-defined]
    try:
        h = _setup_business(client, "conc@jk.com", "Conc Biz")
        c = _create_customer(client, h, "Conc Customer")
        p = _create_product(client, h, "Bulk", "1000.00", "0")
        _issue_invoice(client, h, c["id"], p["id"], "5", "1000.00", "2026-09-01")  # 5000.00

        def post_pay(i: int):
            with TestClient(app) as local_client:
                return local_client.post(
                    "/api/payments",
                    headers=h,
                    json={
                        "customer_id": c["id"],
                        "receipt_date": "2026-09-02",
                        "amount": "1000.00",
                        "payment_mode": "BANK_TRANSFER",
                        "account_name": "SBI",
                        "idempotency_key": f"conc-{i}",
                    },
                )

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(post_pay, range(5)))
        assert all(r.status_code == 200 for r in results), [r.text for r in results]

        led = client.get(f"/api/customers/{c['id']}/ledger", headers=h).json()
        assert led["summary"]["total_debit"] == "5000.00"
        assert led["summary"]["total_credit"] == "5000.00"
        assert led["summary"]["closing_balance"] == "0.00"
        vtypes = [t["voucher_type"] for t in led["transactions"]]
        # Exactly the final payment clears the 5000 balance to 0 -> exactly one BR!
        assert vtypes.count("BR") == 1
    finally:
        set_test_mail_hook(None)
        app.dependency_overrides.clear()
        engine.dispose()
        platform_engine.dispose()


def test_template_pdf_populates_tax_structure(test_ctx):
    client, SessionLocal = test_ctx
    h = _setup_business(client, "pdf@jk.com", "JK Enterprises")
    c = _create_customer(client, h, "Ladia Diamonds Pvt Ltd", area="")
    areas_resp = client.get("/api/customers/areas", headers=h)
    assert areas_resp.status_code == 200
    assert "MG Road" in areas_resp.json()
    p = _create_product(client, h, "qwert", "0.63", "18")
    inv = _issue_invoice(client, h, c["id"], p["id"], "1", "0.63", "2026-12-14")

    template_candidates = list(Path("uploads").rglob("*.pdf"))
    if template_candidates:
        with SessionLocal() as db:
            inv_obj = db.get(Invoice, inv["id"])
            biz_obj = db.get(Business, inv_obj.business_id)
            _ = inv_obj.items
            _ = biz_obj.settings
            pdf_bytes = render_invoice(inv_obj, biz_obj, str(template_candidates[0]))
            text = PdfReader(BytesIO(pdf_bytes)).pages[0].extract_text()
            assert "GST @ 18.00%" in text
            assert "0.75" in text


def test_invoice_custom_vs_product_description(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "desc@jk.com", "Desc Biz")
    c = _create_customer(client, h, "Desc Customer")
    p = _create_product(client, h, "Default Product", "100.00", "18")

    # Custom description overrides product's default description
    d1 = client.post(
        "/api/invoices",
        headers=h,
        json={
            "customer_id": c["id"],
            "items": [{"product_id": p["id"], "description": "Printed Patient Files", "use_product_description": False, "quantity": 1}],
        },
    )
    assert d1.status_code == 200
    detail1 = client.get(f"/api/invoices/{d1.json()['id']}", headers=h).json()
    assert detail1["items"][0]["description"] == "Printed Patient Files"

    # Empty custom description with use_product_description=False is rejected instead of falling back
    d_bad = client.post(
        "/api/invoices",
        headers=h,
        json={
            "customer_id": c["id"],
            "items": [{"product_id": p["id"], "description": "", "use_product_description": False, "quantity": 1}],
        },
    )
    assert d_bad.status_code == 422

    # Explicitly choosing existing product description uses product's description
    d2 = client.post(
        "/api/invoices",
        headers=h,
        json={
            "customer_id": c["id"],
            "items": [{"product_id": p["id"], "description": "", "use_product_description": True, "quantity": 1}],
        },
    )
    assert d2.status_code == 200
    detail2 = client.get(f"/api/invoices/{d2.json()['id']}", headers=h).json()
    assert detail2["items"][0]["description"] == "Default Product"


def test_delete_customer_only_when_no_financial_history(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "del@jk.com", "Del Biz")
    c_clean = _create_customer(client, h, "Clean Customer")
    c_used = _create_customer(client, h, "Used Customer")
    p = _create_product(client, h, "Item", "100.00", "18")
    _issue_invoice(client, h, c_used["id"], p["id"], "1", "100.00", "2026-10-01")

    # Clean customer can be deleted
    del_ok = client.delete(f"/api/customers/{c_clean['id']}", headers=h)
    assert del_ok.status_code == 200
    assert del_ok.json()["deleted"] is True

    # Customer with financial history cannot be deleted (409)
    del_blocked = client.delete(f"/api/customers/{c_used['id']}", headers=h)
    assert del_blocked.status_code == 409


def test_ledger_shows_all_invoice_items_in_separate_rows(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "items@jk.com", "Items Biz")
    c = _create_customer(client, h, "Hospital")
    p1 = _create_product(client, h, "Book A", "100.00", "0")
    p2 = _create_product(client, h, "Book B", "200.00", "0")

    d = client.post(
        "/api/invoices",
        headers=h,
        json={
            "customer_id": c["id"],
            "issue_date": "2026-10-05",
            "items": [
                {"product_id": p1["id"], "description": "OPD Books Neurology", "quantity": 2, "rate": "100.00"},
                {"product_id": p2["id"], "description": "OPD Books Cardiology", "quantity": 3, "rate": "200.00"},
            ],
        },
    )
    assert d.status_code == 200
    inv = client.post(f"/api/invoices/{d.json()['id']}/issue", headers=h).json()

    led = client.get(f"/api/customers/{c['id']}/ledger", headers=h).json()
    assert len(led["transactions"]) == 1
    row = led["transactions"][0]
    assert row["particulars"] == "OPD Books Neurology"
    assert row["debit_amount"] == "800.00"
    assert len(row["extra_items"]) == 1
    assert row["extra_items"][0]["description"] == "OPD Books Cardiology"

    csv_text = client.get(f"/api/customers/{c['id']}/statement/csv", headers=h).text
    assert "OPD Books Neurology" in csv_text
    assert "OPD Books Cardiology" in csv_text
    assert inv["voucher_number"] in csv_text


def test_update_payment_edits_ledger_directly_without_reversal(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "editpay@jk.com", "EditPay Biz")
    c = _create_customer(client, h, "Edit Customer")
    p = _create_product(client, h, "Books", "50000.00", "0")
    inv = _issue_invoice(client, h, c["id"], p["id"], "1", "50000.00", "2026-11-01")

    # Record initial partial payment 20,000
    r = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c["id"],
            "receipt_date": "2026-11-05",
            "amount": "20000.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI",
            "narration": "Initial partial",
        },
    )
    assert r.status_code == 200
    pmt_id = r.json()["id"]

    # Edit credit amount to 35,000 -> ledger updates in place (still 2 rows, no REVERSAL row)
    u1 = client.put(
        f"/api/payments/{pmt_id}",
        headers=h,
        json={
            "receipt_date": "2026-11-06",
            "amount": "35000.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI",
            "narration": "Updated partial",
        },
    )
    assert u1.status_code == 200, u1.text
    assert u1.json()["settlement_status"] == "PARTIAL"
    assert u1.json()["voucher_type"] == "GST/26-27"

    led1 = client.get(f"/api/customers/{c['id']}/ledger", headers=h).json()
    assert len(led1["transactions"]) == 2
    assert all(t["entry_type"] != "REVERSAL" for t in led1["transactions"])
    assert led1["transactions"][1]["credit_amount"] == "35000.00"
    assert led1["transactions"][1]["transaction_date"] == "2026-11-06"
    assert led1["summary"]["closing_balance"] == "15000.00"

    # Edit credit amount to 50,000 via CASH -> updates in place to CR full settlement, balance 0.00
    u2 = client.put(
        f"/api/payments/{pmt_id}",
        headers=h,
        json={
            "receipt_date": "2026-11-07",
            "amount": "50000.00",
            "payment_mode": "CASH",
            "account_name": "Cash in Hand",
            "narration": "Settled in full",
        },
    )
    assert u2.status_code == 200, u2.text
    assert u2.json()["voucher_type"] == "CR"
    assert u2.json()["settlement_status"] == "FULL_SETTLEMENT"

    led2 = client.get(f"/api/customers/{c['id']}/ledger", headers=h).json()
    assert len(led2["transactions"]) == 2
    assert led2["transactions"][1]["voucher_type"] == "CR"
    assert led2["transactions"][1]["credit_amount"] == "50000.00"
    assert led2["summary"]["closing_balance"] == "0.00"

    # Reversing payment makes it non-editable (409)
    rev = client.post(f"/api/payments/{pmt_id}/reverse", headers=h, json={"reason": "Cheque bounced"})
    assert rev.status_code == 200
    u_blocked = client.put(
        f"/api/payments/{pmt_id}",
        headers=h,
        json={
            "receipt_date": "2026-11-08",
            "amount": "10000.00",
            "payment_mode": "CASH",
            "account_name": "Cash",
        },
    )
    assert u_blocked.status_code == 409


def test_dashboard_calculations_reconciliation_and_isolation(test_ctx):
    client, _ = test_ctx
    h1 = _setup_business(client, "dash1@jk.com", "Dash Biz 1")
    h2 = _setup_business(client, "dash2@jk.com", "Dash Biz 2")

    c_high = _create_customer(client, h1, "High Buyer", area="VIJAYAWADA")
    c_low = _create_customer(client, h1, "Settled Buyer", area="GUNTUR")
    p = _create_product(client, h1, "Medical File", "1000.00", "0")

    inv1 = _issue_invoice(client, h1, c_high["id"], p["id"], "5", "1000.00", "2026-12-01")  # 5000
    inv2 = _issue_invoice(client, h1, c_low["id"], p["id"], "2", "1000.00", "2026-12-02")  # 2000

    # Settle inv2 completely via Cash (CR) with no reference; partial pay inv1 1500
    client.post(
        "/api/payments",
        headers=h1,
        json={
            "customer_id": c_low["id"],
            "receipt_date": "2026-12-03",
            "amount": "2000.00",
            "payment_mode": "CASH",
            "account_name": "Cash",
            "allocations": [{"invoice_id": inv2["id"], "amount": "2000.00"}],
        },
    )
    client.post(
        "/api/payments",
        headers=h1,
        json={
            "customer_id": c_high["id"],
            "receipt_date": "2026-12-04",
            "amount": "1500.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI",
            "allocations": [{"invoice_id": inv1["id"], "amount": "1500.00"}],
        },
    )

    dash = client.get("/api/dashboard?period=fy&financial_year=26-27&chart_range=fy", headers=h1)
    assert dash.status_code == 200, dash.text
    d = dash.json()

    assert d["overview"]["total_invoiced"] == "7000.00"
    assert d["overview"]["payments_received"] == "3500.00"
    assert d["overview"]["current_outstanding"] == "3500.00"
    assert d["overview"]["total_invoices_generated"] == 2
    assert d["overview"]["fully_settled_invoices"] == 1
    assert d["overview"]["pending_invoices"] == 1

    # Outstanding accounts sorted by highest outstanding balance first
    assert d["outstanding_accounts"][0]["customer_id"] == c_high["id"]
    assert d["outstanding_accounts"][0]["outstanding_balance"] == "3500.00"

    # Reconcile dashboard outstanding with Customer Ledger
    led_high = client.get(f"/api/customers/{c_high['id']}/ledger", headers=h1).json()
    assert led_high["summary"]["closing_balance"] == d["outstanding_accounts"][0]["outstanding_balance"]

    # Monthly analytics has Dec 26 data matching 7000 invoiced / 3500 collected / 3500 trend
    dec = [pt for pt in d["analytics"] if pt["month"] == "2026-12"][0]
    assert dec["invoiced"] == 7000.0
    assert dec["collected"] == 3500.0
    assert dec["outstanding_trend"] == 3500.0

    # Real alerts: bank payment missing UTR reference (under-threshold unpaid invoice is not alerted yet)
    alert_kinds = {a["kind"] for a in d["alerts"]}
    assert "OUTSTANDING_INVOICE" not in alert_kinds
    assert "OVERDUE_INVOICE" not in alert_kinds
    assert "PAYMENT_VERIFICATION" in alert_kinds

    # Honest system info
    assert d["system"]["database_connected"] is True
    assert d["system"]["backup_configured"] is False

    # Custom date range filter
    custom_d = client.get("/api/dashboard?period=custom&from_date=2026-12-02&to_date=2026-12-03", headers=h1).json()
    assert custom_d["overview"]["total_invoiced"] == "2000.00"
    assert custom_d["overview"]["payments_received"] == "2000.00"

    # Business 2 isolation: sees zero of Business 1's metrics
    dash2 = client.get("/api/dashboard?period=fy&financial_year=26-27", headers=h2).json()
    assert dash2["overview"]["total_invoiced"] == "0.00"
    assert dash2["overview"]["current_outstanding"] == "0.00"
    assert dash2["outstanding_accounts"] == []


def test_categorized_invoice_history_filters(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "cathist@jk.com", "CatHist Biz")
    c1 = _create_customer(client, h, "Alpha Traders", area="VIJAYAWADA")
    c2 = _create_customer(client, h, "Beta Medicals", area="GUNTUR")
    p = _create_product(client, h, "Surgical Kit", "1000.00", "0")

    inv_paid = _issue_invoice(client, h, c1["id"], p["id"], "2", "1000.00", "2026-12-01")      # 2000 paid
    inv_partial = _issue_invoice(client, h, c1["id"], p["id"], "3", "1000.00", "2026-12-05")   # 3000 partial
    inv_unpaid = _issue_invoice(client, h, c2["id"], p["id"], "4", "1000.00", "2026-12-05")    # 4000 unpaid

    client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": c1["id"],
            "receipt_date": "2026-12-06",
            "amount": "2500.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI",
            "allocations": [
                {"invoice_id": inv_paid["id"], "amount": "2000.00"},
                {"invoice_id": inv_partial["id"], "amount": "500.00"},
            ],
        },
    )

    paid_rows = client.get("/api/invoices?payment_status=PAID", headers=h).json()
    assert [r["id"] for r in paid_rows] == [inv_paid["id"]]
    assert paid_rows[0]["payment_category"] == "PAID"
    assert paid_rows[0]["is_paid"] is True

    unpaid_rows = client.get("/api/invoices?payment_status=UNPAID", headers=h).json()
    assert {r["id"] for r in unpaid_rows} == {inv_partial["id"], inv_unpaid["id"]}

    partial_rows = client.get("/api/invoices?payment_status=PARTIAL", headers=h).json()
    assert [r["id"] for r in partial_rows] == [inv_partial["id"]]

    party_rows = client.get(f"/api/invoices?customer_id={c1['id']}", headers=h).json()
    assert {r["id"] for r in party_rows} == {inv_paid["id"], inv_partial["id"]}

    day_rows = client.get("/api/invoices?issue_date=2026-12-05", headers=h).json()
    assert {r["id"] for r in day_rows} == {inv_partial["id"], inv_unpaid["id"]}

    search_rows = client.get("/api/invoices?q=Beta", headers=h).json()
    assert [r["id"] for r in search_rows] == [inv_unpaid["id"]]


def test_user_management_auth_and_rbac(test_ctx):
    client, TestingSessionLocal = test_ctx
    from app.models import PlatformAdmin, User
    from sqlalchemy import func

    h_admin = _setup_business(client, "owner1@jk.com", "RBAC Biz 1")
    h_other_admin = _setup_business(client, "owner2@jk.com", "RBAC Biz 2")
    assert client.get("/api/auth/me", headers=h_admin).json()["role"] == "ADMIN"

    # Weak password rejected on user creation
    weak = client.post(
        "/api/users",
        headers=h_admin,
        json={"email": "weak@jk.com", "full_name": "Weak", "password": "abc", "role": "ACCOUNTANT"},
    )
    assert weak.status_code == 422

    # Admin cannot create DEVELOPER or another ADMIN
    assert client.post(
        "/api/users",
        headers=h_admin,
        json={"email": "dev_dup@jk.com", "full_name": "Dup", "password": "Password123!", "role": "DEVELOPER"},
    ).status_code == 403
    assert client.post(
        "/api/users",
        headers=h_admin,
        json={"email": "admin_dup@jk.com", "full_name": "Dup2", "password": "Password123!", "role": "ADMIN"},
    ).status_code == 403

    # Admin creates ACCOUNTANT (Manager)
    r_mgr = client.post(
        "/api/users",
        headers=h_admin,
        json={"email": "manager1@jk.com", "full_name": "Manager One", "password": "ManagerPass123", "role": "ACCOUNTANT"},
    )
    assert r_mgr.status_code == 200, r_mgr.text
    mgr_id = r_mgr.json()["id"]

    users_list = client.get("/api/users", headers=h_admin).json()
    assert {u["email"] for u in users_list} == {"owner1@jk.com", "manager1@jk.com"}

    # Login as ACCOUNTANT -> Fixed V1 permissions: operational accounting allowed, Admin-only settings/writes blocked (403)
    tok_mgr = client.post(
        "/api/auth/login",
        data={"username": "manager1@jk.com", "password": "ManagerPass123"},
    ).json()["access_token"]
    h_mgr = {"Authorization": f"Bearer {tok_mgr}"}
    assert client.get("/api/auth/me", headers=h_mgr).json()["role"] == "ACCOUNTANT"

    # Admin prepares a product; Accountant creates a customer, views dashboard/ledger/reports, creates+issues invoice, records payment
    prod_id = _create_product(client, h_admin, "Mgr Item")["id"]
    c_mgr = client.post(
        "/api/customers",
        headers=h_mgr,
        json={"company_name": "Mgr Party", "billing_address": "MG Road", "state": "Andhra Pradesh", "state_code": "37"},
    )
    assert c_mgr.status_code == 200, c_mgr.text
    cust_id = c_mgr.json()["id"]
    assert client.get("/api/dashboard", headers=h_mgr).status_code == 200
    assert client.get("/api/invoices", headers=h_mgr).status_code == 200
    assert client.get("/api/customers", headers=h_mgr).status_code == 200
    assert client.get("/api/products", headers=h_mgr).status_code == 200
    assert client.get(f"/api/customers/{cust_id}/ledger", headers=h_mgr).status_code == 200
    assert client.get("/api/reports/outstanding", headers=h_mgr).status_code == 200
    inv_create = client.post(
        "/api/invoices",
        headers=h_mgr,
        json={
            "customer_id": cust_id,
            "issue_date": "2026-06-15",
            "items": [{"product_id": prod_id, "quantity": 1, "rate": 500, "gst_rate": 18}],
        },
    )
    assert inv_create.status_code == 200, inv_create.text
    inv_id = inv_create.json()["id"]
    assert client.post(f"/api/invoices/{inv_id}/issue", headers=h_mgr).status_code == 200

    pmt_create = client.post(
        "/api/payments",
        headers=h_mgr,
        json={
            "customer_id": cust_id,
            "receipt_date": "2026-06-16",
            "amount": "200.00",
            "payment_mode": "BANK_TRANSFER",
            "account_name": "SBI",
        },
    )
    assert pmt_create.status_code == 200, pmt_create.text
    pmt_id = pmt_create.json()["id"]

    # Accountant strictly blocked (403) from Admin-only controls: cancel invoice, reverse/edit payment, edit products,
    # opening balances, manual adjustments, delete customer, team management, settings, audit logs
    assert client.post(f"/api/invoices/{inv_id}/cancel", headers=h_mgr, json={"reason": "No"}).status_code == 403
    assert client.post(f"/api/payments/{pmt_id}/reverse", headers=h_mgr, json={"reason": "No"}).status_code == 403
    assert client.post(
        "/api/products",
        headers=h_mgr,
        json={"name": "Blocked Prod", "unit": "Nos", "default_rate": 100, "gst_rate": 18},
    ).status_code == 403
    assert client.delete(f"/api/customers/{cust_id}", headers=h_mgr).status_code == 403
    assert client.post(
        f"/api/customers/{cust_id}/opening-balance",
        headers=h_mgr,
        json={"amount": "100", "balance_type": "DR", "effective_date": "2026-04-01", "narration": "OB"},
    ).status_code == 403
    assert client.get("/api/users", headers=h_mgr).status_code == 403
    assert client.get("/api/settings/all", headers=h_mgr).status_code == 403
    assert client.get("/api/settings/audit-logs", headers=h_mgr).status_code == 403
    assert client.post(
        "/api/voucher-series",
        headers=h_mgr,
        json={"series_kind": "INVOICE", "prefix": "X", "financial_year": "26-27", "starting_number": 1, "padding": 0, "active": True},
    ).status_code == 403

    # Developer is NOT auto-promoted via public signup; requires controlled PlatformAdmin grant
    dev_email = "jyothisumitravaddi@gmail.com"
    assert client.post(
        "/api/auth/register/request-otp",
        json={"email": dev_email, "password": "DevPassword123!", "full_name": "Dev Owner"},
    ).status_code == 200
    dev_mail = [m for m in client._sent_emails if m["to"] == dev_email][-1]  # type: ignore[attr-defined]
    dev_otp = re.search(r"\b(\d{6})\b", dev_mail["text"]).group(1)
    signup_res = client.post("/api/auth/register/verify-otp", json={"email": dev_email, "otp": dev_otp}).json()
    assert signup_res["role"] == "ADMIN"
    assert signup_res["is_developer"] is False
    assert client.get("/api/developer/accounts", headers={"Authorization": f"Bearer {signup_res['access_token']}"}).status_code == 403

    # Provision PlatformAdmin administratively -> login gets DEVELOPER context
    with TestingSessionLocal() as sdb:
        du = sdb.query(User).filter(func.lower(User.email) == dev_email).one()
        sdb.add(PlatformAdmin(user_id=du.id, is_active=True, notes="Test grant"))
        sdb.commit()
    dev_tok = client.post(
        "/api/auth/login",
        data={"username": dev_email, "password": "DevPassword123!"},
    ).json()["access_token"]
    h_dev = {"Authorization": f"Bearer {dev_tok}"}
    assert client.get("/api/auth/me", headers=h_dev).json()["role"] == "DEVELOPER"
    dev_accounts = client.get("/api/developer/accounts", headers=h_dev)
    assert dev_accounts.status_code == 200
    biz_ids = [b["id"] for b in dev_accounts.json()["businesses"]]
    assert len(biz_ids) >= 2
    # Developer cannot read tenant data without explicit SupportAccessSession
    assert client.get("/api/invoices", headers={**h_dev, "X-Business-Id": str(biz_ids[0])}).status_code == 403
    # Regular Admin cannot inspect another business via X-Business-Id or /api/developer/accounts
    assert client.get("/api/developer/accounts", headers=h_admin).status_code == 403
    assert client.get("/api/invoices", headers={**h_other_admin, "X-Business-Id": str(biz_ids[-1])}).status_code == 403

    # Cross-business isolation: other_admin cannot see or modify admin1's manager
    biz2_users = client.get("/api/users", headers=h_other_admin).json()
    assert all(u["email"] != "manager1@jk.com" for u in biz2_users)
    assert client.put(
        f"/api/users/{mgr_id}",
        headers=h_other_admin,
        json={"active": False},
    ).status_code == 404

    # Deactivating manager immediately invalidates existing JWT & prevents login
    assert client.put(f"/api/users/{mgr_id}", headers=h_admin, json={"active": False}).status_code == 200
    assert client.get("/api/invoices", headers=h_mgr).status_code == 401
    assert client.post(
        "/api/auth/login",
        data={"username": "manager1@jk.com", "password": "ManagerPass123"},
    ).status_code == 403

    # Re-enable manager and check changing own password rotates token_version cleanly
    assert client.put(f"/api/users/{mgr_id}", headers=h_admin, json={"active": True}).status_code == 200
    tok_mgr2 = client.post("/api/auth/login", data={"username": "manager1@jk.com", "password": "ManagerPass123"}).json()["access_token"]
    h_mgr2 = {"Authorization": f"Bearer {tok_mgr2}"}
    cp = client.post(
        "/api/auth/change-password",
        headers=h_mgr2,
        json={"current_password": "ManagerPass123", "new_password": "ManagerNewPass456"},
    )
    assert cp.status_code == 200
    new_tok_mgr = cp.json()["access_token"]
    assert client.get("/api/auth/me", headers=h_mgr2).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_tok_mgr}"}).status_code == 200


def test_settings_profile_validation_assets_and_isolation(test_ctx):
    client, _ = test_ctx
    h1 = _setup_business(client, "setprof1@jk.com", "Profile Biz 1")
    h2 = _setup_business(client, "setprof2@jk.com", "Profile Biz 2")

    # Invalid GSTIN rejected
    bad = client.put(
        "/api/settings/profile",
        headers=h1,
        json={
            "name": "Profile Biz 1",
            "gstin": "INVALID123",
            "address": "MG Road",
            "state": "Andhra Pradesh",
            "state_code": "37",
        },
    )
    assert bad.status_code == 422

    # Valid profile with bank details saved
    ok = client.put(
        "/api/settings/profile",
        headers=h1,
        json={
            "name": "JK Manufacturing Pvt Ltd",
            "gstin": "37AVIPV0643F1ZF",
            "business_type": "Manufacturing",
            "address": "Plot 12, Autonagar",
            "city": "Vijayawada",
            "state": "Andhra Pradesh",
            "state_code": "37",
            "pincode": "520007",
            "phone": "+91 9876543210",
            "email": "billing@jkmfg.in",
            "website": "https://jkmfg.in",
            "bank_name": "SBI",
            "account_number": "38231703395",
            "account_holder_name": "JK Manufacturing",
            "ifsc_code": "SBIN0001234",
            "branch": "Autonagar",
            "terms": "Subject to Vijayawada jurisdiction",
        },
    )
    assert ok.status_code == 200, ok.text

    # Upload & fetch logo and signature assets
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    assert client.post(
        "/api/settings/logo",
        headers=h1,
        files={"file": ("logo.png", png_bytes, "image/png")},
    ).status_code == 200
    assert client.get("/api/settings/logo", headers=h1).status_code == 200
    # Biz 2 cannot see Biz 1's logo
    assert client.get("/api/settings/logo", headers=h2).status_code == 404

    assert client.post(
        "/api/settings/signature",
        headers=h1,
        files={"file": ("sig.png", png_bytes, "image/png")},
    ).status_code == 200
    assert client.get("/api/settings/signature", headers=h1).status_code == 200

    # Create ACCOUNTANT (Manager) user and confirm settings endpoints return 403 while Admin sees full profile
    admin_view = client.get("/api/settings/all", headers=h1).json()
    assert admin_view["profile"]["account_number"] == "38231703395"
    client.post(
        "/api/users",
        headers=h1,
        json={"email": "mgr_set@jk.com", "full_name": "Manager", "password": "ManagerPass123", "role": "ACCOUNTANT"},
    )
    tok_mgr = client.post(
        "/api/auth/login",
        data={"username": "mgr_set@jk.com", "password": "ManagerPass123"},
    ).json()["access_token"]
    h_mgr = {"Authorization": f"Bearer {tok_mgr}"}
    assert client.get("/api/settings/all", headers=h_mgr).status_code == 403
    assert client.put(
        "/api/settings/profile",
        headers=h_mgr,
        json={"name": "Hijack", "address": "X", "state": "AP", "state_code": "37"},
    ).status_code == 403

    assert client.delete("/api/settings/logo", headers=h1).status_code == 200
    assert client.get("/api/settings/logo", headers=h1).status_code == 404


def test_settings_invoice_tax_payment_fy_lock_and_history_preservation(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "setlock@jk.com", "Lock Biz")
    c = _create_customer(client, h, "Buyer Lock")
    p = _create_product(client, h, "Machined Shaft", "1000.00", "18")

    inv1 = _issue_invoice(client, h, c["id"], p["id"], "1", "1000.00", "2026-12-10")
    inv1_detail = client.get(f"/api/invoices/{inv1['id']}", headers=h).json()
    assert inv1_detail["grand_total"] == "1180.00"

    # Update Tax, Invoice, Payment, Notifications, Appearance settings
    assert client.put(
        "/api/settings/tax",
        headers=h,
        json={
            "gst_registration_type": "REGULAR",
            "default_gst_rate": "5.00",
            "default_hsn_code": "8483",
            "tax_inclusive_pricing": True,
            "reverse_charge_applicable": True,
            "rounding_mode": "ROUND_HALF_UP",
            "gst_invoice_format": "TAX_INVOICE",
        },
    ).status_code == 200

    assert client.put(
        "/api/settings/invoice",
        headers=h,
        json={
            "invoice_type": "CREDIT",
            "invoice_prefix": "NEW",
            "voucher_prefix": "NEW",
            "next_invoice_number": 100,
            "voucher_padding": 4,
            "manual_numbering": False,
            "fy_numbering": True,
            "invoice_footer": "Thank you for your business",
        },
    ).status_code == 200

    # Sample PDF generates cleanly
    sample_pdf = client.get("/api/settings/invoice/sample-pdf", headers=h)
    assert sample_pdf.status_code == 200
    assert sample_pdf.content.startswith(b"%PDF")

    # Historical invoice 1 snapshot/totals untouched!
    inv1_after = client.get(f"/api/invoices/{inv1['id']}", headers=h).json()
    assert inv1_after["grand_total"] == "1180.00"
    assert inv1_after["number"] == inv1_detail["number"]

    # Period lock blocks issuing invoices on or before lock date
    assert client.put(
        "/api/settings/financial-year",
        headers=h,
        json={
            "active_financial_year": "26-27",
            "fy_start_month": 4,
            "fy_start_day": 1,
            "currency": "INR",
            "date_format": "DD-MM-YYYY",
            "number_format": "INDIAN",
            "decimal_precision": 2,
            "locked_until_date": "2026-12-31",
            "closed_financial_years": [],
        },
    ).status_code == 200

    draft2 = client.post(
        "/api/invoices",
        headers=h,
        json={"customer_id": c["id"], "issue_date": "2026-12-20", "items": [{"product_id": p["id"], "use_product_description": True, "quantity": "1", "rate": "1000"}]},
    ).json()
    locked_issue = client.post(f"/api/invoices/{draft2['id']}/issue", headers=h)
    assert locked_issue.status_code == 409

    # Unlocking date allows issuing cleanly
    assert client.put(
        "/api/settings/financial-year",
        headers=h,
        json={
            "active_financial_year": "26-27",
            "fy_start_month": 4,
            "fy_start_day": 1,
            "currency": "INR",
            "date_format": "DD-MM-YYYY",
            "number_format": "INDIAN",
            "decimal_precision": 2,
            "locked_until_date": None,
            "closed_financial_years": [],
        },
    ).status_code == 200
    assert client.post(f"/api/invoices/{draft2['id']}/issue", headers=h).status_code == 200


def test_settings_security_audit_backup_restore_and_csv(test_ctx):
    client, _ = test_ctx
    h = _setup_business(client, "setsec@jk.com", "Security Biz")
    _create_customer(client, h, "ImportTarget Co", area="GUNTUR")
    _create_product(client, h, "Bolt M8", "25.00", "18")

    # Export CSV & re-import with duplicate check
    cust_csv = client.get("/api/settings/data/export/customers", headers=h)
    assert cust_csv.status_code == 200
    assert "ImportTarget Co" in cust_csv.text

    imp = client.post(
        "/api/settings/data/import/customers",
        headers=h,
        files={
            "file": (
                "custs.csv",
                b"Company Name,Billing Address,State,State Code\nImportTarget Co,Addr,AP,37\nNew Imported Co,Plot 9,AP,37\n",
                "text/csv",
            )
        },
    )
    assert imp.status_code == 200
    assert imp.json()["created"] == 1
    assert imp.json()["skipped"] == 1

    # Encrypted backup download updates verified last_backup_at & audit logs
    bkp = client.post("/api/settings/data/backup", headers=h, json={"passphrase": "StrongBackupKey99"})
    assert bkp.status_code == 200
    assert b"\"encrypted\": true" in bkp.content

    dash = client.get("/api/dashboard", headers=h).json()
    assert dash["system"]["backup_configured"] is True

    # Restore into Business 2 verifies passphrase & restores non-duplicates only
    h2 = _setup_business(client, "setsec2@jk.com", "Restore Target Biz")
    bad_restore = client.post(
        "/api/settings/data/restore",
        headers=h2,
        data={"confirm": "true", "passphrase": "WrongKey"},
        files={"file": ("bkp.enc.json", bkp.content, "application/json")},
    )
    assert bad_restore.status_code == 422

    ok_restore = client.post(
        "/api/settings/data/restore",
        headers=h2,
        data={"confirm": "true", "passphrase": "StrongBackupKey99"},
        files={"file": ("bkp.enc.json", bkp.content, "application/json")},
    )
    assert ok_restore.status_code == 200, ok_restore.text
    assert ok_restore.json()["restored"]["customers"] == 2
    assert ok_restore.json()["restored"]["products"] == 1

    # Audit logs recorded for backup & imports
    logs = client.get("/api/settings/audit-logs", headers=h).json()
    assert logs["total"] >= 2
    assert any(row["action"] == "DATA_BACKUP_CREATED" for row in logs["items"])

    # Security overview, backups list, integrity check & logout-all
    backups = client.get("/api/settings/data/backups", headers=h).json()
    assert len(backups) >= 1
    dl = client.get(f"/api/settings/data/backups/{backups[0]['id']}/download", headers=h)
    assert dl.status_code == 200

    integrity = client.post("/api/settings/data/verify-integrity", headers=h).json()
    assert integrity["healthy"] is True

    # Theme-only appearance endpoint
    th = client.put("/api/settings/appearance", headers=h, json={"theme_mode": "dark"})
    assert th.status_code == 200 and th.json()["theme_mode"] == "dark"

    sec_info = client.get("/api/settings/security", headers=h).json()
    assert sec_info["token_version"] == 1
    assert client.post("/api/auth/logout-all", headers=h).status_code == 200
    assert client.get("/api/settings/all", headers=h).status_code == 401


def test_dual_db_password_reset_lockouts_feedback_and_delete_account(test_ctx):
    client, _ = test_ctx
    email = "authcheck@jk.com"
    h = _setup_business(client, email, "DualDB Biz")

    # Developer DB contains registered user & business cleanly separated from User DB
    plat_db = client._platform_db_factory()  # type: ignore[attr-defined]
    assert plat_db.query(PlatformRegisteredUser).filter_by(email=email).first() is not None
    assert plat_db.query(PlatformRegisteredBusiness).filter_by(owner_email=email).first() is not None

    # Unregistered email rejected for password reset (404)
    unreg = client.post("/api/auth/password-reset/request", json={"email": "nobody@jk.com"})
    assert unreg.status_code == 404

    # Requesting password reset link twice generates DIFFERENT unique links
    assert client.post("/api/auth/password-reset/request", json={"email": email}).status_code == 200
    assert client.post("/api/settings/security/request-password-reset", headers=h).status_code == 200
    reset_mails = [m for m in client._sent_emails if m["to"] == email and "reset-password?token=" in m["text"]]  # type: ignore[attr-defined]
    assert len(reset_mails) >= 2
    t1 = re.search(r"token=([^\s]+)", reset_mails[-2]["text"]).group(1)
    t2 = re.search(r"token=([^\s]+)", reset_mails[-1]["text"]).group(1)
    assert t1 != t2

    # Validating token works, expired token fails, confirming t2 resets password & invalidates reuse
    assert client.get(f"/api/auth/password-reset/validate?token={t2}").status_code == 200
    assert client.post("/api/auth/password-reset/confirm", json={"token": t2, "new_password": "ResetPass456!"}).status_code == 200
    assert client.get("/api/settings/all", headers=h).status_code == 401  # old JWT invalidated
    assert client.get(f"/api/auth/password-reset/validate?token={t2}").status_code == 400  # single-use token

    # Verify 30-min expiry rejection on t1 by pushing expires_at to the past
    for row in plat_db.query(PasswordResetToken).all():
        row.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=31)
    plat_db.commit()
    assert client.post("/api/auth/password-reset/confirm", json={"token": t1, "new_password": "ShouldFail99"}).status_code == 400
    plat_db.close()

    # Sign in with new password works
    tok_new = client.post("/api/auth/login", data={"username": email, "password": "ResetPass456!"}).json()["access_token"]
    h_new = {"Authorization": f"Bearer {tok_new}"}

    # Feedback saved to Developer DB
    fb = client.post(
        "/api/settings/feedback",
        headers=h_new,
        json={"category": "Feature Request", "rating": 5, "subject": "Great ledger", "message": "Very helpful workflow."},
    )
    assert fb.status_code == 200
    assert len(client.get("/api/settings/feedback", headers=h_new).json()) == 1

    # 5 wrong password attempts send alert email; >10 attempts block for 1 hour + send lock email
    for attempt in range(1, 12):
        # Clear per-IP rate limiter so test exercises exact DB 5 and >10 failure rules
        clear_failed_logins(f"testclient:{email}")
        r = client.post("/api/auth/login", data={"username": email, "password": "WrongPassword!"})
        if attempt <= 10:
            assert r.status_code == 401
        else:
            assert r.status_code == 429

    sec_mails = [m for m in client._sent_emails if m["to"] == email]  # type: ignore[attr-defined]
    assert any("5 consecutive wrong password attempts" in m["text"] for m in sec_mails)
    assert any("blocked for 1 hour" in m["text"] for m in sec_mails)

    # Even with the right password while 1-hour lock is active, login stays blocked (429)
    assert client.post("/api/auth/login", data={"username": email, "password": "ResetPass456!"}).status_code == 429

    # Secure account deletion archives backup, disables login, and updates Developer DB
    bad_del = client.post("/api/auth/delete-account", headers=h_new, json={"confirmation_text": "nope", "password": "ResetPass456!"})
    assert bad_del.status_code == 422
    ok_del = client.post(
        "/api/auth/delete-account",
        headers=h_new,
        json={"confirmation_text": "DELETE MY ACCOUNT", "password": "ResetPass456!"},
    )
    assert ok_del.status_code == 200
    assert client.get("/api/settings/all", headers=h_new).status_code == 401
