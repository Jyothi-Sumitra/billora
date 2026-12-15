from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
import re
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from app.api.deps import current_business, current_user, require_roles
from app.core.config import get_settings
from app.core.database import Base, engine, get_db
from app.core.security import (
    check_login_rate_limit,
    clear_failed_logins,
    create_access_token,
    hash_password,
    record_failed_login,
    verify_password,
)
from app.models import (
    Business,
    BusinessSettings,
    Customer,
    CustomerTransaction,
    FinancialAdjustment,
    Invoice,
    InvoiceStatus,
    InvoiceTemplate,
    OpeningBalance,
    PaymentAllocation,
    PaymentReceipt,
    PaymentStatus,
    Product,
    User,
    UserRole,
    VoucherSeries,
    VoucherSeriesKind,
)
from app.pdf.invoice import render_invoice
from app.pdf.statement import render_statement_csv, render_statement_pdf
from app.schemas import (
    BusinessIn,
    ChangePasswordIn,
    CustomerIn,
    CustomerOut,
    FinancialAdjustmentIn,
    InvoiceCancelIn,
    InvoiceIn,
    OpeningBalanceIn,
    OpeningBalanceOut,
    PaymentIn,
    PaymentPreviewIn,
    PaymentReceiptOut,
    PaymentReverseIn,
    PaymentUpdateIn,
    ProductIn,
    ProductOut,
    RegisterIn,
    TokenOut,
    UserCreateIn,
    UserOut,
    UserResetPasswordIn,
    UserUpdateIn,
    VoucherSeriesIn,
    VoucherSeriesOut,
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
    stmts = [
        "DO $$ BEGIN CREATE TYPE userrole AS ENUM ('OWNER', 'ADMIN', 'ACCOUNTANT', 'STAFF', 'VIEWER'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS business_id INTEGER REFERENCES businesses(id);",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS role userrole NOT NULL DEFAULT 'OWNER';",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS created_by INTEGER REFERENCES users(id);",
        "CREATE INDEX IF NOT EXISTS ix_users_business_id ON users (business_id);",
        "ALTER TABLE invoice_templates ADD COLUMN IF NOT EXISTS template_bytes BYTEA;",
        "UPDATE users u SET business_id = b.id, role = 'OWNER' FROM businesses b WHERE b.owner_id = u.id AND u.business_id IS NULL;",
    ]
    with engine.begin() as conn:
        for sql in stmts:
            conn.execute(text(sql))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        Base.metadata.create_all(bind=engine)
        _ensure_postgres_user_columns()
    except Exception:
        pass
    yield


app = FastAPI(title="Billora API", version="0.2.0", lifespan=lifespan)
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


@app.post("/api/auth/register", response_model=TokenOut)
def register(data: RegisterIn, db: Session = Depends(get_db)):
    if db.query(User).filter_by(email=data.email.lower()).first():
        raise HTTPException(409, "Email already registered")
    u = User(
        email=data.email.lower(),
        full_name=data.full_name.strip(),
        password_hash=hash_password(data.password),
        role=UserRole.OWNER,
        active=True,
        token_version=1,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return TokenOut(access_token=create_access_token(str(u.id), u.token_version, u.role.value))


@app.post("/api/auth/login", response_model=TokenOut)
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    email = form.username.lower().strip()
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{email}"
    check_login_rate_limit(rate_key)

    u = db.query(User).filter_by(email=email).first()
    if not u or not verify_password(form.password, u.password_hash):
        record_failed_login(rate_key)
        raise HTTPException(401, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"})
    if not u.active:
        raise HTTPException(403, "User account has been deactivated. Contact your business administrator.")

    clear_failed_logins(rate_key)
    u.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return TokenOut(access_token=create_access_token(str(u.id), u.token_version, u.role.value))


@app.get("/api/auth/me", response_model=UserOut)
def auth_me(user: User = Depends(current_user)):
    return user


@app.post("/api/auth/change-password", response_model=TokenOut)
def change_password(data: ChangePasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(data.new_password)
    user.token_version += 1
    db.commit()
    return TokenOut(access_token=create_access_token(str(user.id), user.token_version, user.role.value))


@app.post("/api/business")
def create_business(data: BusinessIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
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
    user.role = UserRole.OWNER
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
    if target.role == UserRole.OWNER:
        if new_role is not None and new_role != UserRole.OWNER:
            raise HTTPException(403, "Cannot change the OWNER role")
        if new_active is False:
            raise HTTPException(403, "Cannot deactivate the OWNER account")
        if actor.id != target.id:
            raise HTTPException(403, "Only the OWNER can manage the OWNER account")
    if new_role == UserRole.OWNER and target.role != UserRole.OWNER:
        raise HTTPException(403, "Cannot promote a user to OWNER")
    if actor.role == UserRole.ADMIN:
        if target.role in (UserRole.OWNER, UserRole.ADMIN) and target.id != actor.id:
            raise HTTPException(403, "ADMIN cannot modify OWNER or another ADMIN user")
        if new_role == UserRole.ADMIN and target.role != UserRole.ADMIN:
            raise HTTPException(403, "Only OWNER can assign the ADMIN role")


@app.get("/api/users", response_model=list[UserOut])
def list_users(
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN)),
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
    actor: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    if data.role == UserRole.OWNER:
        raise HTTPException(403, "Cannot create another OWNER account")
    if actor.role == UserRole.ADMIN and data.role == UserRole.ADMIN:
        raise HTTPException(403, "Only OWNER can create ADMIN accounts")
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
        token_version=1,
        created_by=actor.id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@app.put("/api/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdateIn,
    actor: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN)),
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
    db.commit()
    db.refresh(target)
    return target


@app.post("/api/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    data: UserResetPasswordIn,
    actor: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN)),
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
    db.commit()
    return {"updated": True, "id": target.id}


@app.get("/api/dashboard")
def dashboard(
    period: str = "fy",
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    chart_range: str = "fy",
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
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN)),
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
def get_template(b: Business = Depends(current_business), db: Session = Depends(get_db)):
    t = db.get(InvoiceTemplate, b.id)
    return {"uploaded": bool(t), "filename": t.original_filename if t else None, "mode": "custom" if t else "billora-default"}


@app.post("/api/business/template")
async def upload_template(
    file: UploadFile = File(...),
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN)),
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
    db.commit()
    return {"uploaded": True, "filename": file.filename, "mode": "custom"}


