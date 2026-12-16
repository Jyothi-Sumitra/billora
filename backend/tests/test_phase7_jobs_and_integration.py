from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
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
    BackgroundJobDefinition,
    BackgroundJobExecution,
    Business,
    BusinessInvitation,
    BusinessMembership,
    BusinessSettings,
    BusinessStatus,
    BusinessSubscription,
    Customer,
    EmailDeliveryLog,
    InvitationStatus,
    Invoice,
    MembershipRole,
    MembershipStatus,
    NotificationOutbox,
    PaymentMode,
    PlatformAdmin,
    Product,
    SubscriptionPlan,
    SubscriptionStatus,
    User,
    UserRole,
)
from app.services.jobs import register_job_handler, sanitize_log_text
from app.services.mailer import set_test_mail_hook
from app.services.permissions import seed_permissions


@pytest.fixture()
def p7_ctx(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-cron-secret-phase7-123456")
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
    sent: list[dict] = []
    mail_should_fail = {"flag": False}

    def hook(to, subj, html, txt):
        if mail_should_fail["flag"]:
            raise RuntimeError("Resend timeout Bearer secret-token-999 token=raw-invite-secret")
        sent.append({"to": to, "subject": subj, "text": txt})

    set_test_mail_hook(hook)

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
        legacy = SubscriptionPlan(code="FREE_LEGACY", name="Founder Legacy", active=True)
        capped = SubscriptionPlan(
            code="CAP_10",
            name="Capped 10",
            trial_days=14,
            grace_period_days=5,
            max_customers=5,
            max_invoices_per_month=10,
            active=True,
        )
        db.add_all([legacy, capped])
        db.flush()

        dev = User(
            email="dev@jobills.in",
            full_name="Dev Root",
            password_hash=hash_password("DevPass123!"),
            role=UserRole.DEVELOPER,
            active=True,
            email_verified=True,
        )
        admin_a = User(
            email="owner-a@jk.com",
            full_name="JK Owner",
            password_hash=hash_password("OwnerAPass123!"),
            role=UserRole.ADMIN,
            active=True,
            email_verified=True,
        )
        acct_a = User(
            email="acct-a@jk.com",
            full_name="JK Accountant",
            password_hash=hash_password("AcctAPass123!"),
            role=UserRole.ACCOUNTANT,
            active=True,
            email_verified=True,
        )
        admin_b = User(
            email="owner-b@beta.com",
            full_name="Beta Owner",
            password_hash=hash_password("OwnerBPass123!"),
            role=UserRole.ADMIN,
            active=True,
            email_verified=True,
        )
        db.add_all([dev, admin_a, acct_a, admin_b])
        db.flush()
        db.add(PlatformAdmin(user_id=dev.id, is_active=True, notes="P7 Dev"))

        biz_a = Business(
            owner_id=admin_a.id,
            name="JK Enterprises",
            address="Vijayawada",
            state="Andhra Pradesh",
            state_code="37",
            status=BusinessStatus.ACTIVE,
            active=True,
        )
        biz_b = Business(
            owner_id=admin_b.id,
            name="Beta Corp",
            address="Hyderabad",
            state="Telangana",
            state_code="36",
            status=BusinessStatus.ACTIVE,
            active=True,
        )
        db.add_all([biz_a, biz_b])
        db.flush()
        admin_a.business_id = biz_a.id
        acct_a.business_id = biz_a.id
        admin_b.business_id = biz_b.id

        db.add_all([
            BusinessSettings(business_id=biz_a.id, invoice_prefix="GST", voucher_prefix="GST", active_financial_year="26-27"),
            BusinessSettings(business_id=biz_b.id, invoice_prefix="BET", voucher_prefix="BET", active_financial_year="26-27"),
            BusinessSubscription(business_id=biz_a.id, plan_id=legacy.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessSubscription(
                business_id=biz_b.id,
                plan_id=capped.id,
                status=SubscriptionStatus.TRIALING,
                trial_ends_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1),
            ),
            BusinessMembership(business_id=biz_a.id, user_id=admin_a.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            BusinessMembership(business_id=biz_a.id, user_id=acct_a.id, role=MembershipRole.ACCOUNTANT, status=MembershipStatus.ACTIVE),
            BusinessMembership(business_id=biz_b.id, user_id=admin_b.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            Product(business_id=biz_a.id, name="Steel Valve", unit="Nos", default_rate=Decimal("1000.00"), gst_rate=Decimal("18.00")),
            Customer(business_id=biz_a.id, company_name="JK Customer", billing_address="MG Road", state="Andhra Pradesh", state_code="37"),
        ])
        db.commit()
        ids = {"biz_a": biz_a.id, "biz_b": biz_b.id, "owner_b_id": admin_b.id}

    yield client, TestingSessionLocal, PlatformTestingSessionLocal, ids, sent, mail_should_fail

    register_job_handler("session_and_token_cleanup", None)
    set_test_mail_hook(None)
    app.dependency_overrides.clear()
    get_settings.cache_clear()
    Base.metadata.drop_all(bind=engine)
    PlatformBase.metadata.drop_all(bind=platform_engine)


def _auth(client: TestClient, email: str, pw: str) -> dict[str, str]:
    r = client.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_cron_scheduling_duplicate_lock_stale_recovery_and_retries(p7_ctx):
    client, _, PlatformSessionLocal, _, _, _ = p7_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_admin = _auth(client, "owner-a@jk.com", "OwnerAPass123!")

    # Admin must NOT access Developer job controls; unauthenticated cron is 401
    assert client.get("/api/developer/jobs", headers=h_admin).status_code == 403
    assert client.post("/api/cron/run").status_code == 401
    assert client.post("/api/cron/run", headers={"Authorization": "Bearer wrong"}).status_code == 401

    # Developer lists seeded jobs & tests timezone validation + update
    r_jobs = client.get("/api/developer/jobs", headers=h_dev)
    assert r_jobs.status_code == 200
    keys = {j["job_key"] for j in r_jobs.json()["jobs"]}
    assert {"subscription_lifecycle_sweep", "subscription_usage_alerts", "notification_retry_dispatch", "session_and_token_cleanup"} <= keys
    assert client.put(
        "/api/developer/jobs/subscription_lifecycle_sweep/schedule",
        headers=h_dev,
        json={"timezone": "Invalid/Zone"},
    ).status_code == 422
    assert client.put(
        "/api/developer/jobs/subscription_lifecycle_sweep/schedule",
        headers=h_dev,
        json={"timezone": "Asia/Kolkata", "interval_minutes": 15, "max_retries": 2},
    ).status_code == 200

    # Simulate active concurrent lock -> manual trigger returns 409 & cron returns SKIPPED_LOCKED
    with PlatformSessionLocal() as pdb:
        j = pdb.get(BackgroundJobDefinition, "subscription_lifecycle_sweep")
        j.lock_token = "active-worker-lease"
        j.lock_expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5)
        pdb.commit()

    assert client.post("/api/developer/jobs/subscription_lifecycle_sweep/run", headers=h_dev).status_code == 409
    r_cron_locked = client.post(
        "/api/cron/run?job_key=subscription_lifecycle_sweep",
        headers={"Authorization": "Bearer test-cron-secret-phase7-123456"},
    )
    assert r_cron_locked.status_code == 200
    assert r_cron_locked.json()["results"][0]["status"] == "SKIPPED_LOCKED"

    # Simulate stale/interrupted job lock -> automatically recovered as INTERRUPTED and executed cleanly
    with PlatformSessionLocal() as pdb:
        j = pdb.get(BackgroundJobDefinition, "subscription_lifecycle_sweep")
        j.lock_token = "crashed-lambda-lease"
        j.lock_expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=10)
        pdb.add(BackgroundJobExecution(job_key="subscription_lifecycle_sweep", trigger_source="CRON", status="RUNNING"))
        pdb.commit()

    r_cron_ok = client.post(
        "/api/cron/run?job_key=subscription_lifecycle_sweep",
        headers={"Authorization": "Bearer test-cron-secret-phase7-123456"},
    )
    assert r_cron_ok.status_code == 200
    assert r_cron_ok.json()["results"][0]["status"] == "SUCCEEDED"
    with PlatformSessionLocal() as pdb:
        interrupted = pdb.query(BackgroundJobExecution).filter_by(job_key="subscription_lifecycle_sweep", status="INTERRUPTED").count()
        assert interrupted == 1

    # Pause/Resume + Retry recovery after transient failure + secret sanitization
    assert client.post("/api/developer/jobs/session_and_token_cleanup/pause", headers=h_dev).status_code == 200
    r_paused = client.post(
        "/api/cron/run?job_key=session_and_token_cleanup",
        headers={"Authorization": "Bearer test-cron-secret-phase7-123456"},
    )
    assert r_paused.json()["results"][0]["status"] == "SKIPPED_PAUSED"
    assert client.post("/api/developer/jobs/session_and_token_cleanup/resume", headers=h_dev).status_code == 200

    calls = {"n": 0}
    def flaky_handler(_db, _pdb):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Transient DB error with token=secret123 and Bearer abcdef")
        return {"recovered": True}

    register_job_handler("session_and_token_cleanup", flaky_handler)
    r_fail = client.post("/api/developer/jobs/session_and_token_cleanup/run", headers=h_dev)
    assert r_fail.status_code == 200
    assert r_fail.json()["status"] == "RETRY_SCHEDULED"
    assert "[REDACTED]" in r_fail.json()["error"]
    assert "secret123" not in r_fail.json()["error"]

    r_rec = client.post("/api/developer/jobs/session_and_token_cleanup/retry", headers=h_dev)
    assert r_rec.status_code == 200 and r_rec.json()["status"] == "SUCCEEDED"


def test_subscription_automation_usage_alerts_and_outbox_retries(p7_ctx):
    client, SessionLocal, PlatformSessionLocal, ids, sent, mail_should_fail = p7_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_admin_b = _auth(client, "owner-b@beta.com", "OwnerBPass123!")

    # Populate Beta Corp to 4/5 customers (80% threshold) + expire a pending invitation
    with SessionLocal() as db:
        for i in range(4):
            db.add(Customer(business_id=ids["biz_b"], company_name=f"B Cust {i}", billing_address="Hyd", state="Telangana", state_code="36"))
        db.add(
            BusinessInvitation(
                business_id=ids["biz_b"],
                email="stale@beta.com",
                role=MembershipRole.ACCOUNTANT,
                token_hash="hash-stale-invite-token",
                status=InvitationStatus.PENDING,
                invited_by_user_id=ids["owner_b_id"],
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2),
            )
        )
        db.commit()

    # Make email fail transiently during lifecycle sweep + usage alerts
    mail_should_fail["flag"] = True
    assert client.post("/api/developer/jobs/subscription_lifecycle_sweep/run", headers=h_dev).status_code == 200
    assert client.post("/api/developer/jobs/subscription_usage_alerts/run", headers=h_dev).status_code == 200

    # Verify Beta Corp transitioned TRIALING -> PAST_DUE, JK Enterprises stayed LEGACY_EXEMPT,
    # and failed emails landed in NotificationOutbox with status=RETRYING & sanitized error
    with SessionLocal() as db:
        sub_a = db.query(BusinessSubscription).filter_by(business_id=ids["biz_a"]).first()
        sub_b = db.query(BusinessSubscription).filter_by(business_id=ids["biz_b"]).first()
        assert sub_a.status == SubscriptionStatus.LEGACY_EXEMPT
        assert sub_b.status == SubscriptionStatus.PAST_DUE

    with PlatformSessionLocal() as pdb:
        retrying_rows = pdb.query(NotificationOutbox).filter(NotificationOutbox.status == "RETRYING").all()
        assert len(retrying_rows) >= 2
        for row in retrying_rows:
            assert "raw-invite-secret" not in (row.last_error or "")
            assert "[REDACTED]" in (row.last_error or "")
            # Make immediately due for retry worker
            row.next_retry_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)
        pdb.commit()

    # Recover email provider & run notification_retry_dispatch -> delivers and deduplicates cleanly
    mail_should_fail["flag"] = False
    r_disp = client.post("/api/developer/jobs/notification_retry_dispatch/run", headers=h_dev)
    assert r_disp.status_code == 200
    assert r_disp.json()["summary"]["sent"] >= 2
    assert any("approaching limit" in m["subject"].lower() for m in sent)

    # Re-running usage alerts does NOT duplicate already-notified monthly warning
    prev_sent_count = len(sent)
    assert client.post("/api/developer/jobs/subscription_usage_alerts/run", headers=h_dev).json()["summary"]["alerts_triggered"] == 0
    assert len(sent) == prev_sent_count

    # Run cleanup job -> marks overdue invitation EXPIRED while preserving financial records
    r_clean = client.post("/api/developer/jobs/session_and_token_cleanup/run", headers=h_dev)
    assert r_clean.json()["summary"]["expired_invitations"] == 1

    # Suspend Beta Corp -> historical read endpoints still work cleanly
    assert client.post(
        f"/api/developer/businesses/{ids['biz_b']}/subscription/transition",
        headers=h_dev,
        json={"action": "suspend"},
    ).status_code == 200
    assert client.get("/api/dashboard", headers=h_admin_b).status_code == 200
    assert client.get("/api/invoices", headers=h_admin_b).status_code == 200
    assert client.get("/api/reports/outstanding", headers=h_admin_b).status_code == 200


