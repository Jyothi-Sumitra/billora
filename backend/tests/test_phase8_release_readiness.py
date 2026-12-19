from decimal import Decimal
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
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
    Customer,
    MembershipRole,
    MembershipStatus,
    PlatformAdmin,
    PlatformAuditLog,
    PlatformErrorEvent,
    Product,
    SubscriptionPlan,
    SubscriptionStatus,
    User,
    UserRole,
)
from app.services.mailer import sanitize_log_text, set_test_mail_hook
from app.services.permissions import seed_permissions


@pytest.fixture()
def p8_ctx(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "phase8-secret-token-xyz123")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_secret_key_987654")
    get_settings.cache_clear()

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
    set_test_mail_hook(lambda to, subj, html, txt: None)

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
        plan = SubscriptionPlan(code="FREE_LEGACY", name="Founder Legacy", active=True)
        db.add(plan)
        db.flush()

        dev = User(
            email="dev@jobills.in",
            full_name="Dev Admin",
            password_hash=hash_password("DevPass123!"),
            role=UserRole.DEVELOPER,
            active=True,
            email_verified=True,
        )
        owner_a = User(
            email="owner-a@jk.com",
            full_name="JK Owner",
            password_hash=hash_password("OwnerAPass123!"),
            role=UserRole.ADMIN,
            active=True,
            email_verified=True,
        )
        dual_user = User(
            email="dual@jobills.in",
            full_name="Dual Workspace User",
            password_hash=hash_password("DualPass123!"),
            role=UserRole.ADMIN,
            active=True,
            email_verified=True,
        )
        db.add_all([dev, owner_a, dual_user])
        db.flush()
        db.add(PlatformAdmin(user_id=dev.id, is_active=True, notes="P8 Dev"))

        biz_a = Business(
            owner_id=owner_a.id,
            name="JK Enterprises",
            address="Vijayawada",
            state="Andhra Pradesh",
            state_code="37",
            status=BusinessStatus.ACTIVE,
            active=True,
        )
        biz_b = Business(
            owner_id=dual_user.id,
            name="Coastal Works",
            address="Visakhapatnam",
            state="Andhra Pradesh",
            state_code="37",
            status=BusinessStatus.ACTIVE,
            active=True,
        )
        db.add_all([biz_a, biz_b])
        db.flush()
        owner_a.business_id = biz_a.id
        dual_user.business_id = biz_b.id

        db.add_all([
            BusinessSettings(business_id=biz_a.id, invoice_prefix="GST", voucher_prefix="GST", active_financial_year="26-27"),
            BusinessSettings(business_id=biz_b.id, invoice_prefix="CST", voucher_prefix="CST", active_financial_year="26-27"),
            BusinessSubscription(business_id=biz_a.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessSubscription(business_id=biz_b.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessMembership(business_id=biz_a.id, user_id=owner_a.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            # dual_user is ACCOUNTANT in biz_a and ADMIN in biz_b
            BusinessMembership(business_id=biz_a.id, user_id=dual_user.id, role=MembershipRole.ACCOUNTANT, status=MembershipStatus.ACTIVE),
            BusinessMembership(business_id=biz_b.id, user_id=dual_user.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            Customer(business_id=biz_a.id, company_name="Local Client", billing_address="MG Road", state="Andhra Pradesh", state_code="37"),
            Customer(business_id=biz_a.id, company_name="Interstate Client", billing_address="Hyd", state="Telangana", state_code="36"),
            Product(business_id=biz_a.id, name="Precision Bolt", unit="Nos", default_rate=Decimal("100.00"), gst_rate=Decimal("18.00")),
        ])
        db.commit()
        ids = {"biz_a": biz_a.id, "biz_b": biz_b.id}

    yield client, TestingSessionLocal, PlatformTestingSessionLocal, ids
    set_test_mail_hook(None)
    app.dependency_overrides.clear()
    get_settings.cache_clear()
    Base.metadata.drop_all(bind=engine)
    PlatformBase.metadata.drop_all(bind=platform_engine)


def _auth(client: TestClient, email: str, pw: str, business_id: int | None = None) -> dict[str, str]:
    r = client.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    if business_id is not None:
        sw = client.post(
            "/api/auth/switch-context",
            headers={"Authorization": f"Bearer {token}"},
            json={"context_type": "BUSINESS", "business_id": business_id},
        )
        assert sw.status_code == 200, sw.text
        token = sw.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_dashboard_ledger_reports_and_pdf_csv_full_reconciliation(p8_ctx):
    client, SessionLocal, _, ids = p8_ctx
    h = _auth(client, "owner-a@jk.com", "OwnerAPass123!")

    with SessionLocal() as db:
        custs = db.query(Customer).filter_by(business_id=ids["biz_a"]).order_by(Customer.id.asc()).all()
        prod = db.query(Product).filter_by(business_id=ids["biz_a"]).first()
        cid_intra, cid_inter, pid = custs[0].id, custs[1].id, prod.id

    # 1. Opening balance 1000.00 Dr on Intra customer
    assert client.post(
        f"/api/customers/{cid_intra}/opening-balance",
        headers=h,
        json={"amount": 1000, "balance_type": "DR", "effective_date": "2026-04-01", "narration": "FY Opening"},
    ).status_code == 200

    # 2. Issue Intra invoice (10 * 100 = 1000 + 90 CGST + 90 SGST = 1180.00)
    d1 = client.post(
        "/api/invoices",
        headers=h,
        json={
            "customer_id": cid_intra,
            "issue_date": "2026-05-10",
            "items": [{"product_id": pid, "description": "Bolt Intra", "quantity": 10, "rate": 100, "gst_rate": 18}],
        },
    ).json()
    assert client.post(f"/api/invoices/{d1['id']}/issue", headers=h).status_code == 200
    inv1_det = client.get(f"/api/invoices/{d1['id']}", headers=h).json()
    assert Decimal(inv1_det["cgst_total"]) == Decimal("90.00")
    assert Decimal(inv1_det["sgst_total"]) == Decimal("90.00")
    assert Decimal(inv1_det["igst_total"]) == Decimal("0.00")
    assert Decimal(inv1_det["grand_total"]) == Decimal("1180.00")

    # 3. Issue Inter invoice (5 * 200 = 1000 + 180 IGST = 1180.00), then cancel it cleanly -> 0 net effect
    d2 = client.post(
        "/api/invoices",
        headers=h,
        json={
            "customer_id": cid_inter,
            "issue_date": "2026-05-11",
            "items": [{"product_id": pid, "description": "Bolt Inter", "quantity": 5, "rate": 200, "gst_rate": 18}],
        },
    ).json()
    assert client.post(f"/api/invoices/{d2['id']}/issue", headers=h).status_code == 200
    inv2_det = client.get(f"/api/invoices/{d2['id']}", headers=h).json()
    assert Decimal(inv2_det["igst_total"]) == Decimal("180.00")
    assert client.post(f"/api/invoices/{d2['id']}/cancel", headers=h, json={"reason": "Test cancel"}).status_code == 200

    # 4. Partial cash payment 680.00 -> classified under invoice voucher series, remaining outstanding = 1000 + 1180 - 680 = 1500.00
    p_part = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": cid_intra,
            "receipt_date": "2026-05-15",
            "amount": 680,
            "payment_mode": "CASH",
            "account_name": "Cash Box",
            "allocations": [{"invoice_id": d1["id"], "amount": 680}],
        },
    )
    assert p_part.status_code == 200
    assert p_part.json()["voucher_type"] == "GST/26-27"

    # 5. Final balance 1500.00 via UPI -> CR/BR settlement -> BR
    p_final = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": cid_intra,
            "receipt_date": "2026-05-20",
            "amount": 1500,
            "payment_mode": "UPI",
            "account_name": "HDFC UPI",
            "allocations": [{"invoice_id": d1["id"], "amount": 500}],
        },
    )
    assert p_final.status_code == 200
    assert p_final.json()["voucher_type"] == "BR"

    # Reconcile Dashboard == Ledger == Reports == Integrity Check
    dash = client.get("/api/dashboard?period=fy&financial_year=26-27", headers=h).json()
    assert Decimal(dash["overview"]["total_invoiced"]) == Decimal("1180.00")
    assert Decimal(dash["overview"]["payments_received"]) == Decimal("2180.00")
    assert Decimal(dash["overview"]["current_outstanding"]) == Decimal("0.00")
    assert dash["overview"]["total_invoices_generated"] == 1
    assert dash["overview"]["fully_settled_invoices"] == 1
    assert dash["overview"]["pending_invoices"] == 0

    led = client.get(f"/api/customers/{cid_intra}/ledger?financial_year=26-27", headers=h).json()
    assert Decimal(led["summary"]["closing_balance"]) == Decimal("0.00")

    integrity = client.post("/api/settings/data/verify-integrity", headers=h).json()
    assert integrity["healthy"] is True

    # PDF & CSV Exports return valid payloads
    pdf_inv = client.get(f"/api/invoices/{d1['id']}/pdf", headers=h)
    pdf_stmt = client.get(f"/api/customers/{cid_intra}/statement/pdf", headers=h)
    csv_stmt = client.get(f"/api/customers/{cid_intra}/statement/csv", headers=h)
    assert pdf_inv.status_code == 200 and pdf_inv.content.startswith(b"%PDF")
    assert pdf_stmt.status_code == 200 and pdf_stmt.content.startswith(b"%PDF")
    assert csv_stmt.status_code == 200 and "Opening Balance" in csv_stmt.text


