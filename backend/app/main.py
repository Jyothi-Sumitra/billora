from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import secrets
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from app.api.deps import current_business, current_user, require_roles
from app.core.config import get_settings
from app.core.database import Base, engine, get_db
from app.core.platform_db import get_platform_db, init_platform_schema
from app.core.security import (
    check_login_rate_limit,
    clear_failed_logins,
    create_access_token,
    hash_password,
    record_failed_login,
    verify_password,
)
from app.models import (
    AuditLog,
    Business,
    BusinessBackup,
    BusinessSettings,
    Customer,
    CustomerTransaction,
    EmailOtp,
    FeedbackEntry,
    FinancialAdjustment,
    Invoice,
    InvoiceStatus,
    InvoiceTemplate,
    LoginEvent,
    LoginSecurityState,
    OpeningBalance,
    PasswordResetToken,
    PaymentAllocation,
    PaymentReceipt,
    PaymentStatus,
    PlatformRegisteredBusiness,
    PlatformRegisteredUser,
    Product,
    User,
    UserRole,
    VoucherSeries,
    VoucherSeriesKind,
)
from app.pdf.invoice import render_invoice, render_sample_invoice
from app.pdf.statement import render_statement_csv, render_statement_pdf
from app.schemas import (
    BackupRequestIn,
    BusinessIn,
    ChangePasswordIn,
    CustomerIn,
    CustomerOut,
    DeleteAccountIn,
    FeedbackIn,
    FinancialAdjustmentIn,
    GoogleLoginIn,
    InvoiceCancelIn,
    InvoiceIn,
    OpeningBalanceIn,
    OpeningBalanceOut,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    PaymentIn,
    PaymentPreviewIn,
    PaymentReceiptOut,
    PaymentReverseIn,
    PaymentUpdateIn,
    ProductIn,
    ProductOut,
    RegisterIn,
    RegisterOtpVerifyIn,
    SettingsFinancialYearIn,
    SettingsInvoiceIn,
    SettingsNotificationsIn,
    SettingsPaymentIn,
    SettingsProfileIn,
    SettingsSecurityIn,
    SettingsTaxIn,
    ThemePreferenceIn,
    TokenOut,
    UserCreateIn,
    UserOut,
    UserResetPasswordIn,
    UserUpdateIn,
    VoucherSeriesIn,
    VoucherSeriesOut,
)
from app.services.audit import log_audit, parse_closed_fys, record_login_event
from app.services.data_mgmt import (
    export_business_backup,
    export_customers_csv,
    export_invoices_csv,
    export_payments_csv,
    import_customers_csv,
    import_products_csv,
    list_business_backups,
    restore_business_backup,
    verify_invoice_and_data_integrity,
)
from app.services.google_auth import verify_google_id_token
from app.services.mailer import (
    is_email_configured,
    send_account_locked_email,
    send_email_best_effort,
    send_failed_attempts_warning_email,
    send_password_reset_email,
    send_registration_otp_email,
)
from app.services.financial_year import available_financial_years, date_to_fy_short
from app.services.dashboard import get_dashboard_data
from app.services.gst import money
from app.services.invoices import cancel_invoice, create_draft, issue
from app.services.ledger import (
    balance_label,
    get_customer_balance,
    get_customer_ledger,
    get_outstanding_balances_report,
    record_adjustment,
    record_opening_balance,
)
from app.services.payments import (
    get_outstanding_invoices,
    preview_payment_classification,
    record_payment,
    reverse_payment,
    update_payment,
)
from app.services.vouchers import configure_voucher_series

def _ensure_postgres_user_columns() -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("DO $$ BEGIN CREATE TYPE userrole AS ENUM ('DEVELOPER', 'ADMIN', 'ACCOUNTANT'); EXCEPTION WHEN duplicate_object THEN null; END $$;"))
        conn.execute(text("ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'DEVELOPER'"))
    stmts = [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS business_id INTEGER REFERENCES businesses(id);",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS role userrole NOT NULL DEFAULT 'ADMIN';",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS created_by INTEGER REFERENCES users(id);",
        "CREATE INDEX IF NOT EXISTS ix_users_business_id ON users (business_id);",
        "ALTER TABLE invoice_templates ADD COLUMN IF NOT EXISTS template_bytes BYTEA;",
        "UPDATE users u SET business_id = b.id FROM businesses b WHERE b.owner_id = u.id AND u.business_id IS NULL;",
        "UPDATE users SET role = 'ADMIN' WHERE role::text = 'OWNER';",
        "UPDATE users SET role = 'ACCOUNTANT' WHERE role::text IN ('STAFF', 'VIEWER');",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS website VARCHAR(255);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS registration_details TEXT;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS business_type VARCHAR(80) DEFAULT 'Manufacturing';",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS city VARCHAR(100);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS pincode VARCHAR(10);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS logo_bytes BYTEA;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS logo_mime VARCHAR(80);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS signature_bytes BYTEA;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS signature_mime VARCHAR(80);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS account_holder_name VARCHAR(150);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS manual_numbering BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS fy_numbering BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_notes TEXT;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_payment_terms VARCHAR(150);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_due_days INTEGER NOT NULL DEFAULT 30;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS invoice_footer TEXT;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS pdf_page_size VARCHAR(20) NOT NULL DEFAULT 'A4';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS pdf_filename_format VARCHAR(120) NOT NULL DEFAULT '{number}';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS invoice_layout VARCHAR(40) NOT NULL DEFAULT 'standard';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_dc_fields BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_transport_fields BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_bank_details BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_signature BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS gst_registration_type VARCHAR(40) NOT NULL DEFAULT 'REGULAR';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_gst_rate NUMERIC(5,2) NOT NULL DEFAULT 18.00;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_hsn_code VARCHAR(20);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS tax_inclusive_pricing BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS reverse_charge_applicable BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS rounding_mode VARCHAR(30) NOT NULL DEFAULT 'ROUND_HALF_UP';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS gst_invoice_format VARCHAR(40) NOT NULL DEFAULT 'TAX_INVOICE';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS upi_id VARCHAR(120);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS upi_name VARCHAR(120);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS cash_account_name VARCHAR(150) NOT NULL DEFAULT 'Cash in Hand';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS cheque_favouring VARCHAR(150);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS supported_payment_modes VARCHAR(200) NOT NULL DEFAULT 'CASH,BANK_TRANSFER,UPI,CHEQUE,OTHER';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_payment_mode VARCHAR(30) NOT NULL DEFAULT 'BANK_TRANSFER';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS payment_receipt_format VARCHAR(40) NOT NULL DEFAULT 'STANDARD';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS require_payment_reference BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS payment_narration_template VARCHAR(255);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS allow_customer_advance BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS auto_allocate_fifo BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS fy_start_month INTEGER NOT NULL DEFAULT 4;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS fy_start_day INTEGER NOT NULL DEFAULT 1;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS date_format VARCHAR(20) NOT NULL DEFAULT 'DD-MM-YYYY';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS number_format VARCHAR(20) NOT NULL DEFAULT 'INDIAN';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS decimal_precision INTEGER NOT NULL DEFAULT 2;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS locked_until_date DATE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS closed_financial_years TEXT;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_invoice_created BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_payment_received BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_overdue_invoices BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_outstanding_balance BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_payment_reminders BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_backup_completion BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_security_alerts BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS email_provider VARCHAR(60);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS email_sender VARCHAR(255);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS email_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS whatsapp_provider VARCHAR(60);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS whatsapp_number VARCHAR(30);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS whatsapp_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS theme_mode VARCHAR(20) NOT NULL DEFAULT 'light';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS accent_color VARCHAR(20) NOT NULL DEFAULT '#175ea8';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS sidebar_collapsed BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS language VARCHAR(10) NOT NULL DEFAULT 'en';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS currency_display VARCHAR(10) NOT NULL DEFAULT '₹';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_dashboard_period VARCHAR(20) NOT NULL DEFAULT 'fy';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS table_density VARCHAR(20) NOT NULL DEFAULT 'comfortable';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_landing_page VARCHAR(40) NOT NULL DEFAULT '/dashboard';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS invoice_preview_zoom INTEGER NOT NULL DEFAULT 100;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS session_timeout_minutes INTEGER NOT NULL DEFAULT 480;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS two_factor_ready BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS recovery_email VARCHAR(255);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS auto_backup_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS last_backup_at TIMESTAMP;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS auth_provider VARCHAR(30) NOT NULL DEFAULT 'email';",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS google_sub VARCHAR(120);",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;",
        "CREATE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;",
    ]
    with engine.begin() as conn:
        for sql in stmts:
            conn.execute(text(sql))


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sync_platform_user(platform_db: Session, u: User) -> None:
    rec = platform_db.query(PlatformRegisteredUser).filter_by(app_user_id=u.id).first()
    if not rec:
        rec = PlatformRegisteredUser(app_user_id=u.id, email=u.email, full_name=u.full_name)
        platform_db.add(rec)
    rec.email = u.email
    rec.full_name = u.full_name
    rec.auth_provider = u.auth_provider or "email"
    rec.email_verified = bool(u.email_verified)
    rec.business_id = u.business_id
    rec.role = u.role.value if hasattr(u.role, "value") else str(u.role)
    rec.active = bool(u.active)
    rec.deleted_at = u.deleted_at
    rec.last_login_at = u.last_login_at
    platform_db.commit()