def test_draft_edit_concurrent_invoice_numbering_payment_dedup_and_rbac(p7_ctx):
    client, SessionLocal, _, ids, _, _ = p7_ctx
    h_admin_a = _auth(client, "owner-a@jk.com", "OwnerAPass123!")
    h_acct_a = _auth(client, "acct-a@jk.com", "AcctAPass123!")
    h_admin_b = _auth(client, "owner-b@beta.com", "OwnerBPass123!")

    with SessionLocal() as db:
        cust_a = db.query(Customer).filter_by(business_id=ids["biz_a"]).first()
        prod_a = db.query(Product).filter_by(business_id=ids["biz_a"]).first()
        cid_a, pid_a = cust_a.id, prod_a.id

    # 1. Create draft -> Edit draft -> Issue -> Verify Decimal GST + Ledger balance
    r_draft = client.post(
        "/api/invoices",
        headers=h_acct_a,
        json={
            "customer_id": cid_a,
            "issue_date": "2026-07-01",
            "items": [{"product_id": pid_a, "description": "Valve V1", "quantity": 1, "rate": 1000, "gst_rate": 18}],
        },
    )
    assert r_draft.status_code == 200
    inv_id = r_draft.json()["id"]

    r_edit = client.put(
        f"/api/invoices/{inv_id}",
        headers=h_acct_a,
        json={
            "customer_id": cid_a,
            "issue_date": "2026-07-01",
            "items": [{"product_id": pid_a, "description": "Valve V2 Updated", "quantity": 2, "rate": 1000, "gst_rate": 18}],
        },
    )
    assert r_edit.status_code == 200
    assert Decimal(r_edit.json()["grand_total"]) == Decimal("2360.00")

    r_iss = client.post(f"/api/invoices/{inv_id}/issue", headers=h_acct_a)
    assert r_iss.status_code == 200
    assert r_iss.json()["number"] == "GST/26-27/1"

    # Cross-tenant guard: Business B cannot read/edit/issue Business A's invoice or customer
    assert client.get(f"/api/invoices/{inv_id}", headers=h_admin_b).status_code == 404
    assert client.put(
        f"/api/invoices/{inv_id}",
        headers=h_admin_b,
        json={"customer_id": cid_a, "items": [{"description": "X", "quantity": 1, "rate": 10, "gst_rate": 0}]},
    ).status_code == 404
    assert client.get(f"/api/customers/{cid_a}/ledger", headers=h_admin_b).status_code == 404

    # Accountant cannot access Admin-only settings or invoice cancellation
    assert client.get("/api/settings/all", headers=h_acct_a).status_code == 403
    assert client.post(f"/api/invoices/{inv_id}/cancel", headers=h_acct_a, json={"reason": "No"}).status_code == 403

    # 2. Duplicate payment idempotency + BR voucher settlement reconciliation
    idem = "idem-p7-payment-001"
    p_payload = {
        "customer_id": cid_a,
        "receipt_date": "2026-07-05",
        "amount": 2360.00,
        "payment_mode": "BANK_TRANSFER",
        "account_name": "SBI Current",
        "idempotency_key": idem,
        "allocations": [{"invoice_id": inv_id, "amount": 2360.00}],
    }
    p1 = client.post("/api/payments", headers=h_acct_a, json=p_payload)
    p2 = client.post("/api/payments", headers=h_acct_a, json=p_payload)
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()["id"] == p2.json()["id"]
    assert p1.json()["voucher_type"] == "BR"

    ledger = client.get(f"/api/customers/{cid_a}/ledger", headers=h_admin_a).json()
    assert Decimal(ledger["summary"]["closing_balance"]) == Decimal("0.00")

    # 3. Concurrent invoice issuance in its own file-backed SQLite DB -> all issued numbers strictly unique


