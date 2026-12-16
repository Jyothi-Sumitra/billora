"""Billing provider boundary contract (Payment gateway readiness without active integration)."""

from dataclasses import dataclass
from fastapi import HTTPException


@dataclass(frozen=True)
class BillingPaymentRecord:
    provider: str
    payment_reference: str
    verified: bool
    amount_inr: str


class BillingProviderAdapter:
    """Abstract gateway boundary kept separate from subscription lifecycle state transitions."""

    provider_name: str = "manual"

    def create_checkout_intent(self, business_id: int, plan_code: str, cycle: str) -> dict:
        raise HTTPException(
            501,
            "Automated online payment gateway checkout is not enabled in this release. Contact Jobills support for manual plan activation.",
        )

    def verify_payment_reference(self, payment_reference: str) -> BillingPaymentRecord:
        if not payment_reference or not payment_reference.strip():
            raise HTTPException(422, "A verified payment reference is required to mark a billing payment as verified.")
        raise HTTPException(
            501,
            "External payment gateway verification is not configured yet. Never record unverified gateway payments.",
        )


def get_billing_readiness_status() -> dict:
    return {
        "gateway_configured": False,
        "supported_mode": "MANUAL_OR_LEGACY",
        "providers": ["manual_bank_transfer", "legacy_exempt"],
    }