def _sync_platform_business(platform_db: Session, b: Business, owner_email: str) -> None:
    rec = platform_db.query(PlatformRegisteredBusiness).filter_by(app_business_id=b.id).first()
    if not rec:
        rec = PlatformRegisteredBusiness(
            app_business_id=b.id,
            owner_user_id=b.owner_id,
            owner_email=owner_email,
            name=b.name,
            state=b.state,
            state_code=b.state_code,
        )
        platform_db.add(rec)
    rec.owner_email = owner_email
    rec.name = b.name
    rec.gstin = b.gstin
    rec.business_type = b.business_type
    rec.state = b.state
    rec.state_code = b.state_code
    rec.active = bool(b.active)
    rec.deleted_at = b.deleted_at
    platform_db.commit()


def _resolve_frontend_origin(request: Request) -> str:
    cfg = get_settings().frontend_url.strip().rstrip("/")
    if cfg:
        return cfg
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin:
        return origin
    return str(request.base_url).rstrip("/")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        Base.metadata.create_all(bind=engine)
        _ensure_postgres_user_columns()
        init_platform_schema()
        with next(get_db()) as app_db, next(get_platform_db()) as plat_db:
            for u in app_db.query(User).all():
                _sync_platform_user(plat_db, u)
            for b in app_db.query(Business).all():
                owner = app_db.get(User, b.owner_id)
                _sync_platform_business(plat_db, b, owner.email if owner else "")
    except Exception:
        pass
    yield