def test_concurrent_invoice_issuance_unique_numbers(tmp_path):
    db_file = tmp_path / "conc_inv.db"
    plat_file = tmp_path / "conc_inv_plat.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False, "timeout": 30})
    platform_engine = create_engine(
        f"sqlite:///{plat_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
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
    try:
        with TestingSessionLocal() as db:
            seed_permissions(db)
            plan = SubscriptionPlan(code="FREE_LEGACY", name="Free Legacy", active=True)
            owner = User(
                email="conc-inv@jk.com",
                full_name="Conc Owner",
                password_hash=hash_password("ConcPass123!"),
                role=UserRole.ADMIN,
                active=True,
                email_verified=True,
            )
            db.add_all([plan, owner])
            db.flush()
            biz = Business(
                owner_id=owner.id,
                name="Conc Inv Biz",
                address="Vijayawada",
                state="Andhra Pradesh",
                state_code="37",
                status=BusinessStatus.ACTIVE,
                active=True,
            )
            db.add(biz)
            db.flush()
            owner.business_id = biz.id
            db.add_all([
                BusinessSettings(business_id=biz.id, invoice_prefix="GST", voucher_prefix="GST", active_financial_year="26-27"),
                BusinessSubscription(business_id=biz.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
                BusinessMembership(business_id=biz.id, user_id=owner.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            ])
            cust = Customer(business_id=biz.id, company_name="Conc Client", billing_address="MG Road", state="Andhra Pradesh", state_code="37")
            prod = Product(business_id=biz.id, name="Bolt", unit="Nos", default_rate=Decimal("100.00"), gst_rate=Decimal("18.00"))
            db.add_all([cust, prod])
            db.commit()
            cid, pid = cust.id, prod.id

        with TestClient(app) as c:
            h = _auth(c, "conc-inv@jk.com", "ConcPass123!")
            draft_ids = []
            for k in range(5):
                rd = c.post(
                    "/api/invoices",
                    headers=h,
                    json={
                        "customer_id": cid,
                        "issue_date": "2026-07-10",
                        "items": [{"product_id": pid, "description": f"Concurrent Valve {k}", "quantity": 1, "rate": 500, "gst_rate": 18}],
                    },
                )
                assert rd.status_code == 200
                draft_ids.append(rd.json()["id"])

        def issue_one(iid: int):
            with TestClient(app) as local_client:
                return local_client.post(f"/api/invoices/{iid}/issue", headers=h)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(issue_one, draft_ids))

        assert all(r.status_code == 200 for r in results), [r.text for r in results]
        numbers = [r.json()["number"] for r in results]
        assert len(set(numbers)) == 5
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        PlatformBase.metadata.drop_all(bind=platform_engine)
