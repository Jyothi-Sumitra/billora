from datetime import date, datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from app.core.security import validate_password_strength
from app.models import AdjustmentType, BalanceType, PaymentMode, PaymentStatus, SettlementStatus, UserRole, VoucherSeriesKind


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    full_name: str = Field(min_length=1, max_length=150)

    @field_validator("password")
    @classmethod
    def _strong_pw(cls, v: str) -> str:
        return validate_password_strength(v)


class UserCreateIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=8)
    role: UserRole = UserRole.ACCOUNTANT

    @field_validator("password")
    @classmethod
    def _strong_pw(cls, v: str) -> str:
        return validate_password_strength(v)


class UserUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    role: UserRole | None = None
    active: bool | None = None


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def _strong_pw(cls, v: str) -> str:
        return validate_password_strength(v)


class UserResetPasswordIn(BaseModel):
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def _strong_pw(cls, v: str) -> str:
        return validate_password_strength(v)


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"


class RefreshTokenIn(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=4096)


class BusinessIn(BaseModel):
    name: str
    gstin: str | None = None
    address: str
    state: str
    state_code: str = Field(pattern=r"^\d{2}$")
    phone: str | None = None
    email: EmailStr | None = None
    bank_name: str | None = None
    account_number: str | None = None
    ifsc_code: str | None = None
    branch: str | None = None
    invoice_prefix: str = "INV"
    starting_invoice_number: int = Field(default=1, ge=1)
    invoice_type: str = "CREDIT"
    terms: str | None = None
    default_place_of_supply: str | None = None


class ProductIn(BaseModel):
    name: str
    description: str | None = None
    hsn_code: str | None = None
    product_type: str | None = None
    unit: str = "Nos"
    default_rate: Decimal = Field(ge=0)
    gst_rate: Decimal = Field(ge=0, le=100)
    active: bool = True


class CustomerIn(BaseModel):
    company_name: str
    billing_address: str
    gstin: str | None = None
    state: str
    state_code: str = Field(pattern=r"^\d{2}$")
    area: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    active: bool = True


class InvoiceItemIn(BaseModel):
    product_id: int | None = None
    description: str | None = None
    use_product_description: bool = False
    hsn_code: str | None = None
    unit: str | None = None
    quantity: Decimal = Field(gt=0)
    rate: Decimal | None = Field(default=None, ge=0)
    gst_rate: Decimal | None = Field(default=None, ge=0, le=100)


class InvoiceIn(BaseModel):
    customer_id: int
    issue_date: date | None = None
    place_of_supply: str | None = None
    dc_number: str | None = None
    dc_date: date | None = None
    lr_number: str | None = None
    transport: str | None = None
    vehicle_number: str | None = None
    delivery_place: str | None = None
    items: list[InvoiceItemIn] = Field(min_length=1)


class InvoiceCancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class VoucherSeriesIn(BaseModel):
    series_kind: VoucherSeriesKind = VoucherSeriesKind.INVOICE
    prefix: str = Field(min_length=1, max_length=20)
    financial_year: str = Field(min_length=2, max_length=10)
    starting_number: int = Field(default=1, ge=1)
    padding: int = Field(default=0, ge=0, le=10)
    active: bool = True


class OpeningBalanceIn(BaseModel):
    amount: Decimal = Field(ge=0)
    balance_type: BalanceType = BalanceType.DR
    effective_date: date
    narration: str = "Opening Balance"


class FinancialAdjustmentIn(BaseModel):
    adjustment_date: date
    adjustment_type: AdjustmentType = AdjustmentType.MANUAL_ADJUSTMENT
    debit_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    credit_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    reason: str = Field(min_length=1, max_length=500)


class PaymentAllocationIn(BaseModel):
    invoice_id: int
    amount: Decimal = Field(gt=0)


class PaymentIn(BaseModel):
    customer_id: int
    receipt_date: date
    amount: Decimal = Field(gt=0)
    payment_mode: PaymentMode
    account_name: str = Field(min_length=1, max_length=150)
    transaction_reference: str | None = Field(default=None, max_length=150)
    narration: str | None = None
    allocations: list[PaymentAllocationIn] | None = None
    allocation_mode: str | None = Field(default=None, pattern=r"^(EXPLICIT|FIFO|UNALLOCATED)$")
    idempotency_key: str | None = Field(default=None, max_length=100)


class PaymentUpdateIn(BaseModel):
    receipt_date: date
    amount: Decimal = Field(gt=0)
    payment_mode: PaymentMode
    account_name: str = Field(min_length=1, max_length=150)
    transaction_reference: str | None = Field(default=None, max_length=150)
    narration: str | None = None
    allocations: list[PaymentAllocationIn] | None = None
    allocation_mode: str | None = Field(default=None, pattern=r"^(EXPLICIT|FIFO|UNALLOCATED)$")


