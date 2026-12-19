import enum
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, ForeignKeyConstraint, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class InvoiceStatus(str, enum.Enum):
    DRAFT = "draft"
    ISSUED = "issued"
    CANCELLED = "cancelled"


class UserRole(str, enum.Enum):
    DEVELOPER = "DEVELOPER"
    ADMIN = "ADMIN"
    ACCOUNTANT = "ACCOUNTANT"


class VoucherSeriesKind(str, enum.Enum):
    INVOICE = "INVOICE"
    BR = "BR"
    CR = "CR"
    ADV = "ADV"
    ADJ = "ADJ"


class BalanceType(str, enum.Enum):
    DR = "DR"
    CR = "CR"


class PaymentMode(str, enum.Enum):
    CASH = "CASH"
    BANK_TRANSFER = "BANK_TRANSFER"
    UPI = "UPI"
    CHEQUE = "CHEQUE"
    OTHER = "OTHER"


class PaymentStatus(str, enum.Enum):
    RECORDED = "RECORDED"
    REVERSED = "REVERSED"


class SettlementStatus(str, enum.Enum):
    PARTIAL = "PARTIAL"
    FULL_SETTLEMENT = "FULL_SETTLEMENT"
    OVERPAYMENT_SPLIT = "OVERPAYMENT_SPLIT"
    ADVANCE = "ADVANCE"


class TransactionEntryType(str, enum.Enum):
    OPENING_BALANCE = "OPENING_BALANCE"
    INVOICE = "INVOICE"
    PAYMENT = "PAYMENT"
    ADVANCE = "ADVANCE"
    ADJUSTMENT = "ADJUSTMENT"
    REVERSAL = "REVERSAL"


class AdjustmentType(str, enum.Enum):
    OPENING_BALANCE_ADJUSTMENT = "OPENING_BALANCE_ADJUSTMENT"
    INVOICE_CANCELLATION = "INVOICE_CANCELLATION"
    PAYMENT_REVERSAL = "PAYMENT_REVERSAL"
    MANUAL_ADJUSTMENT = "MANUAL_ADJUSTMENT"


class BusinessStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    ARCHIVED = "ARCHIVED"


class MembershipRole(str, enum.Enum):
    ADMIN = "ADMIN"
    ACCOUNTANT = "ACCOUNTANT"


class MembershipStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    DEACTIVATED = "DEACTIVATED"
    REVOKED = "REVOKED"


class InvitationStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    SEND_FAILED = "SEND_FAILED"


class SubscriptionStatus(str, enum.Enum):
    TRIALING = "TRIALING"
    ACTIVE = "ACTIVE"
    PAST_DUE = "PAST_DUE"
    SUSPENDED = "SUSPENDED"
    CANCELLED = "CANCELLED"
    LEGACY_EXEMPT = "LEGACY_EXEMPT"


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(150))
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True, nullable=True)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.ADMIN)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    auth_provider: Mapped[str] = mapped_column(String(30), default="email")
    email_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    google_sub: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, default=1)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    business: Mapped["Business|None"] = relationship(
        back_populates="owner",
        uselist=False,
        foreign_keys="Business.owner_id",
    )


class Business(Base):
    __tablename__ = "businesses"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    slug: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    gstin: Mapped[str | None] = mapped_column(String(15))
    address: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(80))
    state_code: Mapped[str] = mapped_column(String(2))
    phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(255))
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    registration_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    business_type: Mapped[str | None] = mapped_column(String(80), nullable=True, default="Manufacturing")
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pincode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    logo_path: Mapped[str | None] = mapped_column(String(500))
    logo_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    logo_mime: Mapped[str | None] = mapped_column(String(80), nullable=True)
    signature_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    signature_mime: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[BusinessStatus] = mapped_column(Enum(BusinessStatus), default=BusinessStatus.ACTIVE)
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    owner = relationship("User", back_populates="business", foreign_keys=[owner_id])
    settings = relationship("BusinessSettings", back_populates="business", uselist=False, cascade="all, delete-orphan")
    products = relationship("Product", back_populates="business")
    customers = relationship("Customer", back_populates="business")


