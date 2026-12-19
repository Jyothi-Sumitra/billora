from datetime import datetime, timedelta, timezone
from io import BytesIO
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
    MembershipRole,
    MembershipStatus,
    PlatformAdmin,
    PlatformAuditLog,
    SubscriptionHistory,
    SubscriptionNotificationLog,
    SubscriptionPlan,
    SubscriptionStatus,
    User,
    UserRole,
)
from app.services.billing_adapter import get_billing_readiness_status
from app.services.mailer import set_test_mail_hook
from app.services.permissions import seed_permissions


@pytest.fixture()
def sub_ctx():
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
    sent: list[dict] = []
    set_test_mail_hook(lambda to, subj, html, txt: sent.append({"to": to, "subject": subj, "text": txt}))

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
        legacy_plan = SubscriptionPlan(
            code="FREE_LEGACY",
            name="Founder Legacy",
            description="Unlimited founder plan",
            trial_days=14,
            grace_period_days=7,
            features_json='{"backups": true, "reports": true}',
            active=True,
        )
        starter_plan = SubscriptionPlan(
            code="STARTER_TEST",
            name="Starter Limited",
            description="Capped plan for entitlement verification",
            price_inr_monthly=999,
            price_inr_yearly=9999,
            trial_days=14,
            grace_period_days=3,
            max_users=1,
            max_invoices_per_month=1,
            max_customers=1,
            max_products=1,
            max_storage_mb=1,
            features_json='{"backups": true, "reports": true}',
            active=True,
        )
        db.add_all([legacy_plan, starter_plan])
        db.flush()

        dev = User(
            email="dev@jobills.in",
            full_name="Platform Dev",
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
        owner_b = User(
            email="owner-b@acme.com",
            full_name="Acme Owner",
            password_hash=hash_password("OwnerBPass123!"),
            role=UserRole.ADMIN,
            active=True,
            email_verified=True,
        )
        db.add_all([dev, owner_a, owner_b])
        db.flush()
        db.add(PlatformAdmin(user_id=dev.id, is_active=True, notes="Phase 6 Dev"))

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
            owner_id=owner_b.id,
            name="Acme Traders",
            address="Hyderabad",
            state="Telangana",
            state_code="36",
            status=BusinessStatus.ACTIVE,
            active=True,
        )
        db.add_all([biz_a, biz_b])
        db.flush()
        owner_a.business_id = biz_a.id
        owner_b.business_id = biz_b.id

        db.add_all([
            BusinessSettings(business_id=biz_a.id, invoice_prefix="GST", voucher_prefix="GST", active_financial_year="26-27"),
            BusinessSettings(business_id=biz_b.id, invoice_prefix="ACM", voucher_prefix="ACM", active_financial_year="26-27"),
            BusinessSubscription(business_id=biz_a.id, plan_id=legacy_plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessSubscription(
                business_id=biz_b.id,
                plan_id=starter_plan.id,
                status=SubscriptionStatus.TRIALING,
                trial_ends_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=10),
            ),
            BusinessMembership(business_id=biz_a.id, user_id=owner_a.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            BusinessMembership(business_id=biz_b.id, user_id=owner_b.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
        ])
        db.commit()
        ids = {"dev_id": dev.id, "biz_a": biz_a.id, "biz_b": biz_b.id}

    yield client, TestingSessionLocal, PlatformTestingSessionLocal, ids, sent
    set_test_mail_hook(None)
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    PlatformBase.metadata.drop_all(bind=platform_engine)


def _auth(client: TestClient, email: str, pw: str) -> dict[str, str]:
    r = client.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_subscription_transitions_and_permission_boundaries(sub_ctx):
    client, SessionLocal, PlatformSessionLocal, ids, _ = sub_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_admin_b = _auth(client, "owner-b@acme.com", "OwnerBPass123!")

    # Admin must NOT mutate platform plans or subscriptions
    assert client.post(
        "/api/developer/subscription-plans",
        headers=h_admin_b,
        json={"code": "HACK", "name": "Hack", "price_inr_monthly": 0, "price_inr_yearly": 0},
    ).status_code == 403
    assert client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_admin_b,
        json={"action": "set_legacy_exempt"},
    ).status_code == 403
    assert client.post("/api/developer/subscriptions/process-lifecycle", headers=h_admin_b).status_code == 403

    # Developer creates/updates configurable plan entitlements in DB
    r_plan = client.post(
        "/api/developer/subscription-plans",
        headers=h_dev,
        json={
            "code": "GROWTH_PRO",
            "name": "Growth Pro",
            "description": "Growing manufacturer tier",
            "price_inr_monthly": 1999,
            "price_inr_yearly": 19990,
            "trial_days": 21,
            "grace_period_days": 5,
            "max_users": 5,
            "max_invoices_per_month": 500,
            "max_customers": 200,
            "max_products": 300,
            "max_storage_mb": 250,
            "features_json": '{"backups": true, "reports": true}',
            "active": True,
        },
    )
    assert r_plan.status_code == 200, r_plan.text

    # Valid transitions: TRIALING -> ACTIVE -> PAST_DUE -> SUSPENDED -> CANCELLED -> ACTIVE -> LEGACY_EXEMPT
    for action, expected_status in [
        ("activate", "ACTIVE"),
        ("mark_past_due", "PAST_DUE"),
        ("suspend", "SUSPENDED"),
        ("cancel", "CANCELLED"),
        ("activate", "ACTIVE"),
        ("set_legacy_exempt", "LEGACY_EXEMPT"),
    ]:
        r = client.post(
            f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
            headers=h_dev,
            json={"action": action, "plan_code": "GROWTH_PRO", "notes": f"Test {action}"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == expected_status

    # Invalid transition: CANCELLED cannot go directly to SUSPENDED
    assert client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "cancel"},
    ).status_code == 200
    r_bad = client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "suspend"},
    )
    assert r_bad.status_code == 422

    # History & platform audit logs recorded every transition
    with SessionLocal() as db:
        hist_count = db.query(SubscriptionHistory).filter_by(business_id=ids["biz_b"]).count()
        assert hist_count >= 7
    with PlatformSessionLocal() as pdb:
        aud_count = pdb.query(PlatformAuditLog).filter_by(action="SUBSCRIPTION_LIFECYCLE_CHANGED", target_business_id=ids["biz_b"]).count()
        assert aud_count >= 7

    # Billing readiness stays gateway-free
    billing = get_billing_readiness_status()
    assert billing["gateway_configured"] is False
    assert billing["supported_mode"] == "MANUAL_OR_LEGACY"