def test_context_switching_support_mode_logout_revocation_and_secret_hygiene(p8_ctx):
    client, _, PlatformSessionLocal, ids = p8_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")

    # Dual user selects biz_a (ACCOUNTANT) -> cannot edit settings
    h_dual_a = _auth(client, "dual@jobills.in", "DualPass123!", business_id=ids["biz_a"])
    assert client.get("/api/settings/all", headers=h_dual_a).status_code == 403

    # Dual user switches to biz_b (ADMIN) -> can edit settings; cannot spoof X-Business-Id to biz_a with biz_b token
    h_dual_b = _auth(client, "dual@jobills.in", "DualPass123!", business_id=ids["biz_b"])
    assert client.get("/api/settings/all", headers=h_dual_b).status_code == 200
    assert client.get("/api/settings/all", headers={**h_dual_b, "X-Business-Id": str(ids["biz_a"])}).status_code == 403

    # Context switch cannot select unauthorized third business
    r_bad_sw = client.post(
        "/api/auth/switch-context",
        headers=h_dual_b,
        json={"context_type": "BUSINESS", "business_id": 999999},
    )
    assert r_bad_sw.status_code == 403

    # Developer starts Support Mode for biz_a -> read works & logs audit, write returns 403
    s_res = client.post(
        "/api/developer/support-sessions",
        headers=h_dev,
        json={"business_id": ids["biz_a"], "reason": "Phase 8 security audit", "duration_minutes": 15},
    )
    assert s_res.status_code == 200
    sup_headers = {**h_dev, "X-Business-Id": str(ids["biz_a"])}
    assert client.get("/api/dashboard", headers=sup_headers).status_code == 200
    assert client.post(
        "/api/customers",
        headers=sup_headers,
        json={"company_name": "Blocked", "billing_address": "X", "state": "AP", "state_code": "37"},
    ).status_code == 403
    assert client.put(
        "/api/invoices/1",
        headers=sup_headers,
        json={"customer_id": 1, "items": [{"description": "Blocked", "quantity": 1, "rate": 10, "gst_rate": 0}]},
    ).status_code == 403

    with PlatformSessionLocal() as pdb:
        assert pdb.query(PlatformAuditLog).filter_by(action="SUPPORT_TENANT_ACCESS", target_business_id=ids["biz_a"]).count() >= 1

    # Logout immediately revokes bearer session
    assert client.post("/api/auth/logout", headers=h_dual_b).status_code == 200
    assert client.get("/api/dashboard", headers=h_dual_b).status_code == 401

    # Secret sanitization scrubs CRON_SECRET, RESEND_API_KEY, Bearer tokens, OTPs, and passwords
    leaked = sanitize_log_text(
        "Failed with re_test_secret_key_987654 phase8-secret-token-xyz123 Bearer abc.def.ghi token=tok123 otp=999999 password=mysecret"
    )
    assert "re_test_secret_key_987654" not in leaked
    assert "phase8-secret-token-xyz123" not in leaked
    assert "abc.def.ghi" not in leaked
    assert "tok123" not in leaked
    assert "999999" not in leaked
    assert "mysecret" not in leaked


