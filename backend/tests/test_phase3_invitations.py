from datetime import datetime, timedelta, timezone
import hashlib
import re
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.platform_db import PlatformBase, get_platform_db
from app.main import app
from app.models import AuditLog, BusinessInvitation, EmailDeliveryLog, InvitationStatus
from app.services import google_auth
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


def _setup_biz(client: TestClient, email: str, name: str):
    assert client.post("/api/auth/register/request-otp", json={"email": email, "password": "Password123!", "full_name": name}).status_code == 200
    mail = [m for m in client._sent_emails if m["to"] == email][-1]
    otp = re.search(r"\b(\d{6})\b", mail["text"]).group(1)
    tok = client.post("/api/auth/register/verify-otp", json={"email": email, "otp": otp}).json()["access_token"]
    biz = client.post(
        "/api/business",
        headers={"Authorization": f"Bearer {tok}"},
        json={"name": name, "address": "MG Road", "state": "Andhra Pradesh", "state_code": "37", "invoice_prefix": "GST", "starting_invoice_number": 1},
    ).json()
    return biz["id"], {"Authorization": f"Bearer {biz['access_token']}"}


def _extract_invite_token(mail_text: str) -> str:
    m = re.search(r"token=([^\s]+)", mail_text)
    assert m, f"Invite token missing in email: {mail_text}"
    return m.group(1)


def test_accountant_invitation_security_lifecycle_and_email_failure(test_ctx):
    client, TestingSessionLocal = test_ctx
    biz_id, h_admin = _setup_biz(client, "owner@jk.com", "JK Enterprises")

    # 1. Create invitation -> returns metadata without token, hashes in DB, never logs raw token
    inv_res = client.post("/api/team/invitations", headers=h_admin, json={"email": "clerk@jk.com"})
    assert inv_res.status_code == 200, inv_res.text
    inv_data = inv_res.json()
    assert inv_data["status"] == "PENDING"
    assert inv_data["role"] == "ACCOUNTANT"
    assert "token" not in inv_data and "token_hash" not in inv_data

    raw_tok_1 = _extract_invite_token(client._sent_emails[-1]["text"])
    with TestingSessionLocal() as db:
        row = db.get(BusinessInvitation, inv_data["id"])
        assert row is not None
        assert row.token_hash != raw_tok_1
        assert row.token_hash == hashlib.sha256(raw_tok_1.encode()).hexdigest()
        audits = db.query(AuditLog).filter_by(business_id=biz_id).all()
        assert all(raw_tok_1 not in a.details and raw_tok_1 not in (a.new_values or "") for a in audits)

    # 2. Duplicate pending invitation rejected
    assert client.post("/api/team/invitations", headers=h_admin, json={"email": "clerk@jk.com"}).status_code == 409

    # 3. Resend rotates token & invalidates old token
    resend_res = client.post(f"/api/team/invitations/{inv_data['id']}/resend", headers=h_admin)
    assert resend_res.status_code == 200
    assert resend_res.json()["resent_count"] == 1
    raw_tok_2 = _extract_invite_token(client._sent_emails[-1]["text"])
    assert raw_tok_2 != raw_tok_1
    assert client.get(f"/api/invitations/validate?token={raw_tok_1}").status_code == 404
    val2 = client.get(f"/api/invitations/validate?token={raw_tok_2}")
    assert val2.status_code == 200
    assert val2.json()["existing_user"] is False

    # 4. Accept creates ACCOUNTANT user & single-use invalidates token
    acc = client.post(
        "/api/invitations/accept",
        json={"token": raw_tok_2, "full_name": "Clerk One", "password": "ClerkPass123!"},
    )
    assert acc.status_code == 200, acc.text
    assert acc.json()["role"] == "ACCOUNTANT"
    h_acct = {"Authorization": f"Bearer {acc.json()['access_token']}"}
    assert client.get("/api/invitations/validate?token=" + raw_tok_2).status_code == 409
    assert client.post("/api/invitations/accept", json={"token": raw_tok_2, "password": "ClerkPass123!"}).status_code == 409

    # Accountant blocked from team/settings endpoints
    assert client.post("/api/team/invitations", headers=h_acct, json={"email": "other@jk.com"}).status_code == 403
    assert client.get("/api/settings/all", headers=h_acct).status_code == 403

    # 5. Revoke pending invitation + forbid resending revoked
    inv_rev = client.post("/api/team/invitations", headers=h_admin, json={"email": "revoked@jk.com"}).json()
    tok_rev = _extract_invite_token(client._sent_emails[-1]["text"])
    assert client.post(f"/api/team/invitations/{inv_rev['id']}/revoke", headers=h_admin).json()["status"] == "REVOKED"
    assert client.get(f"/api/invitations/validate?token={tok_rev}").status_code == 410
    assert client.post(f"/api/team/invitations/{inv_rev['id']}/resend", headers=h_admin).status_code == 409

    # 6. Expired invitation check (24h TTL)
    inv_exp = client.post("/api/team/invitations", headers=h_admin, json={"email": "expired@jk.com"}).json()
    tok_exp = _extract_invite_token(client._sent_emails[-1]["text"])
    with TestingSessionLocal() as db:
        row_exp = db.get(BusinessInvitation, inv_exp["id"])
        row_exp.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
        db.commit()
    assert client.get(f"/api/invitations/validate?token={tok_exp}").status_code == 410
    assert any(x["id"] == inv_exp["id"] and x["status"] == "EXPIRED" for x in client.get("/api/team/invitations", headers=h_admin).json())

    # 7. Email delivery failure must NOT leave invitation PENDING
    def _fail_mail(*_args, **_kwargs):
        raise RuntimeError("SMTP down")

    set_test_mail_hook(_fail_mail)
    with pytest.raises(RuntimeError):
        client.post("/api/team/invitations", headers=h_admin, json={"email": "failmail@jk.com"})
    set_test_mail_hook(lambda to, subj, html, txt: client._sent_emails.append({"to": to, "subject": subj, "html": html, "text": txt}))
    fail_rows = [x for x in client.get("/api/team/invitations", headers=h_admin).json() if x["email"] == "failmail@jk.com"]
    assert len(fail_rows) == 1 and fail_rows[0]["status"] == "SEND_FAILED"
    with client._platform_db_factory() as pdb:
        assert pdb.query(EmailDeliveryLog).filter_by(recipient_email="failmail@jk.com", status="FAILED").count() == 1