def test_trial_expiry_grace_extension_legacy_exempt_and_notification_dedup(sub_ctx):
    client, SessionLocal, _, ids, sent = sub_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_admin_a = _auth(client, "owner-a@jk.com", "OwnerAPass123!")
    h_admin_b = _auth(client, "owner-b@acme.com", "OwnerBPass123!")

    # Set Acme trial ending in 1 day -> triggers TRIAL_ENDING_SOON once (deduplicated)
    with SessionLocal() as db:
        sub_b = db.query(BusinessSubscription).filter_by(business_id=ids["biz_b"]).first()
        sub_b.trial_ends_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
        db.commit()

    r1 = client.get("/api/subscription/me", headers=h_admin_b)
    r2 = client.get("/api/subscription/me", headers=h_admin_b)
    assert r1.status_code == 200 and r2.status_code == 200
    assert len([m for m in sent if "trial ending soon" in m["subject"].lower()]) == 1

    # Move trial_ends_at into the past -> lifecycle sweep places Acme into PAST_DUE grace period & sends deduplicated TRIAL_EXPIRED email
    with SessionLocal() as db:
        sub_b = db.query(BusinessSubscription).filter_by(business_id=ids["biz_b"]).first()
        sub_b.trial_ends_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        db.commit()

    sweep1 = client.post("/api/developer/subscriptions/process-lifecycle", headers=h_dev)
    sweep2 = client.post("/api/developer/subscriptions/process-lifecycle", headers=h_dev)
    assert sweep1.status_code == 200 and sweep1.json()["transitioned"] == 1
    assert sweep2.status_code == 200 and sweep2.json()["transitioned"] == 0

    # JK Enterprises stays LEGACY_EXEMPT untouched!
    me_a = client.get("/api/subscription/me", headers=h_admin_a).json()
    assert me_a["status"] == "LEGACY_EXEMPT"
    me_b = client.get("/api/subscription/me", headers=h_admin_b).json()
    assert me_b["status"] == "PAST_DUE"
    assert me_b["dates"]["grace_ends_at"] is not None

    # Extend trial from PAST_DUE restores TRIALING
    r_ext = client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "extend_trial", "trial_days": 10, "notes": "Customer requested extra evaluation days"},
    )
    assert r_ext.status_code == 200
    assert r_ext.json()["status"] == "TRIALING"

    # Expire past trial + grace -> moves to SUSPENDED
    with SessionLocal() as db:
        sub_b = db.query(BusinessSubscription).filter_by(business_id=ids["biz_b"]).first()
        sub_b.status = SubscriptionStatus.PAST_DUE
        sub_b.grace_ends_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
        db.commit()
        notifs = db.query(SubscriptionNotificationLog).filter_by(business_id=ids["biz_b"]).count()
        assert notifs >= 2

    client.post("/api/developer/subscriptions/process-lifecycle", headers=h_dev)
    assert client.get("/api/subscription/me", headers=h_admin_b).json()["status"] == "SUSPENDED"


