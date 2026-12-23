from decimal import Decimal
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.platform_db import PlatformBase, get_platform_db
from app.core.security import hash_password
from app.main import app
from app.models import (
    Business,
    BusinessMembership,
    BusinessSettings,
    BusinessStatus,
    BusinessSubscription,
    CustomerTransaction,
    MembershipRole,
    MembershipStatus,
    PaymentAllocation,
    PaymentReceipt,
    SubscriptionPlan,
    SubscriptionStatus,
    User,
    UserRole,
)
from app.services.permissions import seed_permissions


@pytest.fixture()
def alloc_ctx():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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

    with TestingSessionLocal() as db:
        seed_permissions(db)
        plan = SubscriptionPlan(
            code="FREE_LEGACY",
            name="Legacy",
            features_json='{"backups": true, "reports": true}',
            active=True,
        )
        db.add(plan)
        db.flush()

        u1 = User(email="a@test.in", full_name="Admin A", password_hash=hash_password("Pass123!"), role=UserRole.ADMIN, active=True, email_verified=True)
        u2 = User(email="b@test.in", full_name="Admin B", password_hash=hash_password("Pass123!"), role=UserRole.ADMIN, active=True, email_verified=True)
        db.add_all([u1, u2])
        db.flush()

        b1 = Business(owner_id=u1.id, name="JK Enterprises", address="Vijayawada", state="Andhra Pradesh", state_code="37", status=BusinessStatus.ACTIVE, active=True)
        b2 = Business(owner_id=u2.id, name="Other Biz", address="Hyderabad", state="Telangana", state_code="36", status=BusinessStatus.ACTIVE, active=True)
        db.add_all([b1, b2])
        db.flush()
        u1.business_id = b1.id
        u2.business_id = b2.id

        db.add_all([
            BusinessSettings(business_id=b1.id, invoice_prefix="GST", voucher_prefix="GST", active_financial_year="26-27"),
            BusinessSettings(business_id=b2.id, invoice_prefix="OTH", voucher_prefix="OTH", active_financial_year="26-27"),
            BusinessSubscription(business_id=b1.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessSubscription(business_id=b2.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessMembership(business_id=b1.id, user_id=u1.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            BusinessMembership(business_id=b2.id, user_id=u2.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
        ])
        db.commit()
        ids = {"b1": b1.id, "b2": b2.id}

    yield client, TestingSessionLocal, ids
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    PlatformBase.metadata.drop_all(bind=platform_engine)


def _auth(client: TestClient, email: str, pw: str) -> dict[str, str]:
    r = client.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _issue_invoice(client: TestClient, headers: dict, cid: int, amount: str, issue_date: str) -> dict:
    r = client.post(
        "/api/invoices",
        headers=headers,
        json={
            "customer_id": cid,
            "issue_date": issue_date,
            "items": [{"description": "Goods", "quantity": 1, "rate": amount, "gst_rate": 0}],
        },
    )
    assert r.status_code == 200, r.text
    inv_id = r.json()["id"]
    iss = client.post(f"/api/invoices/{inv_id}/issue", headers=headers)
    assert iss.status_code == 200, iss.text
    return iss.json()


def test_explicit_cheque_44604_allocates_selected_invoices_and_links_ledger(alloc_ctx):
    client, SessionLocal, ids = alloc_ctx
    h1 = _auth(client, "a@test.in", "Pass123!")
    h2 = _auth(client, "b@test.in", "Pass123!")

    cid = client.post(
        "/api/customers",
        headers=h1,
        json={"company_name": "Target Hospital", "billing_address": "Vijayawada", "state": "Andhra Pradesh", "state_code": "37"},
    ).json()["id"]
    other_cid = client.post(
        "/api/customers",
        headers=h1,
        json={"company_name": "Other Customer", "billing_address": "Guntur", "state": "Andhra Pradesh", "state_code": "37"},
    ).json()["id"]
    biz2_cid = client.post(
        "/api/customers",
        headers=h2,
        json={"company_name": "Biz2 Customer", "billing_address": "Hyd", "state": "Telangana", "state_code": "36"},
    ).json()["id"]

    # Three invoices matching the exact ₹44,604 example: 7434, 37170, 7434
    inv5 = _issue_invoice(client, h1, cid, "7434.00", "2026-05-01")
    inv6 = _issue_invoice(client, h1, cid, "37170.00", "2026-05-02")
    inv7 = _issue_invoice(client, h1, cid, "7434.00", "2026-05-03")
    other_inv = _issue_invoice(client, h1, other_cid, "500.00", "2026-05-04")
    biz2_inv = _issue_invoice(client, h2, biz2_cid, "500.00", "2026-05-04")

    # Cross-customer & cross-business allocations rejected
    assert client.post(
        "/api/payments",
        headers=h1,
        json={
            "customer_id": cid,
            "receipt_date": "2026-05-10",
            "amount": 500,
            "payment_mode": "CHEQUE",
            "account_name": "Bank Account",
            "allocation_mode": "EXPLICIT",
            "allocations": [{"invoice_id": other_inv["id"], "amount": 500}],
        },
    ).status_code == 422
    assert client.post(
        "/api/payments",
        headers=h1,
        json={
            "customer_id": cid,
            "receipt_date": "2026-05-10",
            "amount": 500,
            "payment_mode": "CHEQUE",
            "account_name": "Bank Account",
            "allocation_mode": "EXPLICIT",
            "allocations": [{"invoice_id": biz2_inv["id"], "amount": 500}],
        },
    ).status_code == 422

    # Allocation exceeding invoice remaining rejected
    assert client.post(
        "/api/payments",
        headers=h1,
        json={
            "customer_id": cid,
            "receipt_date": "2026-05-10",
            "amount": 10000,
            "payment_mode": "CHEQUE",
            "account_name": "Bank Account",
            "allocation_mode": "EXPLICIT",
            "allocations": [{"invoice_id": inv7["id"], "amount": 8000}],
        },
    ).status_code == 422

    # Record ₹44,604 cheque explicitly settling inv6 (₹37,170) and inv7 (₹7,434), leaving inv5 unpaid
    payload = {
        "customer_id": cid,
        "receipt_date": "2026-05-10",
        "amount": 44604,
        "payment_mode": "CHEQUE",
        "account_name": "HDFC Current",
        "transaction_reference": "CHQ-44604",
        "allocation_mode": "EXPLICIT",
        "allocations": [
            {"invoice_id": inv6["id"], "amount": 37170},
            {"invoice_id": inv7["id"], "amount": 7434},
        ],
        "idempotency_key": "idem-44604",
    }
    pmt = client.post("/api/payments", headers=h1, json=payload)
    assert pmt.status_code == 200, pmt.text
    pmt_id = pmt.json()["id"]

    # Duplicate idempotency key does NOT create a second receipt or credit
    pmt_dup = client.post("/api/payments", headers=h1, json=payload)
    assert pmt_dup.status_code == 200
    assert pmt_dup.json()["id"] == pmt_id

    # Verify DB invariants: 1 receipt, 1 credit txn, 2 allocation rows
    with SessionLocal() as db:
        assert db.query(PaymentReceipt).filter_by(business_id=ids["b1"], customer_id=cid).count() == 1
        credits = db.query(CustomerTransaction).filter_by(business_id=ids["b1"], customer_id=cid, payment_receipt_id=pmt_id).all()
        assert len(credits) == 1
        assert Decimal(str(credits[0].credit_amount)) == Decimal("44604.00")
        allocs = db.query(PaymentAllocation).filter_by(payment_receipt_id=pmt_id).all()
        assert len(allocs) == 2

    # Invoice statuses: inv5 UNPAID (7434), inv6 PAID (0), inv7 PAID (0)
    invs_map = {r["id"]: r for r in client.get("/api/invoices", headers=h1).json()}
    assert invs_map[inv5["id"]]["payment_category"] == "UNPAID"
    assert Decimal(str(invs_map[inv5["id"]]["remaining_balance"])) == Decimal("7434.00")
    assert invs_map[inv6["id"]]["payment_category"] == "PAID"
    assert invs_map[inv7["id"]]["payment_category"] == "PAID"

    # Invoice details expose their own allocated portion linked to the same receipt
    d6 = client.get(f"/api/invoices/{inv6['id']}", headers=h1).json()
    d7 = client.get(f"/api/invoices/{inv7['id']}", headers=h1).json()
    assert len(d6["allocated_payments"]) == 1
    assert d6["allocated_payments"][0]["payment_receipt_id"] == pmt_id
    assert Decimal(d6["allocated_payments"][0]["allocated_amount"]) == Decimal("37170.00")
    assert Decimal(d6["allocated_payments"][0]["receipt_amount"]) == Decimal("44604.00")
    assert d7["allocated_payments"][0]["payment_receipt_id"] == pmt_id
    assert Decimal(d7["allocated_payments"][0]["allocated_amount"]) == Decimal("7434.00")

    # Party Ledger returns Allocated Payment badge + exact linked invoice references
    led = client.get(f"/api/customers/{cid}/ledger", headers=h1).json()
    credit_row = [t for t in led["transactions"] if t["payment_receipt_id"] == pmt_id][0]
    assert credit_row["allocation_label"] == "Allocated Payment"
    assert {a["invoice_id"]: Decimal(a["allocated_amount"]) for a in credit_row["allocations"]} == {
        inv6["id"]: Decimal("37170.00"),
        inv7["id"]: Decimal("7434.00"),
    }
    assert Decimal(led["summary"]["closing_balance"]) == Decimal("7434.00")

    # Reversing the payment restores inv6 and inv7 back to UNPAID while preserving receipt & audit trail
    rev = client.post(f"/api/payments/{pmt_id}/reverse", headers=h1, json={"reason": "Cheque bounced"})
    assert rev.status_code == 200, rev.text
    invs_after_rev = {r["id"]: r for r in client.get("/api/invoices", headers=h1).json()}
    assert invs_after_rev[inv6["id"]]["payment_category"] == "UNPAID"
    assert invs_after_rev[inv7["id"]]["payment_category"] == "UNPAID"
    assert Decimal(str(invs_after_rev[inv6["id"]]["remaining_balance"])) == Decimal("37170.00")


def test_explicit_mode_with_empty_or_partial_allocations_does_not_auto_fifo(alloc_ctx):
    client, _, _ = alloc_ctx
    h1 = _auth(client, "a@test.in", "Pass123!")

    cid = client.post(
        "/api/customers",
        headers=h1,
        json={"company_name": "Advance Co", "billing_address": "Vijayawada", "state": "Andhra Pradesh", "state_code": "37"},
    ).json()["id"]
    inv1 = _issue_invoice(client, h1, cid, "5000.00", "2026-06-01")

    # Explicitly send allocation_mode="EXPLICIT" with empty allocations [] -> must NOT silently allocate via FIFO!
    pmt = client.post(
        "/api/payments",
        headers=h1,
        json={
            "customer_id": cid,
            "receipt_date": "2026-06-05",
            "amount": 2000,
            "payment_mode": "UPI",
            "account_name": "Bank Account",
            "allocation_mode": "EXPLICIT",
            "allocations": [],
        },
    )
    assert pmt.status_code == 200, pmt.text
    assert Decimal(str(pmt.json()["allocated_amount"])) == Decimal("0.00")

    invs = {r["id"]: r for r in client.get("/api/invoices", headers=h1).json()}
    assert invs[inv1["id"]]["payment_category"] == "UNPAID"
    assert Decimal(str(invs[inv1["id"]]["remaining_balance"])) == Decimal("5000.00")

    led = client.get(f"/api/customers/{cid}/ledger", headers=h1).json()
    credit_row = [t for t in led["transactions"] if t["payment_receipt_id"] == pmt.json()["id"]][0]
    assert credit_row["allocation_label"] == "Unallocated Credit"
    assert credit_row["allocations"] == []


def test_edit_issued_invoice_same_number_syncs_ledger_and_guards_payments(alloc_ctx):
    client, SessionLocal, ids = alloc_ctx
    h1 = _auth(client, "a@test.in", "Pass123!")

    cid = client.post(
        "/api/customers",
        headers=h1,
        json={"company_name": "Edit Target Co", "billing_address": "Vijayawada", "state": "Andhra Pradesh", "state_code": "37"},
    ).json()["id"]
    other_cid = client.post(
        "/api/customers",
        headers=h1,
        json={"company_name": "Second Co", "billing_address": "Guntur", "state": "Andhra Pradesh", "state_code": "37"},
    ).json()["id"]

    inv = _issue_invoice(client, h1, cid, "1000.00", "2026-07-01")
    inv_id = inv["id"]
    orig_num = inv["number"]

    # Edit issued invoice -> keeps SAME invoice number, updates total & Party Ledger debit in place
    upd = client.put(
        f"/api/invoices/{inv_id}",
        headers=h1,
        json={
            "customer_id": cid,
            "issue_date": "2026-07-01",
            "items": [{"description": "Updated Goods", "quantity": 2, "rate": 750, "gst_rate": 0}],
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["number"] == orig_num
    assert Decimal(upd.json()["grand_total"]) == Decimal("1500.00")

    with SessionLocal() as db:
        txns = db.query(CustomerTransaction).filter_by(business_id=ids["b1"], invoice_id=inv_id, entry_type="INVOICE").all()
        assert len(txns) == 1
        assert Decimal(str(txns[0].debit_amount)) == Decimal("1500.00")
        assert "Updated Goods" in txns[0].narration

    # Regenerated PDF works
    assert client.get(f"/api/invoices/{inv_id}/pdf", headers=h1).status_code == 200

    # Allocate ₹1,000 payment to this invoice
    pmt = client.post(
        "/api/payments",
        headers=h1,
        json={
            "customer_id": cid,
            "receipt_date": "2026-07-05",
            "amount": 1000,
            "payment_mode": "UPI",
            "account_name": "Bank Account",
            "allocation_mode": "EXPLICIT",
            "allocations": [{"invoice_id": inv_id, "amount": 1000}],
        },
    )
    assert pmt.status_code == 200, pmt.text

    # Cannot change customer while payments are allocated
    bad_cust = client.put(
        f"/api/invoices/{inv_id}",
        headers=h1,
        json={
            "customer_id": other_cid,
            "issue_date": "2026-07-01",
            "items": [{"description": "Moved", "quantity": 2, "rate": 750, "gst_rate": 0}],
        },
    )
    assert bad_cust.status_code == 409

    # Shrinking invoice total below already-allocated ₹1,000 IS allowed:
    # trims allocation to ₹800, preserves ₹1,000 payment receipt credit -> ₹200 Cr customer advance
    ok_low = client.put(
        f"/api/invoices/{inv_id}",
        headers=h1,
        json={
            "customer_id": cid,
            "issue_date": "2026-07-01",
            "items": [{"description": "Reduced Qty", "quantity": 1, "rate": 800, "gst_rate": 0}],
        },
    )
    assert ok_low.status_code == 200, ok_low.text
    assert ok_low.json()["number"] == orig_num
    assert Decimal(ok_low.json()["grand_total"]) == Decimal("800.00")

    with SessionLocal() as db:
        from app.models import PaymentAllocation, PaymentReceipt

        allocs = db.query(PaymentAllocation).filter_by(business_id=ids["b1"], invoice_id=inv_id).all()
        assert len(allocs) == 1
        assert Decimal(str(allocs[0].allocated_amount)) == Decimal("800.00")
        rcpt = db.query(PaymentReceipt).filter_by(business_id=ids["b1"], id=pmt.json()["id"]).first()
        assert Decimal(str(rcpt.amount)) == Decimal("1000.00")
        assert Decimal(str(rcpt.allocated_amount)) == Decimal("800.00")
        assert Decimal(str(rcpt.excess_advance_amount)) == Decimal("200.00")

    led_low = client.get(f"/api/customers/{cid}/ledger", headers=h1).json()
    assert Decimal(led_low["summary"]["closing_balance"]) == Decimal("-200.00")
    inv_hist_low = client.get(f"/api/invoices?customer_id={cid}", headers=h1).json()
    inv_row = next(r for r in (inv_hist_low["items"] if isinstance(inv_hist_low, dict) else inv_hist_low) if r["id"] == inv_id)
    assert Decimal(str(inv_row["remaining_balance"])) == Decimal("0.00")
    assert inv_row["payment_category"] == "PAID"

    # Editing up to ₹1,800 succeeds & updates ledger closing balance to ₹800 Dr
    ok_up = client.put(
        f"/api/invoices/{inv_id}",
        headers=h1,
        json={
            "customer_id": cid,
            "issue_date": "2026-07-01",
            "items": [{"description": "Revised Qty", "quantity": 3, "rate": 600, "gst_rate": 0}],
        },
    )
    assert ok_up.status_code == 200, ok_up.text
    led = client.get(f"/api/customers/{cid}/ledger", headers=h1).json()
    assert Decimal(led["summary"]["closing_balance"]) == Decimal("800.00")