def test_jwt_refresh_token_lifecycle_and_revocation(p8_ctx):
    client, _, _, ids = p8_ctx
    login = client.post("/api/auth/login", data={"username": "dual@jobills.in", "password": "DualPass123!"})
    assert login.status_code == 200, login.text
    body = login.json()
    access = body["access_token"]
    refresh = body["refresh_token"]
    assert access and refresh

    # Refresh token cannot be used as a Bearer access token
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {refresh}"}).status_code == 401

    # Valid refresh token issues fresh access & refresh tokens
    ref = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert ref.status_code == 200, ref.text
    ref_body = ref.json()
    assert ref_body["access_token"] and ref_body["refresh_token"]
    new_h = {"Authorization": f"Bearer {ref_body['access_token']}"}
    assert client.get("/api/auth/me", headers=new_h).status_code == 200

    # Logout revokes the underlying UserSession, invalidating both access and refresh tokens
    assert client.post("/api/auth/logout", headers=new_h).status_code == 200
    assert client.get("/api/auth/me", headers=new_h).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": ref_body["refresh_token"]}).status_code == 401


def test_second_payment_with_empty_allocations_marks_invoice_paid(p8_ctx):
    client, _, _, ids = p8_ctx
    h = _auth(client, "owner-a@jk.com", "OwnerAPass123!")

    cust = client.post(
        "/api/customers",
        headers=h,
        json={"company_name": "Two Pay Buyer", "billing_address": "Vijayawada", "state": "Andhra Pradesh", "state_code": "37"},
    )
    assert cust.status_code == 200, cust.text
    cid = cust.json()["id"]

    inv = client.post(
        "/api/invoices",
        headers=h,
        json={
            "customer_id": cid,
            "invoice_date": "2026-06-15",
            "items": [{"description": "Goods", "quantity": 1, "rate": 1000, "gst_rate": 0}],
        },
    )
    assert inv.status_code == 200, inv.text
    inv_id = inv.json()["id"]
    assert client.post(f"/api/invoices/{inv_id}/issue", headers=h).status_code == 200

    # Payment 1: explicit allocation -> PARTIAL
    p1 = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": cid,
            "receipt_date": "2026-06-16",
            "amount": 400,
            "payment_mode": "BANK_TRANSFER",
            "account_name": "Bank Account",
            "allocations": [{"invoice_id": inv_id, "amount": 400}],
        },
    )
    assert p1.status_code == 200, p1.text
    rows1 = [r for r in client.get("/api/invoices", headers=h).json() if r["id"] == inv_id]
    assert rows1[0]["payment_category"] == "PARTIAL"
    assert Decimal(str(rows1[0]["paid_amount"])) == Decimal("400.00")
    assert Decimal(str(rows1[0]["remaining_balance"])) == Decimal("600.00")

    # Payment 2: empty allocations [] (as PaymentsPage sent when boxes were blank) -> must auto-allocate FIFO & mark PAID
    p2 = client.post(
        "/api/payments",
        headers=h,
        json={
            "customer_id": cid,
            "receipt_date": "2026-06-17",
            "amount": 600,
            "payment_mode": "BANK_TRANSFER",
            "account_name": "Bank Account",
            "allocations": [],
        },
    )
    assert p2.status_code == 200, p2.text
    assert p2.json()["voucher_type"] == "BR"

    rows2 = [r for r in client.get("/api/invoices", headers=h).json() if r["id"] == inv_id]
    assert rows2[0]["payment_category"] == "PAID"
    assert rows2[0]["is_paid"] is True
    assert Decimal(str(rows2[0]["paid_amount"])) == Decimal("1000.00")
    assert Decimal(str(rows2[0]["remaining_balance"])) == Decimal("0.00")