def test_plan_entitlements_tenant_isolation_and_historical_access_when_expired(sub_ctx):
    client, SessionLocal, _, ids, sent = sub_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_admin_a = _auth(client, "owner-a@jk.com", "OwnerAPass123!")
    h_admin_b = _auth(client, "owner-b@acme.com", "OwnerBPass123!")

    # Business B is on STARTER_TEST: max_users=1, max_customers=1, max_products=1, max_invoices_per_month=1, max_storage_mb=1
    # 1. User limit already at 1/1 (owner_b itself) -> inviting accountant or creating user fails 403
    r_inv = client.post("/api/team/invitations", headers=h_admin_b, json={"email": "new-acct@acme.com"})
    assert r_inv.status_code == 403
    assert "User limit reached" in r_inv.json()["detail"]

    # 2. Customer limit: 1st succeeds, 2nd fails 403, CSV import > limit fails 403
    c1 = client.post(
        "/api/customers",
        headers=h_admin_b,
        json={"company_name": "Client 1", "billing_address": "MG Road", "state": "Telangana", "state_code": "36"},
    )
    assert c1.status_code == 200, c1.text
    cid_b = c1.json()["id"]
    c2 = client.post(
        "/api/customers",
        headers=h_admin_b,
        json={"company_name": "Client 2", "billing_address": "Road 2", "state": "Telangana", "state_code": "36"},
    )
    assert c2.status_code == 403 and "Customer limit reached" in c2.json()["detail"]

    # 3. Product limit: 1st succeeds, 2nd fails 403
    p1 = client.post(
        "/api/products",
        headers=h_admin_b,
        json={"name": "Box", "unit": "Nos", "default_rate": 100, "gst_rate": 18},
    )
    assert p1.status_code == 200, p1.text
    p2 = client.post(
        "/api/products",
        headers=h_admin_b,
        json={"name": "Carton", "unit": "Nos", "default_rate": 200, "gst_rate": 18},
    )
    assert p2.status_code == 403 and "Product limit reached" in p2.json()["detail"]

    # 4. Invoice limit: 1st succeeds + issued, 2nd fails 403
    inv1 = client.post(
        "/api/invoices",
        headers=h_admin_b,
        json={
            "customer_id": cid_b,
            "invoice_date": "2026-06-10",
            "items": [{"product_id": p1.json()["id"], "description": "Box", "quantity": 2, "rate": 100, "gst_rate": 18}],
        },
    )
    assert inv1.status_code == 200, inv1.text
    inv_id = inv1.json()["id"]
    assert client.post(f"/api/invoices/{inv_id}/issue", headers=h_admin_b).status_code == 200
    inv2 = client.post(
        "/api/invoices",
        headers=h_admin_b,
        json={
            "customer_id": cid_b,
            "invoice_date": "2026-06-11",
            "items": [{"product_id": p1.json()["id"], "description": "Box", "quantity": 1, "rate": 100, "gst_rate": 18}],
        },
    )
    assert inv2.status_code == 403 and "Monthly invoice limit reached" in inv2.json()["detail"]

    # Plan-limit notification email sent ONCE per resource per month (deduplicated)
    assert len([m for m in sent if "plan limit reached (invoices)" in m["subject"].lower()]) == 1
    assert client.post(
        "/api/invoices",
        headers=h_admin_b,
        json={"customer_id": cid_b, "invoice_date": "2026-06-12", "items": [{"description": "Box", "quantity": 1, "rate": 100, "gst_rate": 18}]},
    ).status_code == 403
    assert len([m for m in sent if "plan limit reached (invoices)" in m["subject"].lower()]) == 1

    # 5. Storage limit check (1.2 MB PDF template on 1 MB limit fails 403)
    big_pdf = b"%PDF-1.4\n" + (b"0" * (1200 * 1024))
    r_tmpl = client.post(
        "/api/business/template",
        headers=h_admin_b,
        files={"file": ("template.pdf", BytesIO(big_pdf), "application/pdf")},
    )
    assert r_tmpl.status_code == 403 and "Storage limit reached" in r_tmpl.json()["detail"]

    # 6. Tenant isolation: Business A (JK Enterprises) is completely unaffected by Business B hitting all quotas!
    for i in range(2):
        assert client.post(
            "/api/customers",
            headers=h_admin_a,
            json={"company_name": f"JK Buyer {i}", "billing_address": "Vijayawada", "state": "Andhra Pradesh", "state_code": "37"},
        ).status_code == 200

    # 7. Suspend Business B -> mutations blocked, but ALL historical financial reads & exports STILL WORK!
    assert client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "suspend", "notes": "Testing expired historical access"},
    ).status_code == 200

    assert client.post("/api/settings/data/backup", headers=h_admin_b, json={}).status_code == 403
    assert client.get("/api/dashboard", headers=h_admin_b).status_code == 200
    assert client.get("/api/invoices", headers=h_admin_b).status_code == 200
    assert client.get(f"/api/invoices/{inv_id}/pdf", headers=h_admin_b).status_code == 200
    assert client.get(f"/api/customers/{cid_b}/ledger", headers=h_admin_b).status_code == 200
    assert client.get(f"/api/customers/{cid_b}/statement/pdf", headers=h_admin_b).status_code == 200
    assert client.get(f"/api/customers/{cid_b}/statement/csv", headers=h_admin_b).status_code == 200
    assert client.get("/api/settings/data/export/invoices", headers=h_admin_b).status_code == 200

    # Business B admin can inspect only Business B usage (check /api/subscription/me reports 1 customer, not Business A's 2)
    me_b = client.get("/api/subscription/me", headers=h_admin_b).json()
    assert me_b["business_id"] == ids["biz_b"]
    assert me_b["usage"]["customers"] == 1


