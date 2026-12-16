from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.core.security import hash_password
from app.models import (
    Business,
    BusinessInvitation,
    BusinessMembership,
    Customer,
    InvitationStatus,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    MembershipRole,
    MembershipStatus,
    PaymentAllocation,
    PaymentMode,
    PaymentReceipt,
    PaymentStatus,
    Permission,
    PlatformAdmin,
    RolePermission,
    SettlementStatus,
    SubscriptionPlan,
    SubscriptionStatus,
    User,
    UserRole,
)
from app.services.permissions import (
    FIXED_ACCOUNTANT_PERMISSIONS_V1,
    V1_PERMISSIONS,
    has_permission,
    resolve_permissions,
    seed_permissions,
)


def _sqlite_session_with_fk():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return Session, engine


def test_v1_fixed_accountant_permission_evaluator():
    Session, engine = _sqlite_session_with_fk()
    try:
        with Session() as db:
            seed_permissions(db)
            db.commit()
            assert db.query(Permission).count() == len(V1_PERMISSIONS)
            assert db.query(RolePermission).filter_by(role=MembershipRole.ADMIN).count() == len(V1_PERMISSIONS)
            assert db.query(RolePermission).filter_by(role=MembershipRole.ACCOUNTANT).count() == len(
                FIXED_ACCOUNTANT_PERMISSIONS_V1
            )

            admin_m = BusinessMembership(
                business_id=1, user_id=1, role=MembershipRole.ADMIN, status=MembershipStatus.ACTIVE
            )
            acct_m = BusinessMembership(
                business_id=1, user_id=2, role=MembershipRole.ACCOUNTANT, status=MembershipStatus.ACTIVE
            )

            # Allowed operational accounting permissions for Accountant
            for allowed_key in (
                "dashboard.read",
                "invoices.read",
                "invoices.create",
                "customers.read",
                "customers.create",
                "customers.update",
                "products.read",
                "ledger.read",
                "payments.read",
                "payments.record",
                "reports.read",
            ):
                assert has_permission(acct_m, allowed_key) is True
                assert has_permission(admin_m, allowed_key) is True

            # Strictly denied Admin-only permissions for Accountant
            for denied_key in (
                "invoices.cancel",
                "payments.reverse",
                "products.manage",
                "opening_balance.manage",
                "adjustments.manage",
                "settings.manage",
                "team.manage",
                "audit_logs.read",
                "customers.delete",
            ):
                assert has_permission(acct_m, denied_key) is False
                assert has_permission(admin_m, denied_key) is True

            assert resolve_permissions(acct_m) == FIXED_ACCOUNTANT_PERMISSIONS_V1
    finally:
        engine.dispose()


