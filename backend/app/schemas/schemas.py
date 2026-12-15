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
    role: UserRole = UserRole.STAFF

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
    token_type: str = "bearer"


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
    idempotency_key: str | None = Field(default=None, max_length=100)


class PaymentUpdateIn(BaseModel):
    receipt_date: date
    amount: Decimal = Field(gt=0)
    payment_mode: PaymentMode
    account_name: str = Field(min_length=1, max_length=150)
    transaction_reference: str | None = Field(default=None, max_length=150)
    narration: str | None = None
    allocations: list[PaymentAllocationIn] | None = None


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