def test_monthly_and_annual_billing_cycles(sub_ctx):
    client, _, _, ids, _ = sub_ctx

    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_b = _auth(client, "owner-b@acme.com", "OwnerBPass123!")

    # Activate Business B on STARTER_TEST Monthly -> ~30 days, monthly INR rate
    act_m = client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "activate", "plan_code": "STARTER_TEST", "billing_cycle": "MONTHLY", "notes": "Monthly signup"},
    )
    assert act_m.status_code == 200, act_m.text
    d_m = act_m.json()
    assert d_m["billing_cycle"] == "MONTHLY"
    assert d_m["current_rate_inr"] == "999.00"
    assert 29 <= d_m["dates"]["days_remaining"] <= 30

    # Switch & renew Business B on ANNUAL -> extends by 365 days & uses yearly INR rate
    act_y = client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "renew", "plan_code": "STARTER_TEST", "billing_cycle": "ANNUAL", "notes": "Switched to annual"},
    )
    assert act_y.status_code == 200, act_y.text
    d_y = act_y.json()
    assert d_y["billing_cycle"] == "ANNUAL"
    assert d_y["current_rate_inr"] == "9999.00"
    assert d_y["dates"]["days_remaining"] >= 390  # 30 remaining + 365 renewed

    # Invalid billing_cycle rejected cleanly
    bad = client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "activate", "billing_cycle": "WEEKLY"},
    )
    assert bad.status_code == 422

    # Admin /api/subscription/me exposes billing_cycle, current_rate_inr, and available_plans with annual savings %
    me = client.get("/api/subscription/me", headers=h_b).json()
    assert me["billing_cycle"] == "ANNUAL"
    assert me["current_rate_inr"] == "9999.00"
    starter_opts = [p for p in me["available_plans"] if p["code"] == "STARTER_TEST"]
    assert len(starter_opts) == 1
    assert starter_opts[0]["price_inr_monthly"] == "999.00"
    assert starter_opts[0]["price_inr_yearly"] == "9999.00"
    assert starter_opts[0]["annual_savings_pct"] == 17  # (999*12 - 9999) / (999*12) = 16.59% -> 17%

    # Developer subscription listing & history reflect billing_cycle and effective rate
    dev_subs = client.get("/api/developer/subscriptions", headers=h_dev).json()
    b_row = [x for x in dev_subs["items"] if x["business_id"] == ids["biz_b"]][0]
    assert b_row["billing_cycle"] == "ANNUAL"
    assert b_row["effective_price_inr"] == "9999.00"
    assert dev_subs["history"][0]["billing_cycle"] == "ANNUAL"

    # Developer PUT edit can switch billing_cycle back to MONTHLY
    upd = client.put(
        f"/api/developer/businesses/{ids['biz_b']}/subscription",
        headers=h_dev,
        json={"plan_code": "STARTER_TEST", "status": "ACTIVE", "billing_cycle": "MONTHLY", "notes": "Back to monthly"},
    )
    assert upd.status_code == 200, upd.text
    assert client.get("/api/subscription/me", headers=h_b).json()["billing_cycle"] == "MONTHLY"