class PaymentPreviewIn(BaseModel):
    customer_id: int
    receipt_date: date
    amount: Decimal = Field(gt=0)
    payment_mode: PaymentMode
    primary_invoice_id: int | None = None


class PaymentReverseIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProductOut(ProductIn, ORM):
    id: int


class UserOut(ORM):
    id: int
    email: EmailStr
    full_name: str
    business_id: int | None = None
    role: UserRole
    active: bool
    created_at: datetime | None = None
    last_login_at: datetime | None = None


class CustomerOut(CustomerIn, ORM):
    id: int
    deactivated_at: datetime | None = None


class VoucherSeriesOut(ORM):
    id: int
    series_kind: VoucherSeriesKind
    prefix: str
    financial_year: str
    starting_number: int
    next_number: int
    padding: int
    active: bool


class OpeningBalanceOut(ORM):
    id: int
    customer_id: int
    amount: Decimal
    balance_type: BalanceType
    effective_date: date
    financial_year: str
    narration: str


class PaymentAllocationOut(ORM):
    id: int
    invoice_id: int
    allocated_amount: Decimal


class PaymentReceiptOut(ORM):
    id: int
    customer_id: int
    receipt_date: date
    financial_year: str
    amount: Decimal
    payment_mode: PaymentMode
    account_name: str
    transaction_reference: str | None
    narration: str | None
    voucher_type: str
    voucher_number: str
    settlement_status: SettlementStatus
    allocated_amount: Decimal
    excess_advance_amount: Decimal
    status: PaymentStatus
    reversed_at: datetime | None = None
    reversal_reason: str | None = None
    allocations: list[PaymentAllocationOut] = []


class SettingsProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    gstin: str | None = Field(default=None, max_length=15)
    registration_details: str | None = None
    business_type: str | None = Field(default="Manufacturing", max_length=80)
    address: str = Field(min_length=1)
    city: str | None = Field(default=None, max_length=100)
    state: str = Field(min_length=1, max_length=80)
    state_code: str = Field(pattern=r"^\d{2}$")
    pincode: str | None = Field(default=None, max_length=10)
    phone: str | None = Field(default=None, max_length=50)
    email: EmailStr | None = None
    website: str | None = Field(default=None, max_length=255)
    bank_name: str | None = Field(default=None, max_length=150)
    account_number: str | None = Field(default=None, max_length=80)
    account_holder_name: str | None = Field(default=None, max_length=150)
    ifsc_code: str | None = Field(default=None, max_length=20)
    branch: str | None = Field(default=None, max_length=150)
    terms: str | None = None

    @field_validator("gstin")
    @classmethod
    def _val_gstin(cls, v: str | None) -> str | None:
        if not v or not v.strip():
            return None
        s = v.strip().upper()
        import re
        if not re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", s):
            raise ValueError("GSTIN must be a valid 15-character Indian GSTIN (e.g. 37AVIPV0643F1ZF)")
        return s

    @field_validator("pincode")
    @classmethod
    def _val_pin(cls, v: str | None) -> str | None:
        if not v or not v.strip():
            return None
        s = v.strip()
        import re
        if not re.match(r"^[1-9][0-9]{5}$", s):
            raise ValueError("PIN code must be 6 digits")
        return s

    @field_validator("ifsc_code")
    @classmethod
    def _val_ifsc(cls, v: str | None) -> str | None:
        if not v or not v.strip():
            return None
        s = v.strip().upper()
        import re
        if not re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", s):
            raise ValueError("IFSC must be 11 characters (e.g. SBIN0001234)")
        return s


class SettingsInvoiceIn(BaseModel):
    invoice_type: str = Field(default="CREDIT", max_length=20)
    invoice_prefix: str = Field(default="GST", min_length=1, max_length=20)
    voucher_prefix: str = Field(default="GST", min_length=1, max_length=20)
    next_invoice_number: int = Field(default=1, ge=1)
    voucher_padding: int = Field(default=0, ge=0, le=10)
    manual_numbering: bool = False
    fy_numbering: bool = True
    default_notes: str | None = None
    default_payment_terms: str | None = Field(default=None, max_length=150)
    default_due_days: int = Field(default=30, ge=0, le=365)
    invoice_footer: str | None = None
    terms: str | None = None
    pdf_page_size: str = Field(default="A4", max_length=20)
    pdf_filename_format: str = Field(default="{number}", max_length=120)
    invoice_layout: str = Field(default="standard", max_length=40)
    show_dc_fields: bool = True
    show_transport_fields: bool = True
    show_bank_details: bool = True
    show_signature: bool = True


