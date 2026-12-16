import re
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.platform_db import PlatformBase, get_platform_db
from app.core.security import hash_password
from app.main import app
from app.models import (
    BusinessMembership,
    MembershipRole,
    MembershipStatus,
    PlatformAdmin,
    User,
    UserRole,
)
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


def _setup_biz_via_otp(client, email: str, name: str):
    assert (
        client.post(
            "/api/auth/register/request-otp",
            json={"email": email, "password": "Password123!", "full_name": f"Owner {name}"},
        ).status_code
        == 200
    )
    mail = [m for m in client._sent_emails if m["to"] == email][-1]
    otp = re.search(r"\b(\d{6})\b", mail["text"]).group(1)
    tok = client.post("/api/auth/register/verify-otp", json={"email": email, "otp": otp}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    res = client.post(
        "/api/business",
        headers=h,
        json={
            "name": name,
            "gstin": "37AVIPV0643F1ZF",
            "address": "Vijayawada",
            "state": "Andhra Pradesh",
            "state_code": "37",
            "invoice_prefix": "GST",
            "starting_invoice_number": 1,
        },
    )
    assert res.status_code == 200, res.text
    return res.json()["id"], {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_developer_support_mode_read_only_and_audit(test_ctx):
    client, TestingSessionLocal = test_ctx
    biz_id, h_admin = _setup_biz_via_otp(client, "bizowner@jk.com", "JK Enterprises")
    assert client.post(
        "/api/customers",
        headers=h_admin,
        json={"company_name": "Alpha Buyer", "billing_address": "MG Road", "state": "Andhra Pradesh", "state_code": "37"},
    ).status_code == 200

    # Register Developer user via OTP -> NOT auto-promoted
    dev_email = "dev.operator@jobills.in"
    assert client.post(
        "/api/auth/register/request-otp",
        json={"email": dev_email, "password": "DevPassword123!", "full_name": "Platform Dev"},
    ).status_code == 200
    mail = [m for m in client._sent_emails if m["to"] == dev_email][-1]
    otp = re.search(r"\b(\d{6})\b", mail["text"]).group(1)
    signup = client.post("/api/auth/register/verify-otp", json={"email": dev_email, "otp": otp}).json()
    assert signup["is_developer"] is False
    assert signup["role"] == "ADMIN"

    # Provision PlatformAdmin grant directly
    with TestingSessionLocal() as db:
        u = db.query(User).filter(func.lower(User.email) == dev_email).one()
        db.add(PlatformAdmin(user_id=u.id, is_active=True, notes="Phase 2 test"))
        db.commit()

    login_res = client.post("/api/auth/login", data={"username": dev_email, "password": "DevPassword123!"}).json()
    assert login_res["is_developer"] is True
    assert login_res["role"] == "DEVELOPER"
    assert login_res["context_type"] == "DEVELOPER"
    h_dev = {"Authorization": f"Bearer {login_res['access_token']}"}

    # Without SupportAccessSession, Developer CANNOT inspect tenant routes
    assert client.get("/api/customers", headers={**h_dev, "X-Business-Id": str(biz_id)}).status_code == 403

    # Grant explicit timed support session
    ss = client.post(
        "/api/developer/support-sessions",
        headers=h_dev,
        json={"business_id": biz_id, "reason": "Verify invoice sequence", "duration_minutes": 15},
    )
    assert ss.status_code == 200, ss.text
    ss_id = ss.json()["id"]

    # Read-only inspection succeeds & is audited
    assert client.get("/api/customers", headers={**h_dev, "X-Business-Id": str(biz_id)}).status_code == 200
    assert client.get("/api/invoices", headers={**h_dev, "X-Business-Id": str(biz_id)}).status_code == 200
    assert client.get("/api/settings/all", headers={**h_dev, "X-Business-Id": str(biz_id)}).status_code == 200

    # Mutations strictly blocked (403) in Support Mode
    assert (
        client.post(
            "/api/customers",
            headers={**h_dev, "X-Business-Id": str(biz_id)},
            json={"company_name": "Hack Cust", "billing_address": "X", "state": "AP", "state_code": "37"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            "/api/settings/appearance",
            headers={**h_dev, "X-Business-Id": str(biz_id)},
            json={"theme_mode": "dark"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/settings/feedback",
            headers={**h_dev, "X-Business-Id": str(biz_id)},
            json={"category": "Feature", "rating": 5, "subject": "Hi", "message": "Test"},
        ).status_code
        == 403
    )

    # Developer context creating own separate business must explicitly switch context to mutate it
    own_biz = client.post(
        "/api/business",
        headers=h_dev,
        json={
            "name": "Dev Test Biz",
            "address": "Hyderabad",
            "state": "Telangana",
            "state_code": "36",
            "invoice_prefix": "DEV",
            "starting_invoice_number": 1,
        },
    )
    assert own_biz.status_code == 200
    h_dev_biz = {"Authorization": f"Bearer {own_biz.json()['access_token']}"}
    # In BUSINESS context: can mutate own business, CANNOT access /api/developer/*
    assert (
        client.post(
            "/api/customers",
            headers=h_dev_biz,
            json={"company_name": "Own Test Buyer", "billing_address": "Road", "state": "TS", "state_code": "36"},
        ).status_code
        == 200
    )
    assert client.get("/api/developer/accounts", headers=h_dev_biz).status_code == 403

    # Revoking support session ends tenant read access immediately
    assert client.post(f"/api/developer/support-sessions/{ss_id}/revoke", headers=h_dev).status_code == 200
    assert client.get("/api/customers", headers={**h_dev, "X-Business-Id": str(biz_id)}).status_code == 403

    # Platform audit logs captured grant, reads, and revoke
    logs = client.get("/api/developer/accounts", headers=h_dev).json()["platform_audit_logs"]
    actions = {x["action"] for x in logs}
    assert {"SUPPORT_ACCESS_GRANTED", "SUPPORT_TENANT_ACCESS", "SUPPORT_ACCESS_REVOKED"}.issubset(actions)


def test_membership_session_isolation_and_business_suspension(test_ctx):
    client, TestingSessionLocal = test_ctx
    biz_a_id, h_admin_a = _setup_biz_via_otp(client, "admin_a@jk.com", "Business Alpha")
    biz_b_id, h_admin_b = _setup_biz_via_otp(client, "admin_b@jk.com", "Business Beta")

    # Same user belongs as ADMIN in Alpha (via membership) and ACCOUNTANT in Beta
    shared_email = "shared.member@jk.com"
    with TestingSessionLocal() as db:
        u = User(
            email=shared_email,
            full_name="Shared Member",
            password_hash=hash_password("SharedPass123!"),
            business_id=biz_a_id,
            role=UserRole.ADMIN,
            active=True,
            email_verified=True,
        )
        db.add(u)
        db.flush()
        shared_id = u.id
        db.add(BusinessMembership(business_id=biz_a_id, user_id=u.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE))
        db.add(BusinessMembership(business_id=biz_b_id, user_id=u.id, role=MembershipRole.ACCOUNTANT, status=MembershipStatus.ACTIVE))
        db.commit()

    login_a = client.post("/api/auth/login", data={"username": shared_email, "password": "SharedPass123!"}).json()
    assert login_a["select_workspace_required"] is True
    assert len(login_a["memberships"]) == 2
    h_tok_a = {"Authorization": f"Bearer {login_a['access_token']}"}
    assert client.get("/api/settings/all", headers=h_tok_a).status_code == 200

    # Switch to Business Beta -> role becomes ACCOUNTANT; settings blocked, dashboard allowed
    sw_b = client.post(
        "/api/auth/switch-context",
        headers=h_tok_a,
        json={"context_type": "BUSINESS", "business_id": biz_b_id},
    )
    assert sw_b.status_code == 200
    assert sw_b.json()["role"] == "ACCOUNTANT"
    h_tok_b = {"Authorization": f"Bearer {sw_b.json()['access_token']}"}
    assert client.get("/api/dashboard", headers=h_tok_b).status_code == 200
    assert client.get("/api/settings/all", headers=h_tok_b).status_code == 403

    # Deactivating shared user ONLY inside Business Beta revokes Business Beta session immediately
    # WITHOUT breaking their active Business Alpha session!
    assert client.put(f"/api/users/{shared_id}", headers=h_admin_b, json={"active": False}).status_code == 200
    assert client.get("/api/dashboard", headers=h_tok_b).status_code == 401
    assert client.get("/api/dashboard", headers=h_tok_a).status_code == 200
    assert client.get("/api/settings/all", headers=h_tok_a).status_code == 200

    # Developer suspending Business Alpha blocks all endpoints & login for Alpha
    with TestingSessionLocal() as db:
        dev = User(
            email="sysdev@jobills.in",
            full_name="Sys Dev",
            password_hash=hash_password("SysDevPass123!"),
            role=UserRole.DEVELOPER,
            active=True,
            email_verified=True,
        )
        db.add(dev)
        db.flush()
        db.add(PlatformAdmin(user_id=dev.id, is_active=True))
        db.commit()
    dev_tok = client.post("/api/auth/login", data={"username": "sysdev@jobills.in", "password": "SysDevPass123!"}).json()["access_token"]
    h_dev = {"Authorization": f"Bearer {dev_tok}"}

    assert (
        client.post(
            f"/api/developer/businesses/{biz_a_id}/status",
            headers=h_dev,
            json={"status": "SUSPENDED", "reason": "Overdue review"},
        ).status_code
        == 200
    )
    assert client.get("/api/dashboard", headers=h_admin_a).status_code in (401, 403)
    assert client.get("/api/dashboard", headers=h_tok_a).status_code in (401, 403)
    assert client.post("/api/auth/login", data={"username": "admin_a@jk.com", "password": "Password123!"}).status_code == 403

    # Reactivating Business Alpha restores access
    assert (
        client.post(
            f"/api/developer/businesses/{biz_a_id}/status",
            headers=h_dev,
            json={"status": "ACTIVE"},
        ).status_code
        == 200
    )
    relogin = client.post("/api/auth/login", data={"username": "admin_a@jk.com", "password": "Password123!"})
    assert relogin.status_code == 200
    assert client.get("/api/dashboard", headers={"Authorization": f"Bearer {relogin.json()['access_token']}"}).status_code == 200

    # Logout revokes current JWT session server-side immediately
    assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {relogin.json()['access_token']}"}).status_code == 200
    assert client.get("/api/dashboard", headers={"Authorization": f"Bearer {relogin.json()['access_token']}"}).status_code == 401