def test_custom_overdue_alert_days_setting_and_notification(p8_ctx):
    from datetime import date as _date, timedelta as _td

    client, _, _, _ = p8_ctx
    h = _auth(client, "owner-a@jk.com", "OwnerAPass123!")

    # Create a customer and an unpaid invoice issued 15 days ago
    cid = client.post(
        "/api/customers",
        headers=h,
        json={"company_name": "Late Payer Co", "billing_address": "Vijayawada", "state": "Andhra Pradesh", "state_code": "37"},
    ).json()["id"]
    inv_date = (_date.today() - _td(days=15)).isoformat()
    inv_id = client.post(
        "/api/invoices",
        headers=h,
        json={"customer_id": cid, "issue_date": inv_date, "items": [{"description": "Item", "quantity": 1, "rate": 500, "gst_rate": 0}]},
    ).json()["id"]
    assert client.post(f"/api/invoices/{inv_id}/issue", headers=h).status_code == 200

    # Default threshold is 30 days -> NOT overdue yet (OUTSTANDING_INVOICE)
    s_default = client.get("/api/settings/all", headers=h).json()["notifications"]
    assert s_default["overdue_alert_days"] == 30
    alerts_30 = [a for a in client.get("/api/dashboard", headers=h).json()["alerts"] if a["invoice_id"] == inv_id]
    assert alerts_30 and alerts_30[0]["kind"] == "OUTSTANDING_INVOICE"

    # Set custom threshold to 10 days -> now triggers high-priority OVERDUE_INVOICE
    assert client.put(
        "/api/settings/notifications",
        headers=h,
        json={"notify_overdue_invoices": True, "overdue_alert_days": 10},
    ).status_code == 200
    assert client.get("/api/settings/all", headers=h).json()["notifications"]["overdue_alert_days"] == 10
    alerts_10 = [a for a in client.get("/api/dashboard", headers=h).json()["alerts"] if a["invoice_id"] == inv_id]
    assert alerts_10 and alerts_10[0]["kind"] == "OVERDUE_INVOICE"
    assert "threshold: 10 days" in alerts_10[0]["detail"]