class SettingsTaxIn(BaseModel):
    gst_registration_type: str = Field(default="REGULAR", max_length=40)
    default_gst_rate: Decimal = Field(default=Decimal("18.00"), ge=0, le=100)
    default_hsn_code: str | None = Field(default=None, max_length=20)
    default_place_of_supply: str | None = Field(default=None, max_length=150)
    tax_inclusive_pricing: bool = False
    reverse_charge_applicable: bool = False
    rounding_mode: str = Field(default="ROUND_HALF_UP", max_length=30)
    gst_invoice_format: str = Field(default="TAX_INVOICE", max_length=40)


class SettingsPaymentIn(BaseModel):
    bank_name: str | None = Field(default=None, max_length=150)
    account_number: str | None = Field(default=None, max_length=80)
    account_holder_name: str | None = Field(default=None, max_length=150)
    ifsc_code: str | None = Field(default=None, max_length=20)
    branch: str | None = Field(default=None, max_length=150)
    cash_account_name: str = Field(default="Cash in Hand", min_length=1, max_length=150)
    upi_id: str | None = Field(default=None, max_length=120)
    upi_name: str | None = Field(default=None, max_length=120)
    cheque_favouring: str | None = Field(default=None, max_length=150)
    supported_payment_modes: str = Field(default="CASH,BANK_TRANSFER,UPI,CHEQUE,OTHER", max_length=200)
    default_payment_mode: str = Field(default="BANK_TRANSFER", max_length=30)
    payment_receipt_format: str = Field(default="STANDARD", max_length=40)
    require_payment_reference: bool = False
    payment_narration_template: str | None = Field(default=None, max_length=255)
    allow_customer_advance: bool = True
    auto_allocate_fifo: bool = True


class SettingsFinancialYearIn(BaseModel):
    active_financial_year: str = Field(min_length=4, max_length=10)
    fy_start_month: int = Field(default=4, ge=1, le=12)
    fy_start_day: int = Field(default=1, ge=1, le=31)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    date_format: str = Field(default="DD-MM-YYYY", max_length=20)
    number_format: str = Field(default="INDIAN", max_length=20)
    decimal_precision: int = Field(default=2, ge=0, le=4)
    locked_until_date: date | None = None
    closed_financial_years: list[str] = []


class SettingsNotificationsIn(BaseModel):
    notify_invoice_created: bool = True
    notify_payment_received: bool = True
    notify_overdue_invoices: bool = True
    overdue_alert_days: int = Field(default=30, ge=1, le=365)
    notify_outstanding_balance: bool = True
    notify_payment_reminders: bool = False
    notify_backup_completion: bool = True
    notify_security_alerts: bool = True
    email_provider: str | None = Field(default=None, max_length=60)
    email_sender: EmailStr | None = None
    email_enabled: bool = False
    whatsapp_provider: str | None = Field(default=None, max_length=60)
    whatsapp_number: str | None = Field(default=None, max_length=30)
    whatsapp_enabled: bool = False


class SettingsAppearanceIn(BaseModel):
    theme_mode: str = Field(default="light", pattern=r"^(light|dark)$")
    accent_color: str = Field(default="#175ea8", pattern=r"^#[0-9a-fA-F]{6}$")
    sidebar_collapsed: bool = False
    language: str = Field(default="en", max_length=10)
    currency_display: str = Field(default="₹", max_length=10)
    date_format: str = Field(default="DD-MM-YYYY", max_length=20)
    number_format: str = Field(default="INDIAN", max_length=20)
    default_dashboard_period: str = Field(default="fy", max_length=20)
    table_density: str = Field(default="comfortable", pattern=r"^(comfortable|compact)$")
    default_landing_page: str = Field(default="/dashboard", max_length=40)
    invoice_preview_zoom: int = Field(default=100, ge=50, le=200)


class SettingsSecurityIn(BaseModel):
    session_timeout_minutes: int = Field(default=480, ge=15, le=10080)
    two_factor_ready: bool = False
    recovery_email: EmailStr | None = None


class BackupRequestIn(BaseModel):
    passphrase: str | None = None


class RestoreBackupIn(BaseModel):
    confirm: bool = False
    passphrase: str | None = None


class RegisterOtpVerifyIn(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=4, max_length=10)


class GoogleLoginIn(BaseModel):
    id_token: str = Field(min_length=10)


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


class PasswordResetConfirmIn(BaseModel):
    token: str = Field(min_length=10)
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def _strong_pw(cls, v: str) -> str:
        return validate_password_strength(v)


class DeleteAccountIn(BaseModel):
    confirmation_text: str = Field(min_length=1, max_length=100)
    password: str | None = None
    confirm_email: EmailStr | None = None


class FeedbackIn(BaseModel):
    category: str = Field(default="General", max_length=50)
    rating: int = Field(default=5, ge=1, le=5)
    subject: str = Field(min_length=2, max_length=200)
    message: str = Field(min_length=3, max_length=4000)