def test_multi_business_membership_composite_fks_and_invitation_constraints():
    Session, engine = _sqlite_session_with_fk()
    try:
        with Session() as db:
            u_owner = User(
                email="multiowner@jobills.in",
                full_name="Multi Owner",
                password_hash=hash_password("Password123!"),
                role=UserRole.ADMIN,
            )
            u_acct = User(
                email="acct@jobills.in",
                full_name="Shared Accountant",
                password_hash=hash_password("Password123!"),
                role=UserRole.ACCOUNTANT,
            )
            u_dev = User(
                email="dev@jobills.in",
                full_name="Platform Dev",
                password_hash=hash_password("Password123!"),
                role=UserRole.DEVELOPER,
            )
            db.add_all([u_owner, u_acct, u_dev])
            db.flush()

            # Same user can own multiple businesses (unique constraint removed on owner_id)
            b1 = Business(
                owner_id=u_owner.id,
                name="JK Enterprises",
                address="Vijayawada",
                state="Andhra Pradesh",
                state_code="37",
            )
            b2 = Business(
                owner_id=u_owner.id,
                name="JK Logistics",
                address="Guntur",
                state="Andhra Pradesh",
                state_code="37",
            )
            db.add_all([b1, b2])
            db.flush()

            # Shared user is ADMIN in Business 2 and ACCOUNTANT in Business 1 cleanly
            m1 = BusinessMembership(business_id=b1.id, user_id=u_acct.id, role=MembershipRole.ACCOUNTANT)
            m2 = BusinessMembership(business_id=b2.id, user_id=u_acct.id, role=MembershipRole.ADMIN)
            pa = PlatformAdmin(user_id=u_dev.id, is_active=True, notes="Test seed")
            db.add_all([m1, m2, pa])
            db.commit()

            # Independent membership_token_version isolation
            m1.membership_token_version += 1
            m1.status = MembershipStatus.DEACTIVATED
            db.commit()
            db.refresh(m2)
            assert m2.status == MembershipStatus.ACTIVE
            assert m2.membership_token_version == 1

            # Composite FK stops allocating Business B's invoice under Business A's payment
            c1 = Customer(
                business_id=b1.id, company_name="Cust 1", billing_address="Addr", state="AP", state_code="37"
            )
            c2 = Customer(
                business_id=b2.id, company_name="Cust 2", billing_address="Addr", state="AP", state_code="37"
            )
            db.add_all([c1, c2])
            db.flush()

            inv_b2 = Invoice(
                business_id=b2.id,
                customer_id=c2.id,
                number="LOG/26-27/1",
                status=InvoiceStatus.ISSUED,
                customer_snapshot="{}",
                business_snapshot="{}",
                place_of_supply="AP",
                grand_total=Decimal("1000.00"),
            )
            pmt_b1 = PaymentReceipt(
                business_id=b1.id,
                customer_id=c1.id,
                receipt_date=datetime.now(timezone.utc).date(),
                financial_year="26-27",
                amount=Decimal("500.00"),
                payment_mode=PaymentMode.BANK_TRANSFER,
                account_name="Bank",
                voucher_type="GST/26-27",
                voucher_number="GST/26-27/P1",
                settlement_status=SettlementStatus.PARTIAL,
            )
            db.add_all([inv_b2, pmt_b1])
            db.flush()

            bad_alloc = PaymentAllocation(
                business_id=b1.id,
                payment_receipt_id=pmt_b1.id,
                invoice_id=inv_b2.id,
                allocated_amount=Decimal("500.00"),
            )
            db.add(bad_alloc)
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # Invitation CHECK constraint rejects ADMIN role on invitations
            bad_invite = BusinessInvitation(
                business_id=b1.id,
                email="newadmin@jobills.in",
                role=MembershipRole.ADMIN,
                token_hash="a" * 64,
                status=InvitationStatus.PENDING,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=24),
                invited_by_user_id=u_owner.id,
            )
            db.add(bad_invite)
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            # Duplicate PENDING invitation for same (business_id, lower(email)) rejected; REVOKED allows new PENDING
            inv1 = BusinessInvitation(
                business_id=b1.id,
                email="Clerk@Jobills.in",
                role=MembershipRole.ACCOUNTANT,
                token_hash="b" * 64,
                status=InvitationStatus.PENDING,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=24),
                invited_by_user_id=u_owner.id,
            )
            db.add(inv1)
            db.commit()

            inv_dup = BusinessInvitation(
                business_id=b1.id,
                email="clerk@jobills.in",
                role=MembershipRole.ACCOUNTANT,
                token_hash="c" * 64,
                status=InvitationStatus.PENDING,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=24),
                invited_by_user_id=u_owner.id,
            )
            db.add(inv_dup)
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            inv1.status = InvitationStatus.REVOKED
            db.commit()
            inv_re = BusinessInvitation(
                business_id=b1.id,
                email="clerk@jobills.in",
                role=MembershipRole.ACCOUNTANT,
                token_hash="d" * 64,
                status=InvitationStatus.PENDING,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=24),
                invited_by_user_id=u_owner.id,
            )
            db.add(inv_re)
            db.commit()
    finally:
        engine.dispose()