@app.get("/api/products", response_model=list[ProductOut])
def products(q: str = "", b: Business = Depends(current_business), db: Session = Depends(get_db)):
    return db.query(Product).filter(Product.business_id == b.id, Product.name.ilike(f"%{q}%")).order_by(Product.name).all()


@app.post("/api/products", response_model=ProductOut)
def add_product(
    data: ProductIn,
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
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
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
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
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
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
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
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
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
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
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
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
    _: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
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
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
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
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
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
def customer_outstanding_invoices(customer_id: int, b: Business = Depends(current_business), db: Session = Depends(get_db)):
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
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return {"id": create_draft(db, b, data, user=user).id}


@app.post("/api/invoices/{invoice_id}/issue")
def issue_invoice(
    invoice_id: int,
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT, UserRole.STAFF)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    i = issue(db, b, invoice_id, user=user)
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
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    i = cancel_invoice(db, b, invoice_id, data.reason, user=user)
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
def preview_payment(data: PaymentPreviewIn, b: Business = Depends(current_business), db: Session = Depends(get_db)):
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
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return record_payment(db=db, business=b, data=data, user=user)


@app.put("/api/payments/{payment_id}", response_model=PaymentReceiptOut)
def edit_payment(
    payment_id: int,
    data: PaymentUpdateIn,
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return update_payment(db=db, business=b, payment_id=payment_id, data=data, user=user)


@app.get("/api/payments")
def list_payments(
    customer_id: int | None = None,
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
def get_payment_detail(payment_id: int, b: Business = Depends(current_business), db: Session = Depends(get_db)):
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
    user: User = Depends(require_roles(UserRole.OWNER, UserRole.ADMIN, UserRole.ACCOUNTANT)),
    b: Business = Depends(current_business),
    db: Session = Depends(get_db),
):
    return reverse_payment(db=db, business=b, payment_id=payment_id, reason=data.reason, user=user)


@app.get("/api/reports/outstanding")
def outstanding_report(
    area: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    include_inactive: bool = True,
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