class ThemePreferenceIn(BaseModel):
    theme_mode: str = Field(default="light", pattern=r"^(light|dark)$")


class SwitchContextIn(BaseModel):
    context_type: str = Field(pattern=r"^(BUSINESS|DEVELOPER)$")
    business_id: int | None = None


class SupportSessionCreateIn(BaseModel):
    business_id: int
    reason: str = Field(min_length=5, max_length=500)
    duration_minutes: int = Field(default=30, ge=5, le=120)


class BusinessStatusUpdateIn(BaseModel):
    status: str = Field(pattern=r"^(ACTIVE|SUSPENDED|ARCHIVED)$")
    reason: str | None = Field(default=None, max_length=500)


class InvitationCreateIn(BaseModel):
    email: EmailStr


class InvitationAcceptIn(BaseModel):
    token: str = Field(min_length=20, max_length=256)
    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    password: str | None = None
    id_token: str | None = Field(default=None, min_length=10)


class PlatformAdminGrantIn(BaseModel):
    grant: bool
    notes: str | None = Field(default=None, max_length=500)


class SubscriptionPlanIn(BaseModel):
    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    price_inr_monthly: Decimal = Field(default=Decimal("0"), ge=0)
    price_inr_yearly: Decimal = Field(default=Decimal("0"), ge=0)
    trial_days: int = Field(default=14, ge=0, le=365)
    grace_period_days: int = Field(default=7, ge=0, le=90)
    max_users: int | None = Field(default=None, ge=1)
    max_invoices_per_month: int | None = Field(default=None, ge=1)
    max_customers: int | None = Field(default=None, ge=1)
    max_products: int | None = Field(default=None, ge=1)
    max_storage_mb: int | None = Field(default=None, ge=1)
    features_json: str = Field(default="{}", max_length=2000)
    active: bool = True


class BusinessSubscriptionUpdateIn(BaseModel):
    plan_code: str = Field(min_length=2, max_length=40)
    status: str = Field(pattern=r"^(TRIALING|ACTIVE|PAST_DUE|SUSPENDED|CANCELLED|LEGACY_EXEMPT)$")
    billing_cycle: str | None = Field(default=None, pattern=r"^(MONTHLY|ANNUAL|YEARLY)$")
    trial_ends_at: date | None = None
    current_period_start: date | None = None
    current_period_end: date | None = None
    grace_ends_at: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    payment_reference: str | None = Field(default=None, max_length=120)


class SubscriptionTransitionIn(BaseModel):
    action: str = Field(pattern=r"^(start_trial|extend_trial|activate|renew|reactivate|mark_past_due|set_grace|suspend|cancel|set_legacy_exempt)$")
    plan_code: str | None = Field(default=None, min_length=2, max_length=40)
    billing_cycle: str | None = Field(default=None, pattern=r"^(MONTHLY|ANNUAL|YEARLY)$")
    trial_days: int | None = Field(default=None, ge=1, le=365)
    period_days: int | None = Field(default=None, ge=1, le=3660)
    grace_days: int | None = Field(default=None, ge=1, le=90)
    notes: str | None = Field(default=None, max_length=500)
    payment_reference: str | None = Field(default=None, max_length=120)


class SubscriptionPlanRequestIn(BaseModel):
    plan_code: str = Field(min_length=2, max_length=40)
    billing_cycle: str = Field(default="MONTHLY", pattern=r"^(MONTHLY|ANNUAL|YEARLY)$")
    payment_mode: str = Field(default="UPI", pattern=r"^(UPI|BANK_TRANSFER|CHEQUE|OTHER)$")
    payment_reference: str = Field(min_length=3, max_length=120)
    notes: str | None = Field(default=None, max_length=500)


class SubscriptionPaymentReviewIn(BaseModel):
    decision: str = Field(pattern=r"^(APPROVE|REJECT)$")
    review_notes: str | None = Field(default=None, max_length=500)


class PlatformSettingsIn(BaseModel):
    registration_enabled: bool | None = None
    google_signin_enabled: bool | None = None
    default_invite_expiry_hours: int | None = Field(default=None, ge=1, le=168)
    default_support_session_minutes: int | None = Field(default=None, ge=5, le=120)
    maintenance_banner: str | None = Field(default=None, max_length=400)
    payment_upi_id: str | None = Field(default=None, max_length=120)
    payment_upi_name: str | None = Field(default=None, max_length=120)


class BackgroundJobScheduleUpdateIn(BaseModel):
    cron_expression: str | None = Field(default=None, min_length=5, max_length=60)
    interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    timezone: str | None = Field(default=None, min_length=2, max_length=60)
    max_retries: int | None = Field(default=None, ge=0, le=10)