def test_existing_user_auth_proof_google_match_and_member_activity(test_ctx, monkeypatch):
    client, _ = test_ctx
    biz_a_id, h_a = _setup_biz(client, "owner_a@jk.com", "Alpha Biz")
    biz_b_id, h_b = _setup_biz(client, "owner_b@jk.com", "Beta Biz")

    # Owner of Alpha is invited as Accountant into Beta -> existing_user == True
    assert client.post("/api/team/invitations", headers=h_b, json={"email": "owner_a@jk.com"}).status_code == 200
    raw_tok = _extract_invite_token(client._sent_emails[-1]["text"])
    val = client.get(f"/api/invitations/validate?token={raw_tok}").json()
    assert val["existing_user"] is True

    # Wrong/missing password cannot accept or reset existing user password
    assert client.post("/api/invitations/accept", json={"token": raw_tok, "password": "WrongNewPassword99!"}).status_code == 401
    assert client.post("/api/invitations/accept", json={"token": raw_tok}).status_code == 401

    # Accepting with existing password links Accountant membership in Beta cleanly
    acc = client.post("/api/invitations/accept", json={"token": raw_tok, "password": "Password123!"})
    assert acc.status_code == 200
    h_a_in_b = {"Authorization": f"Bearer {acc.json()['access_token']}"}
    assert acc.json()["role"] == "ACCOUNTANT"

    # Perform operational action in Beta (create customer) then inspect member activity
    assert (
        client.post(
            "/api/customers",
            headers=h_a_in_b,
            json={"company_name": "Beta Client", "billing_address": "Road", "state": "AP", "state_code": "37"},
        ).status_code
        == 200
    )
    members_b = client.get("/api/team/members", headers=h_b).json()
    acct_member = next(m for m in members_b if m["email"] == "owner_a@jk.com")
    assert acct_member["role"] == "ACCOUNTANT"

    # Deactivating membership in Beta revokes Beta session, preserves Alpha session & activity!
    assert client.post(f"/api/team/members/{acct_member['membership_id']}/deactivate", headers=h_b).status_code == 200
    assert client.get("/api/dashboard", headers=h_a_in_b).status_code == 401
    assert client.get("/api/dashboard", headers=h_a).status_code == 200
    act = client.get(f"/api/team/members/{acct_member['membership_id']}/activity", headers=h_b).json()
    assert any("INVITATION_ACCEPTED" in ev["action"] for ev in act["audit_events"])

    # Reactivate & Remove preserve history cleanly
    assert client.post(f"/api/team/members/{acct_member['membership_id']}/reactivate", headers=h_b).status_code == 200
    assert client.delete(f"/api/team/members/{acct_member['membership_id']}", headers=h_b).status_code == 200
    assert any(c["company_name"] == "Beta Client" for c in client.get("/api/customers", headers=h_b).json())

    # Google Sign-In acceptance enforces email match
    assert client.post("/api/team/invitations", headers=h_b, json={"email": "gclerk@jk.com"}).status_code == 200
    g_tok = _extract_invite_token(client._sent_emails[-1]["text"])
    monkeypatch.setattr(
        "app.services.invitations.verify_google_id_token",
        lambda tok: {"email": "attacker@gmail.com" if tok.startswith("bad") else "gclerk@jk.com", "full_name": "G Clerk", "google_sub": "sub123"},
    )
    assert client.post("/api/invitations/accept", json={"token": g_tok, "id_token": "bad_google_id_token"}).status_code == 403
    g_acc = client.post("/api/invitations/accept", json={"token": g_tok, "id_token": "good_google_id_token"})
    assert g_acc.status_code == 200 and g_acc.json()["role"] == "ACCOUNTANT"

    # Removed Accountant from Beta cannot log in directly or hijack onboarding via /api/business,
    # yet can still accept a NEW invite from Alpha cleanly!
    assert client.post("/api/team/invitations", headers=h_b, json={"email": "solo.acct@jk.com"}).status_code == 200
    solo_tok = _extract_invite_token(client._sent_emails[-1]["text"])
    solo_acc = client.post("/api/invitations/accept", json={"token": solo_tok, "full_name": "Solo Acct", "password": "Password123!"})
    assert solo_acc.status_code == 200
    h_solo = {"Authorization": f"Bearer {solo_acc.json()['access_token']}"}
    # Accountant cannot create a new business or delete the business itself
    assert client.post(
        "/api/business",
        headers=h_solo,
        json={"name": "Rogue Biz", "address": "X", "state": "AP", "state_code": "37", "invoice_prefix": "RG", "starting_invoice_number": 1},
    ).status_code == 409

    solo_member = next(m for m in client.get("/api/team/members", headers=h_b).json() if m["email"] == "solo.acct@jk.com")
    assert client.delete(f"/api/team/members/{solo_member['membership_id']}", headers=h_b).status_code == 200
    assert client.post("/api/auth/login", data={"username": "solo.acct@jk.com", "password": "Password123!"}).status_code == 403
    assert client.post("/api/team/invitations", headers=h_a, json={"email": "solo.acct@jk.com"}).status_code == 200
    alpha_tok = _extract_invite_token(client._sent_emails[-1]["text"])
    solo_reaccept = client.post("/api/invitations/accept", json={"token": alpha_tok, "password": "Password123!"})
    assert solo_reaccept.status_code == 200 and solo_reaccept.json()["business_id"] == biz_a_id

    # Accountant deleting their own user account must NEVER archive Business Alpha
    assert client.post(
        "/api/auth/delete-account",
        headers={"Authorization": f"Bearer {solo_reaccept.json()['access_token']}"},
        json={"confirmation_text": "DELETE MY ACCOUNT", "password": "Password123!"},
    ).status_code == 200
    assert client.get("/api/dashboard", headers=h_a).status_code == 200