def test_legacy_plan_hidden_and_payment_request_approval_flow(sub_ctx):
    client, _, _, ids, _ = sub_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_b = _auth(client, "owner-b@acme.com", "OwnerBPass123!")

    # FREE_LEGACY must never appear in customer-facing available_plans
    me_before = client.get("/api/subscription/me", headers=h_b).json()
    plan_codes = [p["code"] for p in me_before["available_plans"]]
    assert "FREE_LEGACY" not in plan_codes
    assert "STARTER_TEST" in plan_codes

    # Directly requesting FREE_LEGACY via API is rejected
    bad_leg = client.post(
        "/api/subscription/request-plan",
        headers=h_b,
        json={"plan_code": "FREE_LEGACY", "billing_cycle": "ANNUAL", "payment_mode": "UPI", "payment_reference": "UTR-999"},
    )
    assert bad_leg.status_code == 404

    # Business B chooses STARTER_TEST Annually and submits payment reference (stays TRIALING until Developer approves)
    req_res = client.post(
        "/api/subscription/request-plan",
        headers=h_b,
        json={
            "plan_code": "STARTER_TEST",
            "billing_cycle": "ANNUAL",
            "payment_mode": "UPI",
            "payment_reference": "UTR-432109876",
            "notes": "Paid via GPay",
        },
    )
    assert req_res.status_code == 200, req_res.text
    req_id = req_res.json()["id"]
    assert req_res.json()["status"] == "PENDING"
    assert req_res.json()["amount_inr"] == "9999.00"

    # Duplicate pending request blocked
    dup = client.post(
        "/api/subscription/request-plan",
        headers=h_b,
        json={"plan_code": "STARTER_TEST", "billing_cycle": "MONTHLY", "payment_mode": "UPI", "payment_reference": "UTR-DUP"},
    )
    assert dup.status_code == 409

    # Still TRIALING until Developer verifies payment; pending_request shown to Admin
    me_pending = client.get("/api/subscription/me", headers=h_b).json()
    assert me_pending["status"] == "TRIALING"
    assert me_pending["pending_request"]["payment_reference"] == "UTR-432109876"

    # Developer sees request in /api/developer/subscriptions and approves it -> activates ANNUAL plan for 365 days
    dev_view = client.get("/api/developer/subscriptions", headers=h_dev).json()
    assert any(r["id"] == req_id and r["status"] == "PENDING" for r in dev_view["payment_requests"])

    rev = client.post(
        f"/api/developer/subscription-requests/{req_id}/review",
        headers=h_dev,
        json={"decision": "APPROVE", "review_notes": "Verified in bank statement"},
    )
    assert rev.status_code == 200, rev.text
    assert rev.json()["status"] == "APPROVED"

    me_after = client.get("/api/subscription/me", headers=h_b).json()
    assert me_after["status"] == "ACTIVE"
    assert me_after["billing_cycle"] == "ANNUAL"
    assert me_after["pending_request"] is None
    assert me_after["dates"]["days_remaining"] >= 364