app = FastAPI(title="Jobills API", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/auth/providers")
def auth_providers():
    s = get_settings()
    return {
        "google_enabled": bool(s.google_client_id),
        "google_client_id": s.google_client_id or None,
        "email_configured": is_email_configured(),
        "support_email": s.support_email,
    }


@app.post("/api/auth/register/request-otp")
def request_register_otp(
    data: RegisterIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    email = data.email.lower().strip()
    existing = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    if existing:
        raise HTTPException(409, "Email already registered")

    now = _utc_now_naive()
    platform_db.query(EmailOtp).filter(
        EmailOtp.email == email,
        EmailOtp.consumed_at.is_(None),
    ).update({"consumed_at": now})

    otp = f"{secrets.randbelow(1_000_000):06d}"
    otp_hash = hashlib.sha256(otp.encode("utf-8")).hexdigest()
    rec = EmailOtp(
        email=email,
        full_name=data.full_name.strip(),
        password_hash=hash_password(data.password),
        otp_hash=otp_hash,
        attempts=0,
        max_attempts=5,
        expires_at=now + timedelta(minutes=10),
    )
    platform_db.add(rec)
    platform_db.commit()

    try:
        send_registration_otp_email(email, data.full_name.strip(), otp)
    except Exception:
        platform_db.delete(rec)
        platform_db.commit()
        raise

    return {"otp_sent": True, "email": email, "expires_minutes": 10}


@app.post("/api/auth/register/verify-otp")
def verify_register_otp(
    data: RegisterOtpVerifyIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    email = data.email.lower().strip()
    existing = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    if existing:
        raise HTTPException(409, "Email already registered")

    now = _utc_now_naive()
    rec = (
        platform_db.query(EmailOtp)
        .filter(EmailOtp.email == email, EmailOtp.consumed_at.is_(None))
        .order_by(EmailOtp.id.desc())
        .first()
    )
    if not rec:
        raise HTTPException(400, "No active OTP verification found. Please request a new code.")
    if now > rec.expires_at:
        raise HTTPException(400, "Verification OTP has expired. Please request a new code.")
    if rec.attempts >= rec.max_attempts:
        raise HTTPException(429, "Too many incorrect OTP attempts. Please request a new code.")

    cand_hash = hashlib.sha256(data.otp.strip().encode("utf-8")).hexdigest()
    if not secrets.compare_digest(cand_hash, rec.otp_hash):
        rec.attempts += 1
        platform_db.commit()
        raise HTTPException(400, f"Incorrect verification code ({rec.max_attempts - rec.attempts} attempts left).")

    rec.consumed_at = now
    assigned_role = UserRole.DEVELOPER if email in get_settings().developer_email_set else UserRole.ADMIN
    u = User(
        email=email,
        full_name=rec.full_name,
        password_hash=rec.password_hash,
        role=assigned_role,
        active=True,
        auth_provider="email",
        email_verified=True,
        token_version=1,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    platform_db.commit()
    _sync_platform_user(platform_db, u)

    token = create_access_token(str(u.id), u.token_version, u.role.value)
    needs_setup = False if u.role == UserRole.DEVELOPER else True
    return {"access_token": token, "token_type": "bearer", "role": u.role.value, "needs_business_setup": needs_setup}


@app.post("/api/auth/google")
def google_login(
    request: Request,
    data: GoogleLoginIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    info = verify_google_id_token(data.id_token)
    email = info["email"]
    client_ip = request.client.host if request.client else "unknown"
    ua = request.headers.get("user-agent")

    u = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    if u:
        if not u.active:
            record_login_event(db, email, False, user=u, ip_address=client_ip, user_agent=ua, failure_reason="Account disabled")
            raise HTTPException(403, "User account has been deactivated.")
        if email in get_settings().developer_email_set and u.role != UserRole.DEVELOPER:
            u.role = UserRole.DEVELOPER
        if not u.google_sub:
            u.google_sub = info["google_sub"]
        u.email_verified = True
        u.last_login_at = datetime.now(timezone.utc)
        db.commit()
    else:
        assigned_role = UserRole.DEVELOPER if email in get_settings().developer_email_set else UserRole.ADMIN
        u = User(
            email=email,
            full_name=info["full_name"],
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role=assigned_role,
            active=True,
            auth_provider="google",
            email_verified=True,
            google_sub=info["google_sub"],
            token_version=1,
            last_login_at=datetime.now(timezone.utc),
        )
        db.add(u)
        db.commit()
        db.refresh(u)

    record_login_event(db, email, True, user=u, ip_address=client_ip, user_agent=ua)
    _sync_platform_user(platform_db, u)
    has_biz = bool(u.business_id or db.query(Business).filter_by(owner_id=u.id).first())
    if u.role == UserRole.DEVELOPER:
        has_biz = True
    token = create_access_token(str(u.id), u.token_version, u.role.value)
    return {"access_token": token, "token_type": "bearer", "role": u.role.value, "needs_business_setup": not has_biz}


@app.post("/api/auth/login")
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    email = form.username.lower().strip()
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{email}"
    now = _utc_now_naive()

    sec_state = platform_db.get(LoginSecurityState, email)
    if sec_state and sec_state.locked_until:
        if now < sec_state.locked_until:
            remaining_mins = max(1, int((sec_state.locked_until - now).total_seconds() // 60) + 1)
            raise HTTPException(
                429,
                f"Account access blocked for security after repeated failed attempts. Try again in {remaining_mins} minute(s).",
            )
        sec_state.consecutive_failures = 0
        sec_state.locked_until = None
        sec_state.alert_5_sent_at = None
        sec_state.lock_email_sent_at = None
        platform_db.commit()

    check_login_rate_limit(rate_key)

    u = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    ua = request.headers.get("user-agent")
    if not u or not verify_password(form.password, u.password_hash):
        record_failed_login(rate_key)
        record_login_event(db, email, False, user=u, ip_address=client_ip, user_agent=ua, failure_reason="Invalid credentials")

        if u and u.active:
            if not sec_state:
                sec_state = LoginSecurityState(email=email, consecutive_failures=0)
                platform_db.add(sec_state)
            sec_state.consecutive_failures += 1
            if sec_state.consecutive_failures == 5:
                send_failed_attempts_warning_email(u.email, 5, client_ip)
                sec_state.alert_5_sent_at = now
            elif sec_state.consecutive_failures > 10:
                sec_state.locked_until = now + timedelta(hours=1)
                send_account_locked_email(u.email, sec_state.consecutive_failures, client_ip)
                sec_state.lock_email_sent_at = now
                platform_db.commit()
                raise HTTPException(
                    429,
                    "Access blocked for 1 hour due to more than 10 failed login attempts. An alert email has been sent.",
                )
            platform_db.commit()

        raise HTTPException(401, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"})

    if not u.active:
        record_login_event(db, email, False, user=u, ip_address=client_ip, user_agent=ua, failure_reason="Account disabled")
        raise HTTPException(403, "User account has been deactivated or deleted.")

    clear_failed_logins(rate_key)
    if sec_state:
        sec_state.consecutive_failures = 0
        sec_state.locked_until = None
        sec_state.alert_5_sent_at = None
        sec_state.lock_email_sent_at = None
        platform_db.commit()

    if email in get_settings().developer_email_set and u.role != UserRole.DEVELOPER:
        u.role = UserRole.DEVELOPER
    u.last_login_at = datetime.now(timezone.utc)
    db.commit()
    record_login_event(db, email, True, user=u, ip_address=client_ip, user_agent=ua)
    _sync_platform_user(platform_db, u)

    has_biz = bool(u.business_id or db.query(Business).filter_by(owner_id=u.id).first())
    if u.role == UserRole.DEVELOPER:
        has_biz = True
    return {
        "access_token": create_access_token(str(u.id), u.token_version, u.role.value),
        "token_type": "bearer",
        "role": u.role.value,
        "needs_business_setup": not has_biz,
    }


def _issue_and_send_reset_link(request: Request, u: User, platform_db: Session) -> dict:
    raw_token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = _utc_now_naive()
    rec = PasswordResetToken(
        user_id=u.id,
        email=u.email,
        token_hash=token_hash,
        expires_at=now + timedelta(minutes=30),
    )
    platform_db.add(rec)
    platform_db.commit()

    origin = _resolve_frontend_origin(request)
    reset_url = f"{origin}/reset-password?token={raw_token}"
    try:
        send_password_reset_email(u.email, reset_url)
    except Exception:
        platform_db.delete(rec)
        platform_db.commit()
        raise
    return {"sent": True, "email": u.email, "expires_minutes": 30}


@app.post("/api/auth/password-reset/request")
def request_password_reset(
    request: Request,
    data: PasswordResetRequestIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    email = data.email.lower().strip()
    u = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None), User.active.is_(True)).first()
    if not u:
        raise HTTPException(404, "No registered account found with that email address.")
    return _issue_and_send_reset_link(request, u, platform_db)


@app.post("/api/settings/security/request-password-reset")
def request_security_password_reset(
    request: Request,
    user: User = Depends(current_user),
    platform_db: Session = Depends(get_platform_db),
):
    return _issue_and_send_reset_link(request, user, platform_db)


@app.get("/api/auth/password-reset/validate")
def validate_password_reset_token(token: str = Query(..., min_length=10), platform_db: Session = Depends(get_platform_db)):
    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    rec = platform_db.query(PasswordResetToken).filter_by(token_hash=token_hash).first()
    now = _utc_now_naive()
    if not rec or rec.used_at is not None or now > rec.expires_at:
        raise HTTPException(400, "This password reset link is invalid or has expired (links expire after 30 minutes).")
    return {"valid": True, "email": rec.email}


@app.post("/api/auth/password-reset/confirm")
def confirm_password_reset(
    data: PasswordResetConfirmIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    token_hash = hashlib.sha256(data.token.strip().encode("utf-8")).hexdigest()
    rec = platform_db.query(PasswordResetToken).filter_by(token_hash=token_hash).first()
    now = _utc_now_naive()
    if not rec or rec.used_at is not None or now > rec.expires_at:
        raise HTTPException(400, "This password reset link is invalid or has expired.")

    u = db.get(User, rec.user_id)
    if not u or not u.active or u.deleted_at is not None:
        raise HTTPException(404, "Account is no longer active.")

    u.password_hash = hash_password(data.new_password)
    u.auth_provider = "email" if u.auth_provider != "google" else "google"
    u.token_version += 1
    rec.used_at = now

    sec_state = platform_db.get(LoginSecurityState, u.email.lower())
    if sec_state:
        sec_state.consecutive_failures = 0
        sec_state.locked_until = None
        sec_state.alert_5_sent_at = None
        sec_state.lock_email_sent_at = None

    biz_id = u.business_id or (u.business.id if u.business else None)
    if biz_id:
        log_audit(db, biz_id, u, "PASSWORD_RESET_COMPLETED", "USER", u.id, "Password updated via verified email reset link")
    db.commit()
    platform_db.commit()
    return {"reset": True}


@app.post("/api/auth/delete-account")
def delete_own_account(
    data: DeleteAccountIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    if data.confirmation_text.strip().upper() != "DELETE MY ACCOUNT":
        raise HTTPException(422, 'Please type "DELETE MY ACCOUNT" exactly to confirm.')
    if user.auth_provider == "google":
        if not data.confirm_email or data.confirm_email.strip().lower() != user.email.lower():
            raise HTTPException(422, "Please confirm your registered Google email address.")
    else:
        if not data.password or not verify_password(data.password, user.password_hash):
            raise HTTPException(400, "Incorrect password confirmation.")

    now = _utc_now_naive()
    orig_email = user.email
    b = db.get(Business, user.business_id) if user.business_id else db.query(Business).filter_by(owner_id=user.id).first()
    if b:
        try:
            export_business_backup(db, b, label="Pre-Account-Deletion Archive", user_id=user.id, persist_record=True)
        except Exception:
            pass
        b.active = False
        b.deleted_at = now
        log_audit(db, b.id, user, "ACCOUNT_DELETED", "USER", user.id, f"Account {orig_email} deleted by owner")
        _sync_platform_business(platform_db, b, orig_email)

    user.active = False
    user.deleted_at = now
    user.token_version += 1
    user.email = f"{orig_email}.deleted.{user.id}.{int(now.timestamp())}"
    db.commit()
    _sync_platform_user(platform_db, user)
    return {"deleted": True}


@app.post("/api/auth/logout-all")
def logout_all_sessions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.token_version += 1
    biz_id = user.business_id or (user.business.id if user.business else None)
    if biz_id:
        log_audit(db, biz_id, user, "LOGOUT_ALL_DEVICES", "USER", user.id, "Revoked all active sessions")
    db.commit()
    return {"logged_out_all": True}


@app.get("/api/auth/me")
def auth_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = db.get(Business, user.business_id) if user.business_id else db.query(Business).filter_by(owner_id=user.id).first()
    theme_mode = b.settings.theme_mode if (b and b.settings) else "light"
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.value,
        "active": user.active,
        "business_id": user.business_id,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "theme_mode": theme_mode,
    }


@app.post("/api/auth/change-password", response_model=TokenOut)
def change_password(data: ChangePasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(data.new_password)
    user.token_version += 1
    db.commit()
    return TokenOut(access_token=create_access_token(str(user.id), user.token_version, user.role.value))


@app.post("/api/business")
def create_business(
    data: BusinessIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    if db.query(Business).filter_by(owner_id=user.id).first() or user.business_id:
        raise HTTPException(409, "Business already configured")
    b = Business(
        owner_id=user.id,
        **data.model_dump(
            exclude={
                "bank_name",
                "account_number",
                "ifsc_code",
                "branch",
                "invoice_prefix",
                "starting_invoice_number",
                "invoice_type",
                "terms",
                "default_place_of_supply",
            }
        ),
    )
    db.add(b)
    db.flush()
    user.business_id = b.id
    if user.role != UserRole.DEVELOPER:
        user.role = UserRole.ADMIN
    fy = date_to_fy_short(date.today())
    prefix = (data.invoice_prefix or "GST").strip().upper()
    db.add(
        BusinessSettings(
            business_id=b.id,
            bank_name=data.bank_name,
            account_number=data.account_number,
            ifsc_code=data.ifsc_code,
            branch=data.branch,
            invoice_prefix=prefix,
            next_invoice_number=data.starting_invoice_number,
            invoice_type=data.invoice_type,
            terms=data.terms,
            default_place_of_supply=data.default_place_of_supply,
            voucher_prefix=prefix,
            active_financial_year=fy,
            voucher_padding=0,
        )
    )
    db.commit()
    db.refresh(b)
    _sync_platform_user(platform_db, user)
    _sync_platform_business(platform_db, b, user.email)
    return {"id": b.id, "name": b.name}


@app.get("/api/business")
def get_business(user: User = Depends(current_user), b: Business = Depends(current_business)):
    s = b.settings
    return {
        "id": b.id,
        "name": b.name,
        "gstin": b.gstin,
        "address": b.address,
        "state": b.state,
        "state_code": b.state_code,
        "phone": b.phone,
        "email": b.email,
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role.value,
        },
        "settings": {
            "bank_name": s.bank_name if s else None,
            "account_number": s.account_number if s else None,
            "ifsc_code": s.ifsc_code if s else None,
            "branch": s.branch if s else None,
            "voucher_prefix": s.voucher_prefix if s else "GST",
            "active_financial_year": s.active_financial_year if s else date_to_fy_short(date.today()),
            "next_invoice_number": s.next_invoice_number if s else 1,
            "voucher_padding": s.voucher_padding if s else 0,
        },
    }


def _assert_user_manage_allowed(actor: User, target: User, new_role: UserRole | None = None, new_active: bool | None = None) -> None:
    if target.role == UserRole.DEVELOPER:
        if new_role is not None and new_role != UserRole.DEVELOPER:
            raise HTTPException(403, "Cannot change the Developer role")
        if new_active is False:
            raise HTTPException(403, "Cannot deactivate the Developer account")
        if actor.id != target.id:
            raise HTTPException(403, "Only the Developer can manage the Developer account")
    if new_role == UserRole.DEVELOPER and target.role != UserRole.DEVELOPER:
        raise HTTPException(403, "Cannot promote a user to Developer")
    if actor.role == UserRole.ADMIN:
        if target.role in (UserRole.DEVELOPER, UserRole.ADMIN) and target.id != actor.id:
            raise HTTPException(403, "Admin cannot modify Developer or another Business Owner")
        if new_role == UserRole.ADMIN and target.role != UserRole.ADMIN:
            raise HTTPException(403, "Only Developer can assign Admin role")


@app.get("/api/developer/accounts")
def developer_list_all_accounts(
    _: User = Depends(require_roles(UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    businesses = db.query(Business).order_by(Business.id.desc()).all()
    inv_counts = dict(db.query(Invoice.business_id, func.count(Invoice.id)).group_by(Invoice.business_id).all())
    cust_counts = dict(db.query(Customer.business_id, func.count(Customer.id)).group_by(Customer.business_id).all())
    prod_counts = dict(db.query(Product.business_id, func.count(Product.id)).group_by(Product.business_id).all())
    users = db.query(User).order_by(User.id.desc()).all()
    feedback = platform_db.query(FeedbackEntry).order_by(FeedbackEntry.id.desc()).limit(50).all()
    return {
        "businesses": [
            {
                "id": b.id,
                "name": b.name,
                "gstin": b.gstin,
                "state": b.state,
                "business_type": b.business_type,
                "active": b.active,
                "deleted_at": b.deleted_at.isoformat() if b.deleted_at else None,
                "owner_id": b.owner_id,
                "owner_email": next((u.email for u in users if u.id == b.owner_id), "-"),
                "invoice_count": int(inv_counts.get(b.id, 0)),
                "customer_count": int(cust_counts.get(b.id, 0)),
                "product_count": int(prod_counts.get(b.id, 0)),
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }
            for b in businesses
        ],
        "users": [
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "role": u.role.value,
                "business_id": u.business_id,
                "auth_provider": u.auth_provider,
                "active": u.active,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ],
        "feedback": [
            {
                "id": f.id,
                "business_name": f.business_name,
                "user_email": f.user_email,
                "category": f.category,
                "rating": f.rating,
                "subject": f.subject,
                "message": f.message,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in feedback
        ],
    }


@app.post("/api/developer/users/{user_id}/toggle-active")
def developer_toggle_user_active(
    user_id: int,
    actor: User = Depends(require_roles(UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.id == actor.id:
        raise HTTPException(400, "Cannot deactivate your own Developer account")
    target.active = not target.active
    target.token_version += 1
    db.commit()
    _sync_platform_user(platform_db, target)
    return {"id": target.id, "active": target.active}


@app.get("/api/users", response_model=list[UserOut])
def list_users(
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return (
        db.query(User)
        .filter(or_(User.business_id == b.id, User.id == b.owner_id))
        .order_by(User.id.asc())
        .all()
    )


@app.post("/api/users", response_model=UserOut)
def create_user(
    data: UserCreateIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    if data.role == UserRole.DEVELOPER:
        raise HTTPException(403, "Cannot create another Developer account")
    if actor.role == UserRole.ADMIN and data.role != UserRole.ACCOUNTANT:
        raise HTTPException(403, "Business Owner (Admin) can only create Accountant (Manager) accounts")
    email = data.email.strip().lower()
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(409, "Email already registered")
    u = User(
        email=email,
        full_name=data.full_name.strip(),
        password_hash=hash_password(data.password),
        business_id=b.id,
        role=data.role,
        active=True,
        auth_provider="email",
        email_verified=True,
        token_version=1,
        created_by=actor.id,
    )
    db.add(u)
    db.flush()
    log_audit(db, b.id, actor, "USER_CREATED", "USER", u.id, f"Created user {u.email} with role {u.role.value}", new_values={"email": u.email, "role": u.role.value})
    db.commit()
    db.refresh(u)
    _sync_platform_user(platform_db, u)
    return u


@app.put("/api/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdateIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    target = (
        db.query(User)
        .filter(User.id == user_id, or_(User.business_id == b.id, User.id == b.owner_id))
        .first()
    )
    if not target:
        raise HTTPException(404, "User not found")
    if target.id == actor.id and data.active is False:
        raise HTTPException(400, "Cannot deactivate your own account")
    _assert_user_manage_allowed(actor, target, new_role=data.role, new_active=data.active)

    invalidate_tokens = False
    if data.full_name is not None:
        target.full_name = data.full_name.strip()
    if data.role is not None and data.role != target.role:
        target.role = data.role
        invalidate_tokens = True
    if data.active is not None and data.active != target.active:
        target.active = data.active
        invalidate_tokens = True
    if invalidate_tokens:
        target.token_version += 1
    log_audit(db, b.id, actor, "USER_UPDATED", "USER", target.id, f"Updated user {target.email}", new_values={"role": target.role.value, "active": target.active})
    db.commit()
    db.refresh(target)
    _sync_platform_user(platform_db, target)
    return target


@app.post("/api/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    data: UserResetPasswordIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    target = (
        db.query(User)
        .filter(User.id == user_id, or_(User.business_id == b.id, User.id == b.owner_id))
        .first()
    )
    if not target:
        raise HTTPException(404, "User not found")
    _assert_user_manage_allowed(actor, target)
    target.password_hash = hash_password(data.new_password)
    target.token_version += 1
    log_audit(db, b.id, actor, "USER_PASSWORD_RESET", "USER", target.id, f"Reset password for {target.email}")
    db.commit()
    return {"updated": True, "id": target.id}


@app.get("/api/dashboard")
def dashboard(
    period: str = "fy",
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    chart_range: str = "fy",
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return get_dashboard_data(
        db=db,
        business=b,
        period=period,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        chart_range=chart_range,
    )


@app.get("/api/financial-years")
def list_financial_years(b: Business = Depends(current_business), db: Session = Depends(get_db)):
    txn_fys = [r[0] for r in db.query(CustomerTransaction.financial_year).filter_by(business_id=b.id).distinct().all()]
    series_fys = [r[0] for r in db.query(VoucherSeries.financial_year).filter_by(business_id=b.id).distinct().all()]
    return available_financial_years(extra_fys=txn_fys + series_fys)


@app.get("/api/voucher-series", response_model=list[VoucherSeriesOut])
def list_voucher_series(b: Business = Depends(current_business), db: Session = Depends(get_db)):
    return (
        db.query(VoucherSeries)
        .filter_by(business_id=b.id)
        .order_by(VoucherSeries.series_kind.asc(), VoucherSeries.financial_year.desc(), VoucherSeries.id.desc())
        .all()
    )


@app.post("/api/voucher-series", response_model=VoucherSeriesOut)
def upsert_voucher_series(
    data: VoucherSeriesIn,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return configure_voucher_series(
        db=db,
        business=b,
        series_kind=data.series_kind,
        prefix=data.prefix,
        financial_year=data.financial_year,
        starting_number=data.starting_number,
        padding=data.padding,
        active=data.active,
    )


@app.get("/api/business/template")
def get_template(
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    t = db.get(InvoiceTemplate, b.id)
    return {"uploaded": bool(t), "filename": t.original_filename if t else None, "mode": "custom" if t else "jobills-default"}


@app.post("/api/business/template")
async def upload_template(
    file: UploadFile = File(...),
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    if file.content_type != "application/pdf" or not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(422, "Upload a PDF invoice template")
    content = await file.read()
    if not content.startswith(b"%PDF") or len(content) > 15 * 1024 * 1024:
        raise HTTPException(422, "Template must be a valid PDF smaller than 15 MB")
    storage_ref = f"db://business-{b.id}/{uuid4()}.pdf"
    try:
        directory = Path("uploads") / f"business-{b.id}"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{uuid4()}.pdf"
        path.write_bytes(content)
        storage_ref = str(path)
    except OSError:
        pass
    existing = db.get(InvoiceTemplate, b.id)
    if existing:
        existing.original_filename = file.filename or "invoice-template.pdf"
        existing.storage_path = storage_ref
        existing.template_bytes = content
    else:
        db.add(
            InvoiceTemplate(
                business_id=b.id,
                original_filename=file.filename or "invoice-template.pdf",
                storage_path=storage_ref,
                template_bytes=content,
            )
        )
    log_audit(db, b.id, actor, "TEMPLATE_UPLOADED", "INVOICE_TEMPLATE", b.id, f"Uploaded custom template {file.filename}")
    db.commit()
    return {"uploaded": True, "filename": file.filename, "mode": "custom"}


@app.delete("/api/business/template")
def delete_template(
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    existing = db.get(InvoiceTemplate, b.id)
    if existing:
        db.delete(existing)
        log_audit(db, b.id, actor, "TEMPLATE_REMOVED", "INVOICE_TEMPLATE", b.id, "Reverted to default invoice template")
        db.commit()
    return {"uploaded": False, "filename": None, "mode": "jobills-default"}


@app.get("/api/products", response_model=list[ProductOut])
def products(q: str = "", b: Business = Depends(current_business), db: Session = Depends(get_db)):
    return db.query(Product).filter(Product.business_id == b.id, Product.name.ilike(f"%{q}%")).order_by(Product.name).all()


@app.post("/api/products", response_model=ProductOut)
def add_product(
    data: ProductIn,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    p = Product(business_id=b.id, **data.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


@app.put("/api/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    data: ProductIn,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    p = db.query(Product).filter_by(id=product_id, business_id=b.id).first()
    if not p:
        raise HTTPException(404, "Product not found")
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return p


def _infer_area_from_address(billing_address: str | None, state: str | None = None) -> str | None:
    if not billing_address:
        return state.strip() if state else None
    parts = [re.sub(r"\s*[-–]?\s*\d{6}\s*$", "", p).strip() for p in re.split(r"[,\n]+", billing_address)]
    meaningful = [p for p in parts if p and not p.isdigit()]
    if meaningful:
        return meaningful[-1][:120]
    return state.strip()[:120] if state else None


@app.get("/api/customers/areas")
def customer_areas(b: Business = Depends(current_business), db: Session = Depends(get_db)):
    customers_list = db.query(Customer).filter(Customer.business_id == b.id).all()
    areas_set: set[str] = set()
    dirty = False
    for c in customers_list:
        area_val = (c.area or "").strip()
        if not area_val:
            inferred = _infer_area_from_address(c.billing_address, c.state)
            if inferred:
                c.area = inferred
                area_val = inferred
                dirty = True
        if area_val:
            areas_set.add(area_val)
    if dirty:
        db.commit()
    return sorted(areas_set)


@app.get("/api/customers", response_model=list[CustomerOut])
def customers(
    q: str = "",
    area: str = "",
    active_only: bool = False,
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    cq = db.query(Customer).filter(Customer.business_id == b.id, Customer.company_name.ilike(f"%{q}%"))
    if area and area.upper() != "ALL":
        cq = cq.filter(Customer.area == area)
    if active_only:
        cq = cq.filter(Customer.active.is_(True))
    return cq.order_by(Customer.company_name).all()


@app.post("/api/customers", response_model=CustomerOut)
def add_customer(
    data: CustomerIn,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    payload = data.model_dump()
    if not (payload.get("area") or "").strip():
        payload["area"] = _infer_area_from_address(payload.get("billing_address"), payload.get("state"))
    c = Customer(business_id=b.id, **payload)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@app.put("/api/customers/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int,
    data: CustomerIn,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    c = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    payload = data.model_dump()
    if not (payload.get("area") or "").strip():
        payload["area"] = _infer_area_from_address(payload.get("billing_address"), payload.get("state"))
    for k, v in payload.items():
        setattr(c, k, v)
    c.deactivated_at = None if c.active else (c.deactivated_at or datetime.now(timezone.utc))
    db.commit()
    db.refresh(c)
    return c


@app.post("/api/customers/{customer_id}/deactivate", response_model=CustomerOut)
def deactivate_customer(
    customer_id: int,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    c = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    c.active = False
    c.deactivated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(c)
    return c


@app.post("/api/customers/{customer_id}/activate", response_model=CustomerOut)
def activate_customer(
    customer_id: int,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    c = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    c.active = True
    c.deactivated_at = None
    db.commit()
    db.refresh(c)
    return c


@app.delete("/api/customers/{customer_id}")
def delete_customer(
    customer_id: int,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    c = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    has_history = any(
        [
            db.query(Invoice.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(PaymentReceipt.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(OpeningBalance.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(FinancialAdjustment.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(CustomerTransaction.id).filter_by(business_id=b.id, customer_id=c.id).first(),
        ]
    )
    if has_history:
        raise HTTPException(
            409,
            "Cannot delete customer with existing invoices, payments, or ledger entries. Deactivate the customer instead to preserve financial history.",
        )
    db.delete(c)
    db.commit()
    return {"deleted": True, "id": customer_id}


@app.post("/api/customers/{customer_id}/opening-balance", response_model=OpeningBalanceOut)
def set_opening_balance(
    customer_id: int,
    data: OpeningBalanceIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return record_opening_balance(
        db=db,
        business=b,
        customer_id=customer_id,
        amount=data.amount,
        balance_type=data.balance_type,
        effective_date=data.effective_date,
        narration=data.narration,
        user=user,
    )


@app.post("/api/customers/{customer_id}/adjustments")
def add_adjustment(
    customer_id: int,
    data: FinancialAdjustmentIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    adj = record_adjustment(
        db=db,
        business=b,
        customer_id=customer_id,
        adjustment_date=data.adjustment_date,
        adjustment_type=data.adjustment_type,
        debit_amount=data.debit_amount,
        credit_amount=data.credit_amount,
        reason=data.reason,
        user=user,
    )
    return {
        "id": adj.id,
        "voucher_type": adj.voucher_type,
        "voucher_number": adj.voucher_number,
        "debit_amount": str(adj.debit_amount),
        "credit_amount": str(adj.credit_amount),
    }


@app.get("/api/customers/{customer_id}/ledger")
def customer_ledger(
    customer_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    voucher_type: str | None = None,
    transaction_type: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return get_customer_ledger(
        db=db,
        business_id=b.id,
        customer_id=customer_id,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        voucher_type=voucher_type,
        transaction_type=transaction_type,
        page=page,
        page_size=page_size,
    )


@app.get("/api/customers/{customer_id}/statement/pdf")
def customer_statement_pdf(
    customer_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    voucher_type: str | None = None,
    transaction_type: str | None = None,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    ledger = get_customer_ledger(
        db=db,
        business_id=b.id,
        customer_id=customer_id,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        voucher_type=voucher_type,
        transaction_type=transaction_type,
        page=1,
        page_size=500,
    )
    pdf = render_statement_pdf(b, ledger)
    filename = f"statement-customer-{customer_id}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{filename}"'})


@app.get("/api/customers/{customer_id}/statement/csv")
def customer_statement_csv(
    customer_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    voucher_type: str | None = None,
    transaction_type: str | None = None,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    ledger = get_customer_ledger(
        db=db,
        business_id=b.id,
        customer_id=customer_id,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        voucher_type=voucher_type,
        transaction_type=transaction_type,
        page=1,
        page_size=500,
    )
    csv_text = render_statement_csv(b, ledger)
    filename = f"statement-customer-{customer_id}.csv"
    return Response(csv_text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/customers/{customer_id}/outstanding-invoices")
def customer_outstanding_invoices(
    customer_id: int,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    customer = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not customer:
        raise HTTPException(404, "Customer not found")
    rows = get_outstanding_invoices(db, b.id, customer_id)
    balance = get_customer_balance(db, b.id, customer_id)
    return {
        "customer_id": customer_id,
        "outstanding_balance": str(balance),
        "outstanding_balance_display": balance_label(balance),
        "invoices": [
            {
                "id": r["id"],
                "number": r["number"],
                "issue_date": r["issue_date"].isoformat(),
                "financial_year": r["financial_year"],
                "voucher_type": r["voucher_type"],
                "grand_total": str(r["grand_total"]),
                "paid_amount": str(r["paid_amount"]),
                "remaining_balance": str(r["remaining_balance"]),
            }
            for r in rows
        ],
    }


@app.post("/api/invoices")
def create_invoice(
    data: InvoiceIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return {"id": create_draft(db, b, data, user=user).id}


@app.post("/api/invoices/{invoice_id}/issue")
def issue_invoice(
    invoice_id: int,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    i = issue(db, b, invoice_id, user=user)
    log_audit(db, b.id, user, "INVOICE_ISSUED", "INVOICE", i.id, f"Issued invoice {i.number}", commit=True)
    return {
        "id": i.id,
        "number": i.number,
        "status": i.status,
        "financial_year": i.financial_year,
        "voucher_type": i.voucher_type,
        "voucher_number": i.voucher_number,
    }


@app.post("/api/invoices/{invoice_id}/cancel")
def cancel_issued_invoice(
    invoice_id: int,
    data: InvoiceCancelIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    i = cancel_invoice(db, b, invoice_id, data.reason, user=user)
    log_audit(db, b.id, user, "INVOICE_CANCELLED", "INVOICE", i.id, f"Cancelled invoice {i.number}: {data.reason}", commit=True)
    return {"id": i.id, "number": i.number, "status": i.status, "cancellation_reason": i.cancellation_reason}


@app.get("/api/invoices")
def invoices(
    payment_status: str = "ALL",
    customer_id: int | None = None,
    issue_date: date | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    q: str = "",
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    iq = db.query(Invoice).filter_by(business_id=b.id)
    if customer_id is not None:
        iq = iq.filter(Invoice.customer_id == customer_id)
    if issue_date is not None:
        iq = iq.filter(Invoice.issue_date == issue_date)
    else:
        if from_date is not None:
            iq = iq.filter(Invoice.issue_date >= from_date)
        if to_date is not None:
            iq = iq.filter(Invoice.issue_date <= to_date)
    if financial_year and financial_year.upper() != "ALL":
        iq = iq.filter(Invoice.financial_year == financial_year)

    rows = iq.order_by(Invoice.issue_date.desc(), Invoice.id.desc()).all()
    inv_ids = [x.id for x in rows]
    paid_map: dict[int, Decimal] = {}
    if inv_ids:
        paid_rows = (
            db.query(PaymentAllocation.invoice_id, func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
            .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
            .filter(PaymentAllocation.invoice_id.in_(inv_ids), PaymentReceipt.status == PaymentStatus.RECORDED)
            .group_by(PaymentAllocation.invoice_id)
            .all()
        )
        paid_map = {iid: money(Decimal(str(amt))) for iid, amt in paid_rows}
    cust_names = {c.id: c.company_name for c in db.query(Customer).filter_by(business_id=b.id).all()}

    status_filter = (payment_status or "ALL").strip().upper()
    query_text = q.strip().lower()
    result = []
    for x in rows:
        total = money(x.grand_total)
        paid = paid_map.get(x.id, Decimal("0.00"))
        remaining = money(max(Decimal("0.00"), total - paid))
        if x.status == InvoiceStatus.CANCELLED:
            category = "CANCELLED"
        elif x.status == InvoiceStatus.DRAFT:
            category = "DRAFT"
        elif remaining <= Decimal("0.00"):
            category = "PAID"
        elif paid > Decimal("0.00"):
            category = "PARTIAL"
        else:
            category = "UNPAID"

        if status_filter == "PAID" and category != "PAID":
            continue
        if status_filter == "UNPAID" and category not in ("UNPAID", "PARTIAL"):
            continue
        if status_filter == "PARTIAL" and category != "PARTIAL":
            continue
        if status_filter == "CANCELLED" and category != "CANCELLED":
            continue
        if status_filter == "DRAFT" and category != "DRAFT":
            continue

        cust_name = cust_names.get(x.customer_id or 0, "-")
        if query_text:
            haystack = " ".join(
                [x.number or "", cust_name, x.voucher_type or "", x.financial_year or ""]
            ).lower()
            if query_text not in haystack:
                continue

        result.append(
            {
                "id": x.id,
                "customer_id": x.customer_id,
                "customer_name": cust_name,
                "number": x.number,
                "financial_year": x.financial_year,
                "voucher_type": x.voucher_type,
                "date": x.issue_date,
                "status": x.status,
                "payment_category": category,
                "is_paid": category == "PAID",
                "total": total,
                "paid_amount": paid,
                "remaining_balance": remaining,
            }
        )
    return result


@app.get("/api/invoices/{invoice_id}")
def invoice_detail(invoice_id: int, b: Business = Depends(current_business), db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter_by(id=invoice_id, business_id=b.id).first()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return {
        "id": inv.id,
        "number": inv.number,
        "financial_year": inv.financial_year,
        "voucher_type": inv.voucher_type,
        "voucher_number": inv.voucher_number,
        "issue_date": inv.issue_date,
        "status": inv.status,
        "customer_id": inv.customer_id,
        "place_of_supply": inv.place_of_supply,
        "taxable_total": str(inv.taxable_total),
        "cgst_total": str(inv.cgst_total),
        "sgst_total": str(inv.sgst_total),
        "igst_total": str(inv.igst_total),
        "grand_total": str(inv.grand_total),
        "cancellation_reason": inv.cancellation_reason,
        "items": [
            {
                "position": it.position,
                "description": it.description,
                "hsn_code": it.hsn_code,
                "quantity": str(it.quantity),
                "rate": str(it.rate),
                "gst_rate": str(it.gst_rate),
                "taxable_value": str(it.taxable_value),
            }
            for it in inv.items
        ],
    }


@app.get("/api/invoices/{invoice_id}/pdf")
def invoice_pdf(invoice_id: int, b: Business = Depends(current_business), db: Session = Depends(get_db)):
    i = db.query(Invoice).filter_by(id=invoice_id, business_id=b.id).first()
    if not i:
        raise HTTPException(404, "Invoice not found")
    template = db.get(InvoiceTemplate, b.id)
    try:
        pdf = render_invoice(
            i,
            b,
            template.storage_path if template else None,
            template_bytes=template.template_bytes if template else None,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(422, str(exc))
    filename = f"{i.number or 'draft'}.pdf".replace("/", "-")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{filename}"'})


@app.post("/api/payments/preview")
def preview_payment(
    data: PaymentPreviewIn,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return preview_payment_classification(
        db=db,
        business_id=b.id,
        customer_id=data.customer_id,
        amount=data.amount,
        payment_mode=data.payment_mode,
        receipt_date=data.receipt_date,
        primary_invoice_id=data.primary_invoice_id,
    )


@app.post("/api/payments", response_model=PaymentReceiptOut)
def create_payment(
    data: PaymentIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    pmt = record_payment(db=db, business=b, data=data, user=user)
    log_audit(db, b.id, user, "PAYMENT_RECORDED", "PAYMENT", pmt.id, f"Recorded ₹{pmt.amount} ({pmt.voucher_type}/{pmt.voucher_number})", commit=True)
    return pmt


@app.put("/api/payments/{payment_id}", response_model=PaymentReceiptOut)
def edit_payment(
    payment_id: int,
    data: PaymentUpdateIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    pmt = update_payment(db=db, business=b, payment_id=payment_id, data=data, user=user)
    log_audit(db, b.id, user, "PAYMENT_UPDATED", "PAYMENT", pmt.id, f"Updated payment ₹{pmt.amount} ({pmt.voucher_type}/{pmt.voucher_number})", commit=True)
    return pmt


@app.get("/api/payments")
def list_payments(
    customer_id: int | None = None,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    q = db.query(PaymentReceipt).filter_by(business_id=b.id)
    if customer_id is not None:
        q = q.filter_by(customer_id=customer_id)
    rows = q.order_by(PaymentReceipt.receipt_date.desc(), PaymentReceipt.id.desc()).all()
    cust_names = {c.id: c.company_name for c in db.query(Customer).filter_by(business_id=b.id).all()}
    return [
        {
            "id": p.id,
            "customer_id": p.customer_id,
            "customer_name": cust_names.get(p.customer_id, "-"),
            "receipt_date": p.receipt_date,
            "financial_year": p.financial_year,
            "amount": str(p.amount),
            "payment_mode": p.payment_mode.value,
            "account_name": p.account_name,
            "transaction_reference": p.transaction_reference,
            "narration": p.narration,
            "voucher_type": p.voucher_type,
            "voucher_number": p.voucher_number,
            "settlement_status": p.settlement_status.value,
            "allocated_amount": str(p.allocated_amount),
            "excess_advance_amount": str(p.excess_advance_amount),
            "status": p.status.value,
            "reversal_reason": p.reversal_reason,
        }
        for p in rows
    ]


@app.get("/api/payments/{payment_id}")
def get_payment_detail(
    payment_id: int,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    p = db.query(PaymentReceipt).filter_by(id=payment_id, business_id=b.id).first()
    if not p:
        raise HTTPException(404, "Payment receipt not found")
    c = db.query(Customer).filter_by(id=p.customer_id, business_id=b.id).first()
    return {
        "id": p.id,
        "customer_id": p.customer_id,
        "customer_name": c.company_name if c else "-",
        "receipt_date": p.receipt_date,
        "financial_year": p.financial_year,
        "amount": str(p.amount),
        "payment_mode": p.payment_mode.value,
        "account_name": p.account_name,
        "transaction_reference": p.transaction_reference,
        "narration": p.narration,
        "voucher_type": p.voucher_type,
        "voucher_number": p.voucher_number,
        "settlement_status": p.settlement_status.value,
        "allocated_amount": str(p.allocated_amount),
        "excess_advance_amount": str(p.excess_advance_amount),
        "status": p.status.value,
        "reversed_at": p.reversed_at,
        "reversal_reason": p.reversal_reason,
        "allocations": [
            {
                "invoice_id": a.invoice_id,
                "invoice_number": a.invoice.number if a.invoice else None,
                "allocated_amount": str(a.allocated_amount),
            }
            for a in p.allocations
        ],
    }


@app.post("/api/payments/{payment_id}/reverse", response_model=PaymentReceiptOut)
def reverse_payment_endpoint(
    payment_id: int,
    data: PaymentReverseIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    pmt = reverse_payment(db=db, business=b, payment_id=payment_id, reason=data.reason, user=user)
    log_audit(db, b.id, user, "PAYMENT_REVERSED", "PAYMENT", pmt.id, f"Reversed payment {pmt.voucher_type}/{pmt.voucher_number}: {data.reason}", commit=True)
    return pmt


@app.get("/api/reports/outstanding")
def outstanding_report(
    area: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    include_inactive: bool = True,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return get_outstanding_balances_report(
        db=db,
        business_id=b.id,
        area=area,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        include_inactive=include_inactive,
    )


# --- COMPREHENSIVE SETTINGS MODULE ---

def _get_or_create_settings(db: Session, b: Business) -> BusinessSettings:
    s = b.settings
    if not s:
        s = BusinessSettings(business_id=b.id, active_financial_year=date_to_fy_short(date.today()))
        db.add(s)
        db.commit()
        db.refresh(s)
    return s


def _mask_acct(val: str | None, user: User) -> str | None:
    if not val:
        return None
    if user.role in (UserRole.DEVELOPER, UserRole.ADMIN):
        return val
    return f"{'*' * max(0, len(val) - 4)}{val[-4:]}" if len(val) > 4 else "****"


@app.get("/api/settings/all")
def get_all_settings(
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    tmpl = db.get(InvoiceTemplate, b.id)
    user_count = db.query(User).filter(or_(User.business_id == b.id, User.id == b.owner_id)).count()
    audit_count = db.query(AuditLog).filter_by(business_id=b.id).count()
    return {
        "support_email": get_settings().support_email,
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role.value,
            "auth_provider": user.auth_provider,
            "email_verified": user.email_verified,
        },
        "summary": {
            "user_count": user_count,
            "audit_count": audit_count,
            "template_mode": "custom" if tmpl else "jobills-default",
            "template_filename": tmpl.original_filename if tmpl else None,
            "has_logo": bool(b.logo_bytes),
            "has_signature": bool(b.signature_bytes),
        },
        "profile": {
            "name": b.name,
            "gstin": b.gstin or "",
            "registration_details": b.registration_details or "",
            "business_type": b.business_type or "Manufacturing",
            "address": b.address,
            "city": b.city or "",
            "state": b.state,
            "state_code": b.state_code,
            "pincode": b.pincode or "",
            "phone": b.phone or "",
            "email": b.email or "",
            "website": b.website or "",
            "bank_name": s.bank_name or "",
            "account_number": _mask_acct(s.account_number, user) or "",
            "account_holder_name": s.account_holder_name or "",
            "ifsc_code": s.ifsc_code or "",
            "branch": s.branch or "",
            "terms": s.terms or "",
            "has_logo": bool(b.logo_bytes),
            "has_signature": bool(b.signature_bytes),
        },
        "invoice": {
            "invoice_type": s.invoice_type,
            "invoice_prefix": s.invoice_prefix,
            "voucher_prefix": s.voucher_prefix,
            "next_invoice_number": s.next_invoice_number,
            "voucher_padding": s.voucher_padding,
            "manual_numbering": s.manual_numbering,
            "fy_numbering": s.fy_numbering,
            "default_notes": s.default_notes or "",
            "default_payment_terms": s.default_payment_terms or "",
            "default_due_days": s.default_due_days,
            "invoice_footer": s.invoice_footer or "",
            "terms": s.terms or "",
            "pdf_page_size": s.pdf_page_size,
            "pdf_filename_format": s.pdf_filename_format,
            "invoice_layout": s.invoice_layout,
            "show_dc_fields": s.show_dc_fields,
            "show_transport_fields": s.show_transport_fields,
            "show_bank_details": s.show_bank_details,
            "show_signature": s.show_signature,
        },
        "tax": {
            "gstin": b.gstin or "",
            "gst_registration_type": s.gst_registration_type,
            "default_gst_rate": float(s.default_gst_rate),
            "default_hsn_code": s.default_hsn_code or "",
            "default_place_of_supply": s.default_place_of_supply or "",
            "tax_inclusive_pricing": s.tax_inclusive_pricing,
            "reverse_charge_applicable": s.reverse_charge_applicable,
            "rounding_mode": s.rounding_mode,
            "gst_invoice_format": s.gst_invoice_format,
        },
        "payment": {
            "bank_name": s.bank_name or "",
            "account_number": _mask_acct(s.account_number, user) or "",
            "account_holder_name": s.account_holder_name or "",
            "ifsc_code": s.ifsc_code or "",
            "branch": s.branch or "",
            "cash_account_name": s.cash_account_name,
            "upi_id": s.upi_id or "",
            "upi_name": s.upi_name or "",
            "cheque_favouring": s.cheque_favouring or "",
            "supported_payment_modes": s.supported_payment_modes,
            "default_payment_mode": s.default_payment_mode,
            "payment_receipt_format": s.payment_receipt_format,
            "require_payment_reference": s.require_payment_reference,
            "payment_narration_template": s.payment_narration_template or "",
            "allow_customer_advance": s.allow_customer_advance,
            "auto_allocate_fifo": s.auto_allocate_fifo,
        },
        "financial_year": {
            "active_financial_year": s.active_financial_year,
            "fy_start_month": s.fy_start_month,
            "fy_start_day": s.fy_start_day,
            "currency": s.currency,
            "date_format": s.date_format,
            "number_format": s.number_format,
            "decimal_precision": s.decimal_precision,
            "locked_until_date": s.locked_until_date.isoformat() if s.locked_until_date else None,
            "closed_financial_years": parse_closed_fys(s.closed_financial_years),
        },
        "notifications": {
            "notify_invoice_created": s.notify_invoice_created,
            "notify_payment_received": s.notify_payment_received,
            "notify_overdue_invoices": s.notify_overdue_invoices,
            "notify_outstanding_balance": s.notify_outstanding_balance,
            "notify_payment_reminders": s.notify_payment_reminders,
            "notify_backup_completion": s.notify_backup_completion,
            "notify_security_alerts": s.notify_security_alerts,
            "email_provider": s.email_provider or "",
            "email_sender": s.email_sender or "",
            "email_enabled": s.email_enabled,
            "whatsapp_provider": s.whatsapp_provider or "",
            "whatsapp_number": s.whatsapp_number or "",
            "whatsapp_enabled": s.whatsapp_enabled,
        },
        "appearance": {
            "theme_mode": s.theme_mode,
            "accent_color": s.accent_color,
            "sidebar_collapsed": s.sidebar_collapsed,
            "language": s.language,
            "currency_display": s.currency_display,
            "date_format": s.date_format,
            "number_format": s.number_format,
            "default_dashboard_period": s.default_dashboard_period,
            "table_density": s.table_density,
            "default_landing_page": s.default_landing_page,
            "invoice_preview_zoom": s.invoice_preview_zoom,
        },
        "security": {
            "session_timeout_minutes": s.session_timeout_minutes,
            "two_factor_ready": s.two_factor_ready,
            "recovery_email": s.recovery_email or "",
        },
        "data": {
            "auto_backup_enabled": s.auto_backup_enabled,
            "last_backup_at": s.last_backup_at.isoformat() if s.last_backup_at else None,
            "backups": list_business_backups(db, b.id),
        },
    }


@app.put("/api/settings/profile")
def update_settings_profile(
    data: SettingsProfileIn,
    request: Request,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    s = _get_or_create_settings(db, b)
    prev = {"name": b.name, "gstin": b.gstin, "state_code": b.state_code}
    for attr in ("name", "gstin", "registration_details", "business_type", "address", "city", "state", "state_code", "pincode", "phone", "email", "website"):
        setattr(b, attr, getattr(data, attr))
    s.bank_name = data.bank_name
    if data.account_number is None or not data.account_number.startswith("****"):
        s.account_number = data.account_number
    s.account_holder_name = data.account_holder_name
    s.ifsc_code = data.ifsc_code
    s.branch = data.branch
    s.terms = data.terms
    log_audit(
        db, b.id, actor, "SETTINGS_PROFILE_UPDATED", "BUSINESS_SETTINGS", b.id,
        f"Updated business profile for {b.name}",
        previous_values=prev,
        new_values={"name": b.name, "gstin": b.gstin, "state_code": b.state_code},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    _sync_platform_business(platform_db, b, actor.email)
    return {"saved": True}


@app.post("/api/settings/logo")
async def upload_logo(
    file: UploadFile = File(...),
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    allowed = {"image/png", "image/jpeg", "image/jpg", "image/webp"}
    if (file.content_type or "").lower() not in allowed:
        raise HTTPException(422, "Upload a PNG, JPEG, or WebP logo image")
    content = await file.read()
    if len(content) == 0 or len(content) > 2 * 1024 * 1024:
        raise HTTPException(422, "Logo must be smaller than 2 MB")
    b.logo_bytes = content
    b.logo_mime = file.content_type
    b.logo_path = f"db://logo-{b.id}"
    log_audit(db, b.id, actor, "LOGO_UPLOADED", "BUSINESS", b.id, f"Uploaded business logo ({file.filename})")
    db.commit()
    return {"has_logo": True}


@app.delete("/api/settings/logo")
def remove_logo(
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    b.logo_bytes = None
    b.logo_mime = None
    b.logo_path = None
    log_audit(db, b.id, actor, "LOGO_REMOVED", "BUSINESS", b.id, "Removed business logo")
    db.commit()
    return {"has_logo": False}


@app.get("/api/settings/logo")
def get_logo(b: Business = Depends(current_business)):
    if not b.logo_bytes:
        raise HTTPException(404, "No logo uploaded")
    return Response(b.logo_bytes, media_type=b.logo_mime or "image/png")


@app.post("/api/settings/signature")
async def upload_signature(
    file: UploadFile = File(...),
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    allowed = {"image/png", "image/jpeg", "image/jpg", "image/webp"}
    if (file.content_type or "").lower() not in allowed:
        raise HTTPException(422, "Upload a PNG, JPEG, or WebP signature image")
    content = await file.read()
    if len(content) == 0 or len(content) > 2 * 1024 * 1024:
        raise HTTPException(422, "Signature must be smaller than 2 MB")
    b.signature_bytes = content
    b.signature_mime = file.content_type
    log_audit(db, b.id, actor, "SIGNATURE_UPLOADED", "BUSINESS", b.id, f"Uploaded authorized signature ({file.filename})")
    db.commit()
    return {"has_signature": True}


@app.delete("/api/settings/signature")
def remove_signature(
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    b.signature_bytes = None
    b.signature_mime = None
    log_audit(db, b.id, actor, "SIGNATURE_REMOVED", "BUSINESS", b.id, "Removed authorized signature")
    db.commit()
    return {"has_signature": False}


@app.get("/api/settings/signature")
def get_signature(b: Business = Depends(current_business)):
    if not b.signature_bytes:
        raise HTTPException(404, "No signature uploaded")
    return Response(b.signature_bytes, media_type=b.signature_mime or "image/png")


@app.put("/api/settings/invoice")
def update_settings_invoice(
    data: SettingsInvoiceIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        if field in ("invoice_prefix", "voucher_prefix") and isinstance(value, str):
            value = value.strip().upper()
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_INVOICE_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated invoice configuration", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.get("/api/settings/invoice/sample-pdf")
def preview_sample_invoice_pdf(b: Business = Depends(current_business), db: Session = Depends(get_db)):
    tmpl = db.get(InvoiceTemplate, b.id)
    pdf = render_sample_invoice(b, tmpl.storage_path if tmpl else None, tmpl.template_bytes if tmpl else None)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="sample-invoice-preview.pdf"'})


@app.put("/api/settings/tax")
def update_settings_tax(
    data: SettingsTaxIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_TAX_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated GST and tax defaults", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.put("/api/settings/payment")
def update_settings_payment(
    data: SettingsPaymentIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        if field == "account_number" and isinstance(value, str) and value.startswith("****"):
            continue
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_PAYMENT_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated payment and receipt configuration", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.put("/api/settings/financial-year")
def update_settings_fy(
    data: SettingsFinancialYearIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    prev = {"active_financial_year": s.active_financial_year, "locked_until_date": str(s.locked_until_date)}
    s.active_financial_year = data.active_financial_year.strip()
    s.fy_start_month = data.fy_start_month
    s.fy_start_day = data.fy_start_day
    s.currency = data.currency.strip().upper()
    s.date_format = data.date_format
    s.number_format = data.number_format
    s.decimal_precision = data.decimal_precision
    s.locked_until_date = data.locked_until_date
    s.closed_financial_years = json.dumps([x.strip() for x in data.closed_financial_years if x.strip()])
    log_audit(
        db, b.id, actor, "SETTINGS_FY_UPDATED", "BUSINESS_SETTINGS", b.id,
        f"Updated financial year & accounting lock settings (FY {s.active_financial_year})",
        previous_values=prev,
        new_values=data.model_dump(),
    )
    db.commit()
    return {"saved": True}


@app.put("/api/settings/notifications")
def update_settings_notifications(
    data: SettingsNotificationsIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_NOTIFICATIONS_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated notification and alert preferences")
    db.commit()
    return {"saved": True}


@app.put("/api/settings/appearance")
def update_settings_appearance(
    data: ThemePreferenceIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    s.theme_mode = data.theme_mode
    log_audit(db, b.id, actor, "SETTINGS_APPEARANCE_UPDATED", "BUSINESS_SETTINGS", b.id, f"Updated theme mode ({data.theme_mode})")
    db.commit()
    return {"saved": True, "theme_mode": s.theme_mode}


@app.get("/api/settings/security")
def get_security_overview(
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    q = db.query(LoginEvent).filter(or_(LoginEvent.business_id == b.id, LoginEvent.user_id == user.id))
    events = q.order_by(LoginEvent.id.desc()).limit(30).all()
    return {
        "session_timeout_minutes": s.session_timeout_minutes,
        "two_factor_ready": s.two_factor_ready,
        "recovery_email": s.recovery_email or "",
        "token_version": user.token_version,
        "login_events": [
            {
                "id": ev.id,
                "email": ev.email,
                "success": ev.success,
                "ip_address": ev.ip_address,
                "failure_reason": ev.failure_reason,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in events
        ],
    }


@app.put("/api/settings/security")
def update_settings_security(
    data: SettingsSecurityIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    s = _get_or_create_settings(db, b)
    s.session_timeout_minutes = data.session_timeout_minutes
    s.two_factor_ready = data.two_factor_ready
    s.recovery_email = data.recovery_email
    log_audit(db, b.id, actor, "SETTINGS_SECURITY_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated security & session configuration", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.post("/api/settings/data/backup")
def create_data_backup(
    data: BackupRequestIn,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    filename, content, encrypted, checksum = export_business_backup(db, b, passphrase=data.passphrase, label="Manual Backup", user_id=actor.id)
    log_audit(db, b.id, actor, "DATA_BACKUP_CREATED", "BACKUP", b.id, f"Created & downloaded {'encrypted ' if encrypted else ''}backup ({checksum[:12]})", commit=True)
    return Response(
        content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/settings/data/backups")
def get_backups_list(
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return list_business_backups(db, b.id)


@app.get("/api/settings/data/backups/{backup_id}/download")
def download_saved_backup(
    backup_id: int,
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    rec = db.query(BusinessBackup).filter_by(id=backup_id, business_id=b.id).first()
    if not rec:
        raise HTTPException(404, "Backup snapshot not found")
    ext = "enc.json" if rec.encrypted else "json"
    fname = f"jobills-backup-{rec.id}.{ext}"
    return Response(rec.snapshot_bytes, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.post("/api/settings/data/verify-integrity")
def verify_data_integrity_endpoint(
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    res = verify_invoice_and_data_integrity(db, b.id)
    log_audit(db, b.id, actor, "DATA_INTEGRITY_VERIFIED", "BACKUP", b.id, f"Verified {res['issued_invoices']} issued invoices ({len(res['issues'])} issues)", commit=True)
    return res


@app.post("/api/settings/data/restore")
async def restore_data_backup(
    file: UploadFile = File(...),
    confirm: bool = Form(False),
    passphrase: str = Form(""),
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    if not confirm:
        raise HTTPException(422, "Confirmation flag is required before restoring backup data")
    content = await file.read()
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(422, "Backup file exceeds 25 MB limit")
    result = restore_business_backup(db, b, content, passphrase=passphrase or None)
    log_audit(db, b.id, actor, "DATA_BACKUP_RESTORED", "BACKUP", b.id, f"Restored master data from backup ({file.filename})", new_values=result, commit=True)
    return result


@app.get("/api/settings/data/export/{kind}")
def export_data_csv(
    kind: str,
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    k = kind.lower().strip()
    if k == "invoices":
        csv_text = export_invoices_csv(db, b.id)
    elif k == "customers":
        csv_text = export_customers_csv(db, b.id)
    elif k == "payments":
        csv_text = export_payments_csv(db, b.id)
    else:
        raise HTTPException(422, "Export kind must be invoices, customers, or payments")
    log_audit(db, b.id, actor, "DATA_EXPORTED", k.upper(), None, f"Exported {k} CSV", commit=True)
    return Response(csv_text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{k}-export.csv"'})


@app.post("/api/settings/data/import/customers")
async def import_customers_endpoint(
    file: UploadFile = File(...),
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    raw = await file.read()
    try:
        text_data = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV must be UTF-8 encoded")
    res = import_customers_csv(db, b.id, text_data)
    log_audit(db, b.id, actor, "DATA_IMPORTED", "CUSTOMER", None, f"Imported customers CSV: {res['created']} created, {res['skipped']} skipped", commit=True)
    return res


@app.post("/api/settings/data/import/products")
async def import_products_endpoint(
    file: UploadFile = File(...),
    actor: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    raw = await file.read()
    try:
        text_data = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV must be UTF-8 encoded")
    res = import_products_csv(db, b.id, text_data)
    log_audit(db, b.id, actor, "DATA_IMPORTED", "PRODUCT", None, f"Imported products CSV: {res['created']} created, {res['skipped']} skipped", commit=True)
    return res


@app.get("/api/settings/audit-logs")
def list_audit_logs(
    entity_type: str = "",
    action: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=5, le=100),
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    aq = db.query(AuditLog).filter_by(business_id=b.id)
    if entity_type.strip():
        aq = aq.filter(AuditLog.entity_type == entity_type.strip().upper())
    if action.strip():
        aq = aq.filter(AuditLog.action.ilike(f"%{action.strip()}%"))
    total = aq.count()
    rows = aq.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "user_email": r.user_email,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "details": r.details,
                "previous_values": r.previous_values,
                "new_values": r.new_values,
                "ip_address": r.ip_address,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@app.post("/api/settings/feedback")
def submit_feedback(
    data: FeedbackIn,
    user: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    entry = FeedbackEntry(
        app_business_id=b.id,
        app_user_id=user.id,
        user_email=user.email,
        business_name=b.name,
        category=data.category.strip(),
        rating=data.rating,
        subject=data.subject.strip(),
        message=data.message.strip(),
    )
    platform_db.add(entry)
    platform_db.commit()
    platform_db.refresh(entry)
    log_audit(db, b.id, user, "FEEDBACK_SUBMITTED", "FEEDBACK", entry.id, f"[{data.category}] {data.subject}", commit=True)
    support_email = get_settings().support_email
    send_email_best_effort(
        support_email,
        f"[Jobills Feedback] {data.subject} ({data.rating}/5)",
        f"<p><strong>From:</strong> {user.full_name} ({user.email}) — {b.name}</p><p><strong>Category:</strong> {data.category} · <strong>Rating:</strong> {data.rating}/5</p><p>{data.message}</p>",
        f"From: {user.full_name} ({user.email}) - {b.name}\nCategory: {data.category} ({data.rating}/5)\n\n{data.message}",
    )
    return {"id": entry.id, "submitted": True}


@app.get("/api/settings/feedback")
def list_my_feedback(
    _: User = Depends(require_roles(UserRole.DEVELOPER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    platform_db: Session = Depends(get_platform_db),
):
    rows = (
        platform_db.query(FeedbackEntry)
        .filter_by(app_business_id=b.id)
        .order_by(FeedbackEntry.id.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": r.id,
            "category": r.category,
            "rating": r.rating,
            "subject": r.subject,
            "message": r.message,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