class BusinessSettings(Base):
    __tablename__ = "business_settings"
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), primary_key=True)
    bank_name: Mapped[str | None] = mapped_column(String(150))
    account_number: Mapped[str | None] = mapped_column(String(80))
    account_holder_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    ifsc_code: Mapped[str | None] = mapped_column(String(20))
    branch: Mapped[str | None] = mapped_column(String(150))
    invoice_prefix: Mapped[str] = mapped_column(String(20), default="INV")
    next_invoice_number: Mapped[int] = mapped_column(Integer, default=1)
    invoice_type: Mapped[str] = mapped_column(String(20), default="CREDIT")
    manual_numbering: Mapped[bool] = mapped_column(Boolean, default=False)
    fy_numbering: Mapped[bool] = mapped_column(Boolean, default=True)
    terms: Mapped[str | None] = mapped_column(Text)
    default_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_payment_terms: Mapped[str | None] = mapped_column(String(150), nullable=True)
    default_due_days: Mapped[int] = mapped_column(Integer, default=30)
    invoice_footer: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_page_size: Mapped[str] = mapped_column(String(20), default="A4")
    pdf_filename_format: Mapped[str] = mapped_column(String(120), default="{number}")
    invoice_layout: Mapped[str] = mapped_column(String(40), default="standard")
    show_dc_fields: Mapped[bool] = mapped_column(Boolean, default=True)
    show_transport_fields: Mapped[bool] = mapped_column(Boolean, default=True)
    show_bank_details: Mapped[bool] = mapped_column(Boolean, default=True)
    show_signature: Mapped[bool] = mapped_column(Boolean, default=True)
    default_place_of_supply: Mapped[str | None] = mapped_column(String(150))
    gst_registration_type: Mapped[str] = mapped_column(String(40), default="REGULAR")
    default_gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("18.00"))
    default_hsn_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tax_inclusive_pricing: Mapped[bool] = mapped_column(Boolean, default=False)
    reverse_charge_applicable: Mapped[bool] = mapped_column(Boolean, default=False)
    rounding_mode: Mapped[str] = mapped_column(String(30), default="ROUND_HALF_UP")
    gst_invoice_format: Mapped[str] = mapped_column(String(40), default="TAX_INVOICE")
    upi_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    upi_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cash_account_name: Mapped[str] = mapped_column(String(150), default="Cash in Hand")
    cheque_favouring: Mapped[str | None] = mapped_column(String(150), nullable=True)
    supported_payment_modes: Mapped[str] = mapped_column(String(200), default="CASH,BANK_TRANSFER,UPI,CHEQUE,OTHER")
    default_payment_mode: Mapped[str] = mapped_column(String(30), default="BANK_TRANSFER")
    payment_receipt_format: Mapped[str] = mapped_column(String(40), default="STANDARD")
    require_payment_reference: Mapped[bool] = mapped_column(Boolean, default=False)
    payment_narration_template: Mapped[str | None] = mapped_column(String(255), nullable=True)
    allow_customer_advance: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_allocate_fifo: Mapped[bool] = mapped_column(Boolean, default=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    voucher_prefix: Mapped[str] = mapped_column(String(20), default="GST")
    active_financial_year: Mapped[str] = mapped_column(String(10), default="26-27")
    voucher_padding: Mapped[int] = mapped_column(Integer, default=0)
    fy_start_month: Mapped[int] = mapped_column(Integer, default=4)
    fy_start_day: Mapped[int] = mapped_column(Integer, default=1)
    date_format: Mapped[str] = mapped_column(String(20), default="DD-MM-YYYY")
    number_format: Mapped[str] = mapped_column(String(20), default="INDIAN")
    decimal_precision: Mapped[int] = mapped_column(Integer, default=2)
    locked_until_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    closed_financial_years: Mapped[str | None] = mapped_column(Text, nullable=True)
    notify_invoice_created: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_payment_received: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_overdue_invoices: Mapped[bool] = mapped_column(Boolean, default=True)
    overdue_alert_days: Mapped[int] = mapped_column(Integer, default=30)
    notify_outstanding_balance: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_payment_reminders: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_backup_completion: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_security_alerts: Mapped[bool] = mapped_column(Boolean, default=True)
    email_provider: Mapped[str | None] = mapped_column(String(60), nullable=True)
    email_sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    whatsapp_provider: Mapped[str | None] = mapped_column(String(60), nullable=True)
    whatsapp_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    whatsapp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    theme_mode: Mapped[str] = mapped_column(String(20), default="light")
    accent_color: Mapped[str] = mapped_column(String(20), default="#175ea8")
    sidebar_collapsed: Mapped[bool] = mapped_column(Boolean, default=False)
    language: Mapped[str] = mapped_column(String(10), default="en")
    currency_display: Mapped[str] = mapped_column(String(10), default="₹")
    default_dashboard_period: Mapped[str] = mapped_column(String(20), default="fy")
    table_density: Mapped[str] = mapped_column(String(20), default="comfortable")
    default_landing_page: Mapped[str] = mapped_column(String(40), default="/dashboard")
    invoice_preview_zoom: Mapped[int] = mapped_column(Integer, default=100)
    session_timeout_minutes: Mapped[int] = mapped_column(Integer, default=480)
    two_factor_ready: Mapped[bool] = mapped_column(Boolean, default=False)
    recovery_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    auto_backup_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_backup_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    business = relationship("Business", back_populates="settings")


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (Index("ix_products_business_name", "business_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    hsn_code: Mapped[str | None] = mapped_column(String(20))
    product_type: Mapped[str | None] = mapped_column(String(60))
    unit: Mapped[str] = mapped_column(String(20), default="Nos")
    default_rate: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    business = relationship("Business", back_populates="products")


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("id", "business_id", name="uq_customers_id_biz"),
        Index("ix_customers_business_name", "business_id", "company_name"),
        Index("ix_customers_business_area", "business_id", "area"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    company_name: Mapped[str] = mapped_column(String(200))
    billing_address: Mapped[str] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(String(15))
    state: Mapped[str] = mapped_column(String(80))
    state_code: Mapped[str] = mapped_column(String(2))
    area: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime)
    business = relationship("Business", back_populates="customers")


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("id", "business_id", name="uq_invoices_id_biz"),
        UniqueConstraint("business_id", "number", name="uq_invoice_business_number"),
        Index("ix_invoices_business_status", "business_id", "status"),
        Index("ix_invoices_business_fy_date", "business_id", "financial_year", "issue_date"),
        Index("ix_invoices_biz_status_created", "business_id", "status", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    number: Mapped[str | None] = mapped_column(String(50))
    financial_year: Mapped[str | None] = mapped_column(String(10), index=True)
    voucher_type: Mapped[str | None] = mapped_column(String(40), index=True)
    voucher_number: Mapped[str | None] = mapped_column(String(40))
    issue_date: Mapped[date] = mapped_column(Date, default=date.today)
    status: Mapped[InvoiceStatus] = mapped_column(Enum(InvoiceStatus), default=InvoiceStatus.DRAFT)
    customer_snapshot: Mapped[str] = mapped_column(Text)
    business_snapshot: Mapped[str] = mapped_column(Text)
    place_of_supply: Mapped[str] = mapped_column(String(150))
    dc_number: Mapped[str | None] = mapped_column(String(60))
    dc_date: Mapped[date | None] = mapped_column(Date)
    lr_number: Mapped[str | None] = mapped_column(String(60))
    transport: Mapped[str | None] = mapped_column(String(150))
    vehicle_number: Mapped[str | None] = mapped_column(String(40))
    delivery_place: Mapped[str | None] = mapped_column(String(150))
    taxable_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    cgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    sgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    igst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    grand_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    amount_words: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    issued_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    items = relationship(
        "InvoiceItem",
        back_populates="invoice",
        cascade="all, delete-orphan",
        primaryjoin="Invoice.id == InvoiceItem.invoice_id",
        foreign_keys="[InvoiceItem.invoice_id]",
    )


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["invoice_id", "business_id"],
            ["invoices.id", "invoices.business_id"],
            name="fk_invoice_item_invoice_biz",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    product_snapshot: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    hsn_code: Mapped[str | None] = mapped_column(String(20))
    unit: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    rate: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    invoice = relationship(
        "Invoice",
        back_populates="items",
        primaryjoin="Invoice.id == InvoiceItem.invoice_id",
        foreign_keys="[InvoiceItem.invoice_id]",
    )


class InvoiceTemplate(Base):
    __tablename__ = "invoice_templates"
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), primary_key=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_path: Mapped[str] = mapped_column(String(500))
    template_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class VoucherSeries(Base):
    __tablename__ = "voucher_series"
    __table_args__ = (
        UniqueConstraint("business_id", "series_kind", "prefix", "financial_year", name="uq_voucher_series_biz_kind_prefix_fy"),
        Index("ix_voucher_series_biz_kind_fy", "business_id", "series_kind", "financial_year"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    series_kind: Mapped[VoucherSeriesKind] = mapped_column(Enum(VoucherSeriesKind))
    prefix: Mapped[str] = mapped_column(String(20))
    financial_year: Mapped[str] = mapped_column(String(10), default="ALL")
    starting_number: Mapped[int] = mapped_column(Integer, default=1)
    next_number: Mapped[int] = mapped_column(Integer, default=1)
    padding: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class OpeningBalance(Base):
    __tablename__ = "opening_balances"
    __table_args__ = (
        UniqueConstraint("business_id", "customer_id", name="uq_opening_balance_biz_customer"),
        ForeignKeyConstraint(
            ["customer_id", "business_id"],
            ["customers.id", "customers.business_id"],
            name="fk_opening_bal_cust_biz",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    balance_type: Mapped[BalanceType] = mapped_column(Enum(BalanceType))
    effective_date: Mapped[date] = mapped_column(Date)
    financial_year: Mapped[str] = mapped_column(String(10))
    narration: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PaymentReceipt(Base):
    __tablename__ = "payment_receipts"
    __table_args__ = (
        UniqueConstraint("id", "business_id", name="uq_payment_receipts_id_biz"),
        UniqueConstraint("business_id", "voucher_type", "voucher_number", name="uq_payment_biz_voucher"),
        UniqueConstraint("business_id", "idempotency_key", name="uq_payment_biz_idempotency"),
        ForeignKeyConstraint(
            ["customer_id", "business_id"],
            ["customers.id", "customers.business_id"],
            name="fk_payment_cust_biz",
        ),
        Index("ix_payment_biz_cust_date", "business_id", "customer_id", "receipt_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    receipt_date: Mapped[date] = mapped_column(Date, index=True)
    financial_year: Mapped[str] = mapped_column(String(10), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    payment_mode: Mapped[PaymentMode] = mapped_column(Enum(PaymentMode))
    account_name: Mapped[str] = mapped_column(String(150))
    transaction_reference: Mapped[str | None] = mapped_column(String(150))
    narration: Mapped[str | None] = mapped_column(Text)
    voucher_type: Mapped[str] = mapped_column(String(40), index=True)
    voucher_number: Mapped[str] = mapped_column(String(40))
    settlement_status: Mapped[SettlementStatus] = mapped_column(Enum(SettlementStatus))
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    excess_advance_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[PaymentStatus] = mapped_column(Enum(PaymentStatus), default=PaymentStatus.RECORDED)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reversal_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    allocations = relationship(
        "PaymentAllocation",
        back_populates="payment_receipt",
        cascade="all, delete-orphan",
        primaryjoin="PaymentReceipt.id == PaymentAllocation.payment_receipt_id",
        foreign_keys="[PaymentAllocation.payment_receipt_id]",
    )


class PaymentAllocation(Base):
    __tablename__ = "payment_allocations"
    __table_args__ = (
        UniqueConstraint("payment_receipt_id", "invoice_id", name="uq_allocation_payment_invoice"),
        ForeignKeyConstraint(
            ["payment_receipt_id", "business_id"],
            ["payment_receipts.id", "payment_receipts.business_id"],
            name="fk_alloc_payment_biz",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "business_id"],
            ["invoices.id", "invoices.business_id"],
            name="fk_alloc_invoice_biz",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    payment_receipt_id: Mapped[int] = mapped_column(ForeignKey("payment_receipts.id"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    payment_receipt = relationship(
        "PaymentReceipt",
        back_populates="allocations",
        primaryjoin="PaymentReceipt.id == PaymentAllocation.payment_receipt_id",
        foreign_keys="[PaymentAllocation.payment_receipt_id]",
    )
    invoice = relationship(
        "Invoice",
        primaryjoin="Invoice.id == PaymentAllocation.invoice_id",
        foreign_keys="[PaymentAllocation.invoice_id]",
    )


class FinancialAdjustment(Base):
    __tablename__ = "financial_adjustments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id", "business_id"],
            ["customers.id", "customers.business_id"],
            name="fk_fin_adj_cust_biz",
        ),
        Index("ix_fin_adj_biz_cust_date", "business_id", "customer_id", "adjustment_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    adjustment_date: Mapped[date] = mapped_column(Date, index=True)
    financial_year: Mapped[str] = mapped_column(String(10))
    adjustment_type: Mapped[AdjustmentType] = mapped_column(Enum(AdjustmentType))
    debit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    voucher_type: Mapped[str] = mapped_column(String(40))
    voucher_number: Mapped[str] = mapped_column(String(40))
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class CustomerTransaction(Base):
    __tablename__ = "customer_transactions"
    __table_args__ = (
        Index("ix_cust_txn_ledger", "business_id", "customer_id", "transaction_date", "id"),
        Index("ix_cust_txn_biz_fy", "business_id", "financial_year"),
        UniqueConstraint("business_id", "voucher_type", "voucher_number", "entry_type", name="uq_cust_txn_biz_voucher_entry"),
        UniqueConstraint("business_id", "source_type", "source_id", "entry_type", name="uq_cust_txn_biz_source_entry"),
        ForeignKeyConstraint(
            ["customer_id", "business_id"],
            ["customers.id", "customers.business_id"],
            name="fk_cust_txn_cust_biz",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "business_id"],
            ["invoices.id", "invoices.business_id"],
            name="fk_cust_txn_invoice_biz",
        ),
        ForeignKeyConstraint(
            ["payment_receipt_id", "business_id"],
            ["payment_receipts.id", "payment_receipts.business_id"],
            name="fk_cust_txn_payment_biz",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    transaction_date: Mapped[date] = mapped_column(Date, index=True)
    financial_year: Mapped[str] = mapped_column(String(10), index=True)
    entry_type: Mapped[TransactionEntryType] = mapped_column(Enum(TransactionEntryType))
    voucher_type: Mapped[str] = mapped_column(String(40), index=True)
    voucher_number: Mapped[str] = mapped_column(String(40))
    debit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    narration: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[int] = mapped_column(Integer)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), index=True)
    payment_receipt_id: Mapped[int | None] = mapped_column(ForeignKey("payment_receipts.id"), index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_biz_created", "business_id", "created_at"),
        Index("ix_audit_logs_biz_entity", "business_id", "entity_type"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True, nullable=True)
    user_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str] = mapped_column(String(60), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    details: Mapped[str] = mapped_column(Text)
    previous_values: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_values: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class LoginEvent(Base):
    __tablename__ = "login_events"
    __table_args__ = (
        Index("ix_login_events_email_created", "email", "created_at"),
        Index("ix_login_events_biz_created", "business_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True, nullable=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(150), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BusinessBackup(Base):
    __tablename__ = "business_backups"
    __table_args__ = (
        Index("ix_business_backups_biz_created", "business_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    label: Mapped[str] = mapped_column(String(120), default="Manual Snapshot")
    checksum_sha256: Mapped[str] = mapped_column(String(64))
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    record_counts: Mapped[str] = mapped_column(Text)
    snapshot_bytes: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PlatformAdmin(Base):
    """Controlled administrative registry granting platform-level Developer access."""

    __tablename__ = "platform_admins"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    mfa_enforced: Mapped[bool] = mapped_column(Boolean, default=False)
    provisioned_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Permission(Base):
    """Static catalog of business permission keys (V1 fixed sets, V2 customizable)."""

    __tablename__ = "permissions"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    category: Mapped[str] = mapped_column(String(50))
    description: Mapped[str] = mapped_column(String(255))


class RolePermission(Base):
    """Mapping from business membership role to permission keys."""

    __tablename__ = "role_permissions"
    role: Mapped[MembershipRole] = mapped_column(Enum(MembershipRole), primary_key=True)
    permission_key: Mapped[str] = mapped_column(ForeignKey("permissions.key"), primary_key=True)


class BusinessMembership(Base):
    """Per-business role & session-version assignment enabling multi-business users."""

    __tablename__ = "business_memberships"
    __table_args__ = (
        UniqueConstraint("business_id", "user_id", name="uq_membership_biz_user"),
        Index("ix_membership_user_status", "user_id", "status"),
        Index("ix_membership_biz_role_status", "business_id", "role", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[MembershipRole] = mapped_column(Enum(MembershipRole), default=MembershipRole.ACCOUNTANT)
    status: Mapped[MembershipStatus] = mapped_column(Enum(MembershipStatus), default=MembershipStatus.ACTIVE)
    membership_token_version: Mapped[int] = mapped_column(Integer, default=1)
    permission_profile: Mapped[str] = mapped_column(String(40), default="FIXED_V1")
    custom_permissions_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    invited_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BusinessInvitation(Base):
    """Single-use SHA-256 hashed invitation tokens strictly for Accountant onboarding."""

    __tablename__ = "business_invitations"
    __table_args__ = (
        CheckConstraint("role = 'ACCOUNTANT'", name="ck_invitation_accountant_only"),
        Index(
            "uq_invite_biz_email_pending",
            "business_id",
            func.lower(text("email")),
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
            sqlite_where=text("status = 'PENDING'"),
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    role: Mapped[MembershipRole] = mapped_column(Enum(MembershipRole), default=MembershipRole.ACCOUNTANT)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[InvitationStatus] = mapped_column(Enum(InvitationStatus), default=InvitationStatus.PENDING, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    invited_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    accepted_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resent_count: Mapped[int] = mapped_column(Integer, default=0)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class UserSession(Base):
    """Per-context session registry allowing independent revocation per business or global user."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_biz", "user_id", "business_id"),
    )
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), nullable=True, index=True)
    context_type: Mapped[str] = mapped_column(String(20), default="BUSINESS")
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SupportAccessSession(Base):
    """Explicit, time-boxed read-only Developer support access grant for a specific business."""

    __tablename__ = "support_access_sessions"
    __table_args__ = (
        Index("ix_support_access_dev_biz", "developer_user_id", "business_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    developer_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    reason: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SubscriptionPlan(Base):
    """SaaS subscription plan catalog & configurable entitlements (no payment gateway required)."""

    __tablename__ = "subscription_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_inr_monthly: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    price_inr_yearly: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    trial_days: Mapped[int] = mapped_column(Integer, default=14)
    grace_period_days: Mapped[int] = mapped_column(Integer, default=7)
    max_users: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_invoices_per_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_customers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_products: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_storage_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    features_json: Mapped[str] = mapped_column(Text, default="{}")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BusinessSubscription(Base):
    """Active/trial/grace/legacy-exempt subscription assignment per business."""

    __tablename__ = "business_subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), unique=True, index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("subscription_plans.id"), index=True)
    status: Mapped[SubscriptionStatus] = mapped_column(Enum(SubscriptionStatus), default=SubscriptionStatus.LEGACY_EXEMPT)
    billing_cycle: Mapped[str] = mapped_column(String(20), default="MONTHLY")
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    grace_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    past_due_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SubscriptionNotificationLog(Base):
    """Deduplicated subscription & entitlement warning email log per business."""

    __tablename__ = "subscription_notifications"
    __table_args__ = (
        UniqueConstraint("business_id", "dedup_key", name="uq_sub_notif_biz_dedup"),
        Index("ix_sub_notif_biz_type", "business_id", "notification_type"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    notification_type: Mapped[str] = mapped_column(String(40), index=True)
    dedup_key: Mapped[str] = mapped_column(String(120))
    recipient_email: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SubscriptionHistory(Base):
    """Append-only subscription lifecycle audit history."""

    __tablename__ = "subscription_history"
    __table_args__ = (
        Index("ix_sub_hist_biz_created", "business_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("subscription_plans.id"))
    event_type: Mapped[str] = mapped_column(String(40))
    billing_cycle: Mapped[str | None] = mapped_column(String(20), nullable=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payment_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SubscriptionPaymentRequest(Base):
    """Business Admin plan selection & manual payment submission awaiting Developer verification."""

    __tablename__ = "subscription_payment_requests"
    __table_args__ = (
        Index("ix_sub_pay_req_biz_status", "business_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    plan_id: Mapped[int] = mapped_column(ForeignKey("subscription_plans.id"))
    billing_cycle: Mapped[str] = mapped_column(String(20), default="MONTHLY")
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    payment_mode: Mapped[str] = mapped_column(String(30), default="UPI")
    payment_reference: Mapped[str] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