def test_direct_upi_intent_qr_and_deep_links(sub_ctx):
    client, _, _, _, _ = sub_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_b = _auth(client, "owner-b@acme.com", "OwnerBPass123!")

    # Before UPI ID is configured -> configured=False
    r0 = client.get("/api/subscription/upi-intent?plan_code=STARTER_TEST&billing_cycle=MONTHLY", headers=h_b)
    assert r0.status_code == 200, r0.text
    assert r0.json()["configured"] is False

    # Legacy plan never exposes UPI intent
    assert client.get("/api/subscription/upi-intent?plan_code=FREE_LEGACY&billing_cycle=MONTHLY", headers=h_b).status_code == 404

    # Developer configures direct UPI ID & name via platform settings
    upd = client.put(
        "/api/developer/settings",
        headers=h_dev,
        json={"payment_upi_id": "jobills@okicici", "payment_upi_name": "Jobills Billing"},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["payment_upi_id"] == "jobills@okicici"

    # Admin gets real scannable SVG QR + GPay, PhonePe, Paytm, and generic UPI deep links
    r1 = client.get("/api/subscription/upi-intent?plan_code=STARTER_TEST&billing_cycle=ANNUAL", headers=h_b)
    assert r1.status_code == 200, r1.text
    data = r1.json()
    assert data["configured"] is True
    assert data["amount_inr"] == "9999.00"
    assert data["upi_link"].startswith("upi://pay?") and "jobills%40okicici" in data["upi_link"]
    assert data["gpay_link"].startswith("tez://upi/pay?")
    assert data["phonepe_link"].startswith("phonepe://pay?")
    assert data["paytm_link"].startswith("paytmmp://pay?")
    assert data["qr_svg_data_url"].startswith("data:image/svg+xml;base64,")
