from decimal import Decimal
import os
from unittest.mock import MagicMock, patch

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-ai-advisor")

import pytest
from fastapi.testclient import TestClient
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
    SubscriptionPlan,
    SubscriptionStatus,
    User,
    UserRole,
)
from app.services.permissions import seed_permissions


@pytest.fixture()
def advisor_ctx():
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

        u1 = User(email="a@advisor.in", password_hash=hash_password("Pass123!"), full_name="Alpha Admin", role=UserRole.ADMIN, active=True, email_verified=True)
        u2 = User(email="b@advisor.in", password_hash=hash_password("Pass123!"), full_name="Beta Admin", role=UserRole.ADMIN, active=True, email_verified=True)
        db.add_all([u1, u2])
        db.flush()

        b1 = Business(owner_id=u1.id, name="Alpha Printing", address="Vijayawada", state="Andhra Pradesh", state_code="37", status=BusinessStatus.ACTIVE, active=True)
        b2 = Business(owner_id=u2.id, name="Beta Traders", address="Hyderabad", state="Telangana", state_code="36", status=BusinessStatus.ACTIVE, active=True)
        db.add_all([b1, b2])
        db.flush()
        u1.business_id = b1.id
        u2.business_id = b2.id

        db.add_all([
            BusinessSettings(business_id=b1.id, invoice_prefix="GST", voucher_prefix="GST", active_financial_year="26-27"),
            BusinessSettings(business_id=b2.id, invoice_prefix="OTH", voucher_prefix="OTH", active_financial_year="26-27"),
            BusinessSubscription(business_id=b1.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessSubscription(business_id=b2.id, plan_id=plan.id, status=SubscriptionStatus.LEGACY_EXEMPT),
            BusinessMembership(user_id=u1.id, business_id=b1.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
            BusinessMembership(user_id=u2.id, business_id=b2.id, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE),
        ])
        db.commit()
        ids = {"b1": b1.id, "b2": b2.id}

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
    try:
        yield client, ids
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_platform_db, None)
        Base.metadata.drop_all(bind=engine)
        PlatformBase.metadata.drop_all(bind=platform_engine)


def _auth(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _issue_item_invoice(client: TestClient, headers: dict[str, str], customer_id: int, items: list[dict], issue_date: str):
    dr = client.post(
        "/api/invoices",
        headers=headers,
        json={"customer_id": customer_id, "issue_date": issue_date, "items": items},
    )
    assert dr.status_code == 200, dr.text
    iss = client.post(f"/api/invoices/{dr.json()['id']}/issue", headers=headers)
    assert iss.status_code == 200, iss.text
    return iss.json()


def test_product_insights_pareto_slow_movers_and_isolation(advisor_ctx):
    client, ids = advisor_ctx
    h1 = _auth(client, "a@advisor.in", "Pass123!")
    h2 = _auth(client, "b@advisor.in", "Pass123!")

    # Catalog products for business 1 (one will have zero sales -> slow mover)
    client.post("/api/products", headers=h1, json={"name": "OPD Books", "hsn_code": "4820", "unit": "Nos", "default_rate": 100, "gst_rate": 0})
    client.post("/api/products", headers=h1, json={"name": "Patient Files", "hsn_code": "4820", "unit": "Nos", "default_rate": 50, "gst_rate": 0})
    client.post("/api/products", headers=h1, json={"name": "Old Register", "hsn_code": "4820", "unit": "Nos", "default_rate": 200, "gst_rate": 0})

    c1 = client.post("/api/customers", headers=h1, json={"company_name": "City Hospital", "billing_address": "Vja", "state": "Andhra Pradesh", "state_code": "37"}).json()["id"]
    c2 = client.post("/api/customers", headers=h2, json={"company_name": "Secret Buyer", "billing_address": "Hyd", "state": "Telangana", "state_code": "36"}).json()["id"]

    _issue_item_invoice(client, h1, c1, [
        {"description": "OPD Books", "quantity": 90, "rate": 100, "gst_rate": 0},
        {"description": "Patient Files", "quantity": 20, "rate": 50, "gst_rate": 0},
    ], "2026-06-10")
    _issue_item_invoice(client, h2, c2, [
        {"description": "Secret Product", "quantity": 5, "rate": 9999, "gst_rate": 0},
    ], "2026-06-12")

    res = client.get("/api/insights/products?financial_year=26-27", headers=h1)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["invoice_count"] == 1
    assert Decimal(data["total_revenue"]) == Decimal("10000.00")
    assert data["products"][0]["name"] == "OPD Books"
    assert data["products"][0]["revenue_share_pct"] == 90.0
    assert data["products"][0]["status"] == "TOP_DRIVER"
    assert data["pareto_top_count"] == 1
    assert [s["name"] for s in data["slow_movers"]] == ["Old Register"]
    assert data["bank_id"] == f"jobills-biz-{ids['b1']}"
    assert all(p["name"] != "Secret Product" for p in data["products"])

    # Fallback SQL advisor works cleanly without HINDSIGHT_API_KEY (don't hit live API in unit test)
    empty_settings = MagicMock()
    empty_settings.hindsight_api_key = ""
    empty_settings.hindsight_base_url = "https://api.hindsight.ai"
    with patch("app.services.hindsight_service.get_settings", return_value=empty_settings):
        ask = client.post("/api/insights/ask", headers=h1, json={"question": "Which products should I focus on?", "financial_year": "26-27"})
        assert ask.status_code == 200, ask.text
        assert ask.json()["engine"] == "sql_analytics"
        assert "OPD Books" in ask.json()["answer"]

        # Sync / remember clearly report unconfigured when key missing
        assert client.post("/api/insights/sync?financial_year=26-27", headers=h1).status_code == 400
        assert client.post("/api/insights/remember", headers=h1, json={"note": "Thin margin on OPD Books"}).status_code == 400


def test_hindsight_cloud_retain_and_reflect_mocked(advisor_ctx):
    client, ids = advisor_ctx
    h1 = _auth(client, "a@advisor.in", "Pass123!")
    c1 = client.post("/api/customers", headers=h1, json={"company_name": "Metro Clinic", "billing_address": "Vja", "state": "Andhra Pradesh", "state_code": "37"}).json()["id"]
    _issue_item_invoice(client, h1, c1, [{"description": "Lab Sheets", "quantity": 10, "rate": 500, "gst_rate": 0}], "2026-07-01")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"text": "Focus on Lab Sheets — your top seller at INR 5,000.", "based_on": ["snapshot"]}

    fake_settings = MagicMock()
    fake_settings.hindsight_api_key = "hs_test_key_123"
    fake_settings.hindsight_base_url = "https://api.hindsight.ai"

    with patch("app.services.hindsight_service.get_settings", return_value=fake_settings), patch(
        "app.services.hindsight_service.httpx.Client"
    ) as mock_client_cls:
        mock_http = mock_client_cls.return_value.__enter__.return_value
        mock_http.post.return_value = mock_resp

        sync = client.post("/api/insights/sync?financial_year=26-27", headers=h1)
        assert sync.status_code == 200, sync.text
        assert sync.json()["bank_id"] == f"jobills-biz-{ids['b1']}"
        retain_url = mock_http.post.call_args.args[0]
        assert f"/banks/jobills-biz-{ids['b1']}/memories" in retain_url

        ask = client.post("/api/insights/ask", headers=h1, json={"question": "What should I focus on?", "financial_year": "26-27"})
        assert ask.status_code == 200, ask.text
        assert ask.json()["engine"] == "hindsight"
        assert "Lab Sheets" in ask.json()["answer"]
        reflect_url = mock_http.post.call_args.args[0]
        assert f"/banks/jobills-biz-{ids['b1']}/reflect" in reflect_url
