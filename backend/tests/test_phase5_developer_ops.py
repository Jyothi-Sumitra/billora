from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import pytest
from fastapi.testclient import TestClient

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
    SubscriptionPlan,
    SubscriptionStatus,
    User,
    UserRole,
)
from app.services.mailer import set_test_mail_hook
from app.services.permissions import seed_permissions


@pytest.fixture()
def dev_ctx():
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
        plan = SubscriptionPlan(code="FREE_LEGACY", name="Free Legacy", active=True)
        db.add(plan)
        db.flush()

        dev = User(
            email="dev@jobills.in",
            full_name="Platform Dev",
            password_hash=hash_password("DevPass123!"),
            role=UserRole.DEVELOPER,
            active=True,
            email_verified=True,
        )
        admin = User(
            email="owner@jk.com",
            full_name="JK Owner",
            password_hash=hash_password("AdminPass123!"),
            role=UserRole.ADMIN,
            active=True,
            email_verified=True,
        )
        acct = User(
            email="acct@jk.com",
            full_name="JK Accountant",
            password_hash=hash_password("AcctPass123!"),
            role=UserRole.ACCOUNTANT,
            active=True,
            email_verified=True,
        )
        db.add_all([dev, admin, acct])
        db.flush()
        db.add(PlatformAdmin(user_id=dev.id, is_active=True, notes="Seeded dev"))

        biz = Business(
            owner_id=admin.id,
            name="JK Enterprises",
            address="Vijayawada",
            state="Andhra Pradesh",
            state_code="37",
            status=BusinessStatus.ACTIVE,
            active=True,
        )
        db.add(biz)
        db.flush()
        admin.business_id = biz.id
        acct.business_id = biz.id
        db.add_all([
            BusinessSettings(business_id=biz.id, invoice_prefix="GST", voucher_prefix="GST", active_financial_year="26-27"),
            BusinessSubscription(business_id=biz.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessMembership(business_id=biz.id, user_id=admin.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            BusinessMembership(business_id=biz.id, user_id=acct.id, role=MembershipRole.ACCOUNTANT, status=MembershipStatus.ACTIVE),
        ])
        db.commit()
        ids = {"dev_id": dev.id, "admin_id": admin.id, "acct_id": acct.id, "biz_id": biz.id}

    yield client, TestingSessionLocal, PlatformTestingSessionLocal, ids, sent
    set_test_mail_hook(None)
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    PlatformBase.metadata.drop_all(bind=platform_engine)


def _auth(client: TestClient, email: str, pw: str) -> dict[str, str]:
    r = client.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_developer_authorization_cannot_be_bypassed_or_self_granted(dev_ctx):
    client, _, _, ids, _ = dev_ctx
    h_admin = _auth(client, "owner@jk.com", "AdminPass123!")
    h_acct = _auth(client, "acct@jk.com", "AcctPass123!")

    protected_gets = [
        "/api/developer/overview",
        "/api/developer/businesses",
        f"/api/developer/businesses/{ids['biz_id']}",
        "/api/developer/users",
        "/api/developer/subscriptions",
        "/api/developer/system-health",
        "/api/developer/email-logs",
        "/api/developer/audit-logs",
        "/api/developer/support-sessions",
        "/api/developer/backups",
        "/api/developer/settings",
    ]
    for headers in (h_admin, h_acct):
        for ep in protected_gets:
            assert client.get(ep, headers=headers).status_code == 403, f"{ep} should deny non-developer"
        assert (
            client.post(
                f"/api/developer/users/{ids['admin_id']}/platform-admin",
                headers=headers,
                json={"grant": True, "notes": "Privilege escalation attempt"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                "/api/developer/settings",
                headers=headers,
                json={"registration_enabled": False},
            ).status_code
            == 403
        )


def test_developer_platform_operations_subscriptions_backups_emails_and_settings(dev_ctx):
    client, _, _, ids, _ = dev_ctx
    h_dev = _auth(client, "dev@jobills.in", "DevPass123!")
    h_admin = _auth(client, "owner@jk.com", "AdminPass123!")

    # Trigger a real Admin backup + OTP email log before inspecting Developer Console views
    assert client.post("/api/settings/data/backup", headers=h_admin, json={}).status_code == 200
    assert (
        client.post(
            "/api/auth/register/request-otp",
            json={"email": "prospect@biz.com", "full_name": "Prospect", "password": "Password123!"},
        ).status_code
        == 200
    )

    # 1. Overview & Businesses metadata + search
    ov = client.get("/api/developer/overview", headers=h_dev)
    assert ov.status_code == 200
    assert ov.json()["businesses"]["total"] == 1
    assert ov.json()["stored_backups"] == 1
    assert ov.json()["emails_24h"]["sent"] >= 1

    biz_list = client.get("/api/developer/businesses?search=JK&status=ACTIVE", headers=h_dev).json()
    assert biz_list["total"] == 1 and biz_list["items"][0]["plan_code"] == "FREE_LEGACY"
    detail = client.get(f"/api/developer/businesses/{ids['biz_id']}", headers=h_dev).json()
    assert detail["latest_backup"] is not None and len(detail["members"]) == 2

    # 2. Platform Admin grant & revoke (self-revoke blocked cleanly)
    assert (
        client.post(
            f"/api/developer/users/{ids['dev_id']}/platform-admin",
            headers=h_dev,
            json={"grant": False},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/developer/users/{ids['acct_id']}/platform-admin",
            headers=h_dev,
            json={"grant": True, "notes": "Temp SRE"},
        ).status_code
        == 200
    )
    # Disabling active PlatformAdmin directly is prevented until grant revoked
    assert client.post(f"/api/developer/users/{ids['acct_id']}/toggle-active", headers=h_dev).status_code == 400
    assert (
        client.post(
            f"/api/developer/users/{ids['acct_id']}/platform-admin",
            headers=h_dev,
            json={"grant": False, "notes": "Done"},
        ).status_code
        == 200
    )

    # 3. Subscriptions: create plan & assign TRIALING with history
    assert (
        client.post(
            "/api/developer/subscription-plans",
            headers=h_dev,
            json={"code": "PRO", "name": "Pro Plan", "price_inr_monthly": "999", "price_inr_yearly": "9990", "max_users": 5},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/developer/businesses/{ids['biz_id']}/subscription",
            headers=h_dev,
            json={"plan_code": "PRO", "status": "TRIALING", "trial_ends_at": "2027-01-31", "notes": "14d trial"},
        ).status_code
        == 200
    )
    subs = client.get("/api/developer/subscriptions?status=TRIALING", headers=h_dev).json()
    assert subs["total"] == 1 and subs["items"][0]["plan_code"] == "PRO"
    assert len(subs["history"]) >= 1

    # 4. System health, Backup read-only list, Email logs (no OTP/secrets leaked)
    sys_h = client.get("/api/developer/system-health", headers=h_dev).json()
    assert sys_h["app_db"]["connected"] is True and sys_h["platform_db"]["connected"] is True

    bkps = client.get("/api/developer/backups?search=JK", headers=h_dev).json()
    assert bkps["total"] == 1 and bkps["items"][0]["stored_snapshots"] == 1

    elogs = client.get("/api/developer/email-logs?event_type=OTP", headers=h_dev).json()
    assert elogs["total"] == 1 and elogs["items"][0]["recipient_email"] == "prospect@biz.com"

    # 5. Platform Settings: never expose actual secret values, pausing registrations blocks signup cleanly, audited
    from app.core.config import get_settings

    cfg = client.get("/api/developer/settings", headers=h_dev).json()
    assert get_settings().secret_key not in str(cfg)
    assert isinstance(cfg["env_status"]["secret_key_custom"], bool)
    assert cfg["env_status"]["database_configured"] is True
    assert (
        client.put(
            "/api/developer/settings",
            headers=h_dev,
            json={"registration_enabled": False, "maintenance_banner": "Scheduled checks"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/auth/register/request-otp",
            json={"email": "paused@biz.com", "full_name": "Paused", "password": "Password123!"},
        ).status_code
        == 403
    )

    audits = client.get("/api/developer/audit-logs?search=PLATFORM_SETTINGS_UPDATED", headers=h_dev).json()
    assert audits["total"] >= 1
