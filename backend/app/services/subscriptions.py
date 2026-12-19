import base64
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from urllib.parse import urlencode
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    Business,
    BusinessBackup,
    BusinessInvitation,
    BusinessMembership,
    BusinessSubscription,
    Customer,
    InvitationStatus,
    Invoice,
    InvoiceStatus,
    InvoiceTemplate,
    MembershipStatus,
    NotificationOutbox,
    Product,
    SubscriptionHistory,
    SubscriptionNotificationLog,
    SubscriptionPaymentRequest,
    SubscriptionPlan,
    SubscriptionStatus,
    User,
)
from app.services.audit import log_platform_audit
from app.services.billing_adapter import get_billing_readiness_status
from app.services.mailer import (
    is_email_configured,
    log_email_delivery,
    sanitize_log_text,
    send_email,
    send_email_best_effort,
)

VALID_STATUS_TRANSITIONS: dict[SubscriptionStatus, set[SubscriptionStatus]] = {
    SubscriptionStatus.TRIALING: {
        SubscriptionStatus.TRIALING,
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.PAST_DUE,
        SubscriptionStatus.SUSPENDED,
        SubscriptionStatus.CANCELLED,
        SubscriptionStatus.LEGACY_EXEMPT,
    },
    SubscriptionStatus.ACTIVE: {
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.PAST_DUE,
        SubscriptionStatus.SUSPENDED,
        SubscriptionStatus.CANCELLED,
        SubscriptionStatus.LEGACY_EXEMPT,
    },
    SubscriptionStatus.PAST_DUE: {
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.PAST_DUE,
        SubscriptionStatus.SUSPENDED,
        SubscriptionStatus.CANCELLED,
        SubscriptionStatus.LEGACY_EXEMPT,
    },
    SubscriptionStatus.CANCELLED: {
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.TRIALING,
        SubscriptionStatus.LEGACY_EXEMPT,
    },
    SubscriptionStatus.SUSPENDED: {
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.TRIALING,
        SubscriptionStatus.PAST_DUE,
        SubscriptionStatus.CANCELLED,
        SubscriptionStatus.LEGACY_EXEMPT,
    },
    SubscriptionStatus.LEGACY_EXEMPT: {
        SubscriptionStatus.LEGACY_EXEMPT,
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.TRIALING,
        SubscriptionStatus.CANCELLED,
        SubscriptionStatus.SUSPENDED,
    },
}


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalize_billing_cycle(value: str | None) -> str:
    raw = (value or "MONTHLY").strip().upper()
    if raw in ("ANNUAL", "YEARLY"):
        return "ANNUAL"
    if raw == "MONTHLY":
        return "MONTHLY"
    raise HTTPException(422, f"Invalid billing cycle '{value}'. Supported values: MONTHLY, ANNUAL.")


def billing_cycle_days(cycle: str | None) -> int:
    return 365 if normalize_billing_cycle(cycle) == "ANNUAL" else 30


def effective_plan_price(plan: SubscriptionPlan, cycle: str | None) -> Decimal:
    return Decimal(str(plan.price_inr_yearly or 0)) if normalize_billing_cycle(cycle) == "ANNUAL" else Decimal(str(plan.price_inr_monthly or 0))


def is_legacy_plan(plan: SubscriptionPlan) -> bool:
    """Developer-only legacy plans are never exposed in customer-facing plan catalogs."""
    return "LEGACY" in (plan.code or "").strip().upper()


def parse_features(raw: str | None) -> dict[str, bool]:
    defaults = {"backups": True, "reports": True}
    if not raw:
        return defaults
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {**defaults, **{str(k): bool(v) for k, v in parsed.items()}}
    except Exception:
        pass
    return defaults


def get_or_bootstrap_subscription(db: Session, business: Business) -> tuple[BusinessSubscription, SubscriptionPlan]:
    sub = db.query(BusinessSubscription).filter_by(business_id=business.id).first()
    if sub:
        plan = db.get(SubscriptionPlan, sub.plan_id)
        if plan:
            return sub, plan

    plan = db.query(SubscriptionPlan).filter_by(code="FREE_LEGACY").first()
    if not plan:
        plan = SubscriptionPlan(
            code="FREE_LEGACY",
            name="Founder / Free Legacy",
            description="Founder exempt plan with unrestricted historical access.",
            trial_days=14,
            grace_period_days=7,
            features_json='{"backups": true, "reports": true}',
            active=True,
        )
        db.add(plan)
        db.flush()

    if not sub:
        sub = BusinessSubscription(
            business_id=business.id,
            plan_id=plan.id,
            status=SubscriptionStatus.LEGACY_EXEMPT,
            auto_renew=False,
        )
        db.add(sub)
        db.commit()
        db.refresh(sub)
    else:
        sub.plan_id = plan.id
        db.commit()
    return sub, plan


def _send_dedup_subscription_notice(
    db: Session,
    platform_db: Session | None,
    business: Business,
    notification_type: str,
    dedup_key: str,
    subject: str,
    summary: str,
) -> bool:
    owner = db.get(User, business.owner_id)
    to_email = (owner.email if owner else None) or business.email
    if not to_email:
        return False

    existing = (
        db.query(SubscriptionNotificationLog)
        .filter_by(business_id=business.id, dedup_key=dedup_key)
        .first()
    )
    if existing:
        return False

    rec = SubscriptionNotificationLog(
        business_id=business.id,
        notification_type=notification_type,
        dedup_key=dedup_key,
        recipient_email=to_email.strip().lower(),
        summary=summary,
    )
    db.add(rec)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return False

    html = f"<p><strong>Jobills Subscription Notice ({business.name}):</strong></p><p>{summary}</p>"
    db.commit()

    clean_to = to_email.strip().lower()
    if platform_db is not None:
        outbox_dedup = f"biz:{business.id}:{dedup_key}"
        outbox = platform_db.query(NotificationOutbox).filter_by(dedup_key=outbox_dedup).first()
        if not outbox:
            outbox = NotificationOutbox(
                business_id=business.id,
                notification_type=notification_type,
                dedup_key=outbox_dedup,
                recipient_email=clean_to,
                subject=subject,
                body_text=summary,
                body_html=html,
                status="PENDING",
                attempt_count=0,
                max_attempts=4,
            )
            platform_db.add(outbox)
            platform_db.commit()
            platform_db.refresh(outbox)

        if not is_email_configured():
            outbox.status = "RETRYING"
            outbox.next_retry_at = _now_naive() + timedelta(minutes=5)
            outbox.last_error = "Email service not configured; queued for background dispatch"
            platform_db.commit()
            return True

        outbox.attempt_count += 1
        try:
            send_email(clean_to, subject, html, summary)
            outbox.status = "SENT"
            outbox.sent_at = _now_naive()
            outbox.last_error = None
            outbox.next_retry_at = None
            platform_db.commit()
            log_email_delivery(platform_db, event_type="SUBSCRIPTION", recipient_email=clean_to, status="SENT", business_id=business.id)
        except Exception as exc:
            err_clean = sanitize_log_text(str(exc))
            outbox.status = "RETRYING" if outbox.attempt_count < outbox.max_attempts else "FAILED_PERMANENT"
            outbox.next_retry_at = _now_naive() + timedelta(minutes=2 * outbox.attempt_count) if outbox.status == "RETRYING" else None
            outbox.last_error = err_clean or "Email delivery failed"
            platform_db.commit()
            try:
                log_email_delivery(
                    platform_db,
                    event_type="SUBSCRIPTION",
                    recipient_email=clean_to,
                    status="FAILED",
                    business_id=business.id,
                    error_summary=err_clean,
                )
            except Exception:
                pass
        return True

    send_email_best_effort(clean_to, subject, html, summary)
    return True


def evaluate_business_subscription(
    db: Session,
    platform_db: Session | None,
    business: Business,
    notify: bool = True,
) -> tuple[BusinessSubscription, SubscriptionPlan, list[str]]:
    """Idempotently evaluate trial/billing/grace expiry and emit deduplicated notices.

    LEGACY_EXEMPT subscriptions are never automatically expired or suspended.
    """
    sub, plan = get_or_bootstrap_subscription(db, business)
    now = _now_naive()
    warnings: list[str] = []
    changed = False

    if sub.status == SubscriptionStatus.LEGACY_EXEMPT:
        return sub, plan, warnings

    if sub.status == SubscriptionStatus.TRIALING and sub.trial_ends_at:
        if now > sub.trial_ends_at:
            grace_days = max(0, int(plan.grace_period_days or 0))
            if grace_days > 0:
                sub.status = SubscriptionStatus.PAST_DUE
                sub.past_due_since = now
                sub.grace_ends_at = sub.trial_ends_at + timedelta(days=grace_days)
                ev_type = "TRIAL_EXPIRED_GRACE"
                note = f"Trial expired; grace period active until {sub.grace_ends_at.date().isoformat()}"
            else:
                sub.status = SubscriptionStatus.SUSPENDED
                sub.suspended_at = now
                ev_type = "TRIAL_EXPIRED_SUSPENDED"
                note = "Trial expired without grace period; subscription suspended"
            db.add(
                SubscriptionHistory(
                    business_id=business.id,
                    plan_id=plan.id,
                    event_type=ev_type,
                    effective_to=sub.grace_ends_at or sub.trial_ends_at,
                    notes=note,
                )
            )
            changed = True
            if notify:
                _send_dedup_subscription_notice(
                    db,
                    platform_db,
                    business,
                    "TRIAL_EXPIRED",
                    f"TRIAL_EXPIRED:{sub.trial_ends_at.date().isoformat()}",
                    f"Jobills trial expired for {business.name}",
                    note,
                )
        elif (sub.trial_ends_at - now) <= timedelta(days=3):
            days_left = max(1, (sub.trial_ends_at - now).days + 1)
            msg = f"Trial ends in {days_left} day(s) ({sub.trial_ends_at.date().isoformat()})."
            warnings.append(msg)
            if notify:
                _send_dedup_subscription_notice(
                    db,
                    platform_db,
                    business,
                    "TRIAL_ENDING_SOON",
                    f"TRIAL_ENDING_SOON:{sub.trial_ends_at.date().isoformat()}",
                    f"Jobills trial ending soon for {business.name}",
                    msg,
                )

    elif sub.status == SubscriptionStatus.ACTIVE and sub.current_period_end:
        if now > sub.current_period_end:
            grace_days = max(0, int(plan.grace_period_days or 0))
            if grace_days > 0:
                sub.status = SubscriptionStatus.PAST_DUE
                sub.past_due_since = now
                sub.grace_ends_at = sub.current_period_end + timedelta(days=grace_days)
                ev_type = "PERIOD_EXPIRED_GRACE"
                note = f"Billing period ended; grace period active until {sub.grace_ends_at.date().isoformat()}"
            else:
                sub.status = SubscriptionStatus.SUSPENDED
                sub.suspended_at = now
                ev_type = "PERIOD_EXPIRED_SUSPENDED"
                note = "Billing period ended; subscription suspended"
            db.add(
                SubscriptionHistory(
                    business_id=business.id,
                    plan_id=plan.id,
                    event_type=ev_type,
                    effective_to=sub.grace_ends_at or sub.current_period_end,
                    notes=note,
                )
            )
            changed = True
        elif (sub.current_period_end - now) <= timedelta(days=7):
            days_left = max(1, (sub.current_period_end - now).days + 1)
            msg = f"Subscription expires in {days_left} day(s) ({sub.current_period_end.date().isoformat()})."
            warnings.append(msg)
            if notify:
                _send_dedup_subscription_notice(
                    db,
                    platform_db,
                    business,
                    "SUBSCRIPTION_EXPIRING_SOON",
                    f"SUBSCRIPTION_EXPIRING_SOON:{sub.current_period_end.date().isoformat()}",
                    f"Jobills subscription renewal due soon for {business.name}",
                    msg,
                )

    if sub.status == SubscriptionStatus.PAST_DUE and sub.grace_ends_at:
        if now > sub.grace_ends_at:
            sub.status = SubscriptionStatus.SUSPENDED
            sub.suspended_at = now
            db.add(
                SubscriptionHistory(
                    business_id=business.id,
                    plan_id=plan.id,
                    event_type="GRACE_EXPIRED_SUSPENDED",
                    effective_to=sub.grace_ends_at,
                    notes="Grace period expired; write operations suspended (historical records stay readable)",
                )
            )
            changed = True
        else:
            days_left = max(1, (sub.grace_ends_at - now).days + 1)
            msg = f"Grace period ends in {days_left} day(s) ({sub.grace_ends_at.date().isoformat()})."
            warnings.append(msg)
            if notify and (sub.grace_ends_at - now) <= timedelta(days=2):
                _send_dedup_subscription_notice(
                    db,
                    platform_db,
                    business,
                    "GRACE_PERIOD_ENDING",
                    f"GRACE_PERIOD_ENDING:{sub.grace_ends_at.date().isoformat()}",
                    f"Jobills grace period ending soon for {business.name}",
                    msg,
                )

    if sub.status == SubscriptionStatus.SUSPENDED:
        warnings.append("Subscription is suspended. Historical financial records remain readable/exportable, while new writes are blocked.")
    elif sub.status == SubscriptionStatus.CANCELLED:
        warnings.append("Subscription is cancelled. Historical financial records remain readable/exportable.")

    if changed:
        db.commit()
        db.refresh(sub)
        if platform_db is not None:
            log_platform_audit(
                platform_db,
                actor_user_id=None,
                actor_role="SYSTEM",
                action="SUBSCRIPTION_LIFECYCLE_AUTO_TRANSITION",
                entity_type="SUBSCRIPTION",
                entity_id=sub.id,
                target_business_id=business.id,
                details=f"Lifecycle transition for {business.name} -> {sub.status.value}",
                after_values={"status": sub.status.value},
                commit=True,
            )

    return sub, plan, warnings


def get_business_usage(db: Session, business_id: int) -> dict:
    now = _now_naive()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    invoices_this_month = (
        db.query(func.count(Invoice.id))
        .filter(
            Invoice.business_id == business_id,
            Invoice.status != InvoiceStatus.CANCELLED,
            Invoice.created_at >= month_start,
        )
        .scalar()
        or 0
    )
    active_members = (
        db.query(func.count(BusinessMembership.id))
        .filter(
            BusinessMembership.business_id == business_id,
            BusinessMembership.status == MembershipStatus.ACTIVE,
        )
        .scalar()
        or 0
    )
    pending_invitations = (
        db.query(func.count(BusinessInvitation.id))
        .filter(
            BusinessInvitation.business_id == business_id,
            BusinessInvitation.status == InvitationStatus.PENDING,
        )
        .scalar()
        or 0
    )
    customers = db.query(func.count(Customer.id)).filter(Customer.business_id == business_id).scalar() or 0
    products = db.query(func.count(Product.id)).filter(Product.business_id == business_id).scalar() or 0
    stored_backups = db.query(func.count(BusinessBackup.id)).filter(BusinessBackup.business_id == business_id).scalar() or 0

    bkp_bytes = (
        db.query(func.coalesce(func.sum(BusinessBackup.size_bytes), 0))
        .filter(BusinessBackup.business_id == business_id)
        .scalar()
        or 0
    )
    biz_asset_bytes = (
        db.query(
            func.coalesce(func.length(Business.logo_bytes), 0)
            + func.coalesce(func.length(Business.signature_bytes), 0)
        )
        .filter(Business.id == business_id)
        .scalar()
        or 0
    )
    tmpl_bytes = (
        db.query(func.coalesce(func.length(InvoiceTemplate.template_bytes), 0))
        .filter(InvoiceTemplate.business_id == business_id)
        .scalar()
        or 0
    )
    storage_bytes = int(bkp_bytes) + int(biz_asset_bytes) + int(tmpl_bytes)

    return {
        "invoices_this_month": int(invoices_this_month),
        "active_members": int(active_members),
        "pending_invitations": int(pending_invitations),
        "users_effective": int(active_members) + int(pending_invitations),
        "customers": int(customers),
        "products": int(products),
        "stored_backups": int(stored_backups),
        "storage_bytes": storage_bytes,
        "storage_mb": round(storage_bytes / (1024 * 1024), 3),
    }


def build_subscription_overview(
    db: Session,
    platform_db: Session | None,
    business: Business,
) -> dict:
    sub, plan, warnings = evaluate_business_subscription(db, platform_db, business, notify=True)
    usage = get_business_usage(db, business.id)
    now = _now_naive()

    target_date = sub.grace_ends_at if sub.status == SubscriptionStatus.PAST_DUE else (sub.trial_ends_at if sub.status == SubscriptionStatus.TRIALING else sub.current_period_end)
    days_remaining = max(0, (target_date - now).days) if target_date else None

    if plan.max_invoices_per_month and usage["invoices_this_month"] >= plan.max_invoices_per_month:
        warnings.append(f"Monthly invoice limit reached ({usage['invoices_this_month']}/{plan.max_invoices_per_month}).")
    if plan.max_users and usage["users_effective"] >= plan.max_users:
        warnings.append(f"Team user limit reached ({usage['users_effective']}/{plan.max_users}).")
    if plan.max_customers and usage["customers"] >= plan.max_customers:
        warnings.append(f"Customer limit reached ({usage['customers']}/{plan.max_customers}).")
    if plan.max_products and usage["products"] >= plan.max_products:
        warnings.append(f"Product limit reached ({usage['products']}/{plan.max_products}).")
    if plan.max_storage_mb and usage["storage_mb"] >= plan.max_storage_mb:
        warnings.append(f"Storage limit reached ({usage['storage_mb']}/{plan.max_storage_mb} MB).")

    cycle = normalize_billing_cycle(getattr(sub, "billing_cycle", None))
    active_plans = (
        db.query(SubscriptionPlan)
        .filter(SubscriptionPlan.active.is_(True))
        .order_by(SubscriptionPlan.price_inr_monthly.asc(), SubscriptionPlan.id.asc())
        .all()
    )
    available_plans = []
    for pl in active_plans:
        if is_legacy_plan(pl):
            continue
        monthly_price = Decimal(str(pl.price_inr_monthly or 0))
        yearly_price = Decimal(str(pl.price_inr_yearly or 0))
        savings_pct = 0
        if monthly_price > 0 and yearly_price > 0 and yearly_price < (monthly_price * 12):
            savings_pct = int((((monthly_price * 12) - yearly_price) / (monthly_price * 12) * 100).quantize(Decimal("1")))
        available_plans.append(
            {
                "id": pl.id,
                "code": pl.code,
                "name": pl.name,
                "description": pl.description,
                "price_inr_monthly": str(pl.price_inr_monthly),
                "price_inr_yearly": str(pl.price_inr_yearly),
                "annual_savings_pct": savings_pct,
                "trial_days": pl.trial_days,
                "grace_period_days": pl.grace_period_days,
                "max_users": pl.max_users,
                "max_invoices_per_month": pl.max_invoices_per_month,
                "max_customers": pl.max_customers,
                "max_products": pl.max_products,
                "max_storage_mb": pl.max_storage_mb,
                "features": parse_features(pl.features_json),
            }
        )

    pending_req = (
        db.query(SubscriptionPaymentRequest, SubscriptionPlan)
        .join(SubscriptionPlan, SubscriptionPaymentRequest.plan_id == SubscriptionPlan.id)
        .filter(
            SubscriptionPaymentRequest.business_id == business.id,
            SubscriptionPaymentRequest.status == "PENDING",
        )
        .order_by(SubscriptionPaymentRequest.id.desc())
        .first()
    )
    pending_request_out = (
        {
            "id": pending_req[0].id,
            "plan_code": pending_req[1].code,
            "plan_name": pending_req[1].name,
            "billing_cycle": pending_req[0].billing_cycle,
            "amount_inr": str(pending_req[0].amount_inr),
            "payment_mode": pending_req[0].payment_mode,
            "payment_reference": pending_req[0].payment_reference,
            "status": pending_req[0].status,
            "created_at": pending_req[0].created_at.isoformat() if pending_req[0].created_at else None,
        }
        if pending_req
        else None
    )

    return {
        "business_id": business.id,
        "status": sub.status.value,
        "billing_cycle": cycle,
        "current_rate_inr": str(effective_plan_price(plan, cycle)),
        "pending_request": pending_request_out,
        "plan": {
            "id": plan.id,
            "code": plan.code,
            "name": plan.name,
            "description": plan.description,
            "price_inr_monthly": str(plan.price_inr_monthly),
            "price_inr_yearly": str(plan.price_inr_yearly),
            "trial_days": plan.trial_days,
            "grace_period_days": plan.grace_period_days,
        },
        "dates": {
            "trial_ends_at": sub.trial_ends_at.isoformat() if sub.trial_ends_at else None,
            "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
            "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            "grace_ends_at": sub.grace_ends_at.isoformat() if sub.grace_ends_at else None,
            "days_remaining": days_remaining,
        },
        "usage": usage,
        "limits": {
            "max_users": plan.max_users,
            "max_invoices_per_month": plan.max_invoices_per_month,
            "max_customers": plan.max_customers,
            "max_products": plan.max_products,
            "max_storage_mb": plan.max_storage_mb,
        },
        "features": parse_features(plan.features_json),
        "warnings": warnings,
        "available_plans": available_plans,
        "billing": get_billing_readiness_status(),
        "upgrade_contact_email": get_settings().support_email,
    }


def enforce_entitlement(
    db: Session,
    platform_db: Session | None,
    business: Business,
    resource: str,
    increment: int = 1,
    extra_bytes: int = 0,
    feature_key: str | None = None,
) -> None:
    """Enforce active subscription and plan quotas server-side on mutations."""
    sub, plan, _ = evaluate_business_subscription(db, platform_db, business, notify=True)
    if sub.status in (SubscriptionStatus.SUSPENDED, SubscriptionStatus.CANCELLED):
        raise HTTPException(
            403,
            f"Your subscription is currently {sub.status.value}. Historical financial records remain readable and exportable, but creating or uploading new records is disabled. Contact support to reactivate.",
        )

    features = parse_features(plan.features_json)
    if feature_key and not features.get(feature_key, True):
        raise HTTPException(
            403,
            f"Feature '{feature_key}' is not enabled on your current plan ({plan.name}). Contact support to upgrade.",
        )

    usage = get_business_usage(db, business.id)
    now_ym = _now_naive().strftime("%Y-%m")
    limit_err: str | None = None

    if resource == "invoices" and plan.max_invoices_per_month is not None:
        if usage["invoices_this_month"] + increment > plan.max_invoices_per_month:
            limit_err = f"Monthly invoice limit reached: your {plan.name} plan allows {plan.max_invoices_per_month} invoices per month (currently {usage['invoices_this_month']})."
    elif resource == "users" and plan.max_users is not None:
        if usage["users_effective"] + increment > plan.max_users:
            limit_err = f"User limit reached: your {plan.name} plan allows up to {plan.max_users} team members/invitations (currently {usage['users_effective']})."
    elif resource == "customers" and plan.max_customers is not None:
        if usage["customers"] + increment > plan.max_customers:
            limit_err = f"Customer limit reached: your {plan.name} plan allows up to {plan.max_customers} customers (currently {usage['customers']})."
    elif resource == "products" and plan.max_products is not None:
        if usage["products"] + increment > plan.max_products:
            limit_err = f"Product limit reached: your {plan.name} plan allows up to {plan.max_products} products (currently {usage['products']})."
    elif resource == "storage" and plan.max_storage_mb is not None:
        max_bytes = int(plan.max_storage_mb) * 1024 * 1024
        if usage["storage_bytes"] + extra_bytes > max_bytes:
            limit_err = f"Storage limit reached: your {plan.name} plan allows up to {plan.max_storage_mb} MB (currently {usage['storage_mb']} MB used)."

    if limit_err:
        _send_dedup_subscription_notice(
            db,
            platform_db,
            business,
            "PLAN_LIMIT_REACHED",
            f"PLAN_LIMIT_REACHED:{resource}:{now_ym}",
            f"Jobills plan limit reached ({resource}) for {business.name}",
            limit_err,
        )
        raise HTTPException(403, limit_err)


def transition_business_subscription(
    db: Session,
    platform_db: Session,
    actor: User,
    business_id: int,
    action: str,
    plan_code: str | None = None,
    billing_cycle: str | None = None,
    trial_days: int | None = None,
    period_days: int | None = None,
    grace_days: int | None = None,
    notes: str | None = None,
    payment_reference: str | None = None,
    ip_address: str | None = None,
) -> dict:
    b = db.get(Business, business_id)
    if not b:
        raise HTTPException(404, "Business not found")
    sub, cur_plan = get_or_bootstrap_subscription(db, b)
    target_plan = cur_plan
    if plan_code:
        found = db.query(SubscriptionPlan).filter_by(code=plan_code.strip().upper()).first()
        if not found:
            raise HTTPException(404, "Subscription plan not found")
        target_plan = found

    now = _now_naive()
    prev_status = sub.status
    prev_cycle = normalize_billing_cycle(getattr(sub, "billing_cycle", None))
    next_cycle = normalize_billing_cycle(billing_cycle) if billing_cycle else prev_cycle
    action_clean = action.strip().lower()

    if action_clean == "extend_trial":
        if sub.status not in (SubscriptionStatus.TRIALING, SubscriptionStatus.PAST_DUE, SubscriptionStatus.SUSPENDED):
            raise HTTPException(422, f"Cannot extend trial from status {sub.status.value}")
        days = max(1, int(trial_days or target_plan.trial_days or 14))
        base = sub.trial_ends_at if (sub.trial_ends_at and sub.trial_ends_at > now) else now
        sub.status = SubscriptionStatus.TRIALING
        sub.trial_ends_at = base + timedelta(days=days)
        sub.grace_ends_at = None
        sub.past_due_since = None
        sub.suspended_at = None
        next_status = SubscriptionStatus.TRIALING
    elif action_clean in ("start_trial",):
        next_status = SubscriptionStatus.TRIALING
        if next_status not in VALID_STATUS_TRANSITIONS[prev_status]:
            raise HTTPException(422, f"Invalid transition {prev_status.value} -> {next_status.value}")
        days = max(1, int(trial_days or target_plan.trial_days or 14))
        sub.status = SubscriptionStatus.TRIALING
        sub.trial_ends_at = now + timedelta(days=days)
        sub.grace_ends_at = None
        sub.past_due_since = None
        sub.suspended_at = None
        sub.cancelled_at = None
    elif action_clean in ("activate", "renew", "reactivate"):
        next_status = SubscriptionStatus.ACTIVE
        if next_status not in VALID_STATUS_TRANSITIONS[prev_status]:
            raise HTTPException(422, f"Invalid transition {prev_status.value} -> {next_status.value}")
        days = max(1, int(period_days or billing_cycle_days(next_cycle)))
        start_from = sub.current_period_end if (action_clean == "renew" and sub.current_period_end and sub.current_period_end > now) else now
        sub.status = SubscriptionStatus.ACTIVE
        sub.current_period_start = sub.current_period_start or now
        sub.current_period_end = start_from + timedelta(days=days)
        sub.grace_ends_at = None
        sub.past_due_since = None
        sub.suspended_at = None
        sub.cancelled_at = None
    elif action_clean in ("mark_past_due", "set_grace"):
        next_status = SubscriptionStatus.PAST_DUE
        if next_status not in VALID_STATUS_TRANSITIONS[prev_status]:
            raise HTTPException(422, f"Invalid transition {prev_status.value} -> {next_status.value}")
        g_days = max(1, int(grace_days or target_plan.grace_period_days or 7))
        sub.status = SubscriptionStatus.PAST_DUE
        sub.past_due_since = sub.past_due_since or now
        sub.grace_ends_at = now + timedelta(days=g_days)
    elif action_clean == "suspend":
        next_status = SubscriptionStatus.SUSPENDED
        if next_status not in VALID_STATUS_TRANSITIONS[prev_status]:
            raise HTTPException(422, f"Invalid transition {prev_status.value} -> {next_status.value}")
        sub.status = SubscriptionStatus.SUSPENDED
        sub.suspended_at = now
    elif action_clean == "cancel":
        next_status = SubscriptionStatus.CANCELLED
        if next_status not in VALID_STATUS_TRANSITIONS[prev_status]:
            raise HTTPException(422, f"Invalid transition {prev_status.value} -> {next_status.value}")
        sub.status = SubscriptionStatus.CANCELLED
        sub.cancelled_at = now
    elif action_clean == "set_legacy_exempt":
        next_status = SubscriptionStatus.LEGACY_EXEMPT
        sub.status = SubscriptionStatus.LEGACY_EXEMPT
        sub.grace_ends_at = None
        sub.past_due_since = None
        sub.suspended_at = None
        sub.cancelled_at = None
    else:
        raise HTTPException(422, f"Unsupported subscription lifecycle action: {action}")

    sub.plan_id = target_plan.id
    sub.billing_cycle = next_cycle
    if notes:
        sub.notes = notes.strip()
    db.flush()

    db.add(
        SubscriptionHistory(
            business_id=b.id,
            plan_id=target_plan.id,
            event_type=f"ACTION_{action_clean.upper()}",
            billing_cycle=next_cycle,
            effective_from=sub.current_period_start,
            effective_to=sub.grace_ends_at or sub.current_period_end or sub.trial_ends_at,
            payment_reference=payment_reference.strip() if payment_reference else None,
            actor_user_id=actor.id,
            notes=(notes or f"{prev_status.value} -> {sub.status.value} ({action_clean}, {next_cycle})").strip(),
        )
    )
    db.commit()
    db.refresh(sub)

    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="SUBSCRIPTION_LIFECYCLE_CHANGED",
        entity_type="SUBSCRIPTION",
        entity_id=sub.id,
        target_business_id=b.id,
        details=f"{b.name}: {action_clean} ({prev_status.value} -> {sub.status.value}, plan={target_plan.code}, cycle={next_cycle})",
        before_values={"status": prev_status.value, "plan_code": cur_plan.code, "billing_cycle": prev_cycle},
        after_values={"status": sub.status.value, "plan_code": target_plan.code, "billing_cycle": next_cycle, "notes": notes},
        ip_address=ip_address,
        commit=True,
    )
    return build_subscription_overview(db, platform_db, b)


def process_all_subscriptions_lifecycle(db: Session, platform_db: Session, actor: User) -> dict:
    businesses = db.query(Business).filter(Business.deleted_at.is_(None)).all()
    evaluated = 0
    transitioned = 0
    for b in businesses:
        sub, _ = get_or_bootstrap_subscription(db, b)
        prev = sub.status
        after_sub, _, _ = evaluate_business_subscription(db, platform_db, b, notify=True)
        evaluated += 1
        if after_sub.status != prev:
            transitioned += 1
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="SUBSCRIPTION_LIFECYCLE_SWEEP",
        entity_type="SUBSCRIPTION",
        entity_id="all",
        details=f"Evaluated {evaluated} businesses, transitioned {transitioned}",
        commit=True,
    )
    return {"evaluated": evaluated, "transitioned": transitioned}


def _generate_upi_qr_svg_data_url(upi_link: str) -> str:
    """Generate a crisp scannable SVG QR data URL using reportlab (zero extra dependencies)."""
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode import qr
    from reportlab.graphics.shapes import Drawing

    widget = qr.QrCodeWidget(upi_link)
    x1, y1, x2, y2 = widget.getBounds()
    w = x2 - x1
    h = y2 - y1
    size = 200
    drawing = Drawing(size, size, transform=[size / w, 0, 0, size / h, -x1 * (size / w), -y1 * (size / h)])
    drawing.add(widget)
    svg_raw = renderSVG.drawToString(drawing)
    svg_bytes = svg_raw.encode("utf-8") if isinstance(svg_raw, str) else svg_raw
    b64 = base64.b64encode(svg_bytes).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def build_upi_payment_intent(
    db: Session,
    platform_db: Session,
    business: Business,
    plan_code: str,
    billing_cycle: str,
) -> dict:
    """Build direct UPI intent links (GPay, PhonePe, Paytm, generic) and dynamic QR for a public plan."""
    from app.models import PlatformConfig

    pl = db.query(SubscriptionPlan).filter_by(code=plan_code.strip().upper(), active=True).first()
    if not pl or is_legacy_plan(pl):
        raise HTTPException(404, "Selected subscription plan is not available.")

    cycle = normalize_billing_cycle(billing_cycle)
    amount = effective_plan_price(pl, cycle)
    s = get_settings()

    upi_id = (s.platform_upi_id or "").strip()
    upi_name = (s.platform_upi_name or "Jobills").strip()
    for key, target in (("payment_upi_id", "id"), ("payment_upi_name", "name")):
        row = platform_db.get(PlatformConfig, key)
        if row and row.value_json:
            try:
                val = str(json.loads(row.value_json) or "").strip()
                if val:
                    if target == "id":
                        upi_id = val
                    else:
                        upi_name = val
            except Exception:
                pass

    note = f"Jobills {pl.code} {cycle} B{business.id}"[:40]
    if not upi_id:
        return {
            "configured": False,
            "upi_id": "",
            "upi_name": upi_name,
            "plan_code": pl.code,
            "plan_name": pl.name,
            "billing_cycle": cycle,
            "amount_inr": f"{amount:.2f}",
            "txn_note": note,
            "upi_link": None,
            "gpay_link": None,
            "phonepe_link": None,
            "paytm_link": None,
            "qr_svg_data_url": None,
        }

    qs = urlencode(
        {
            "pa": upi_id,
            "pn": upi_name,
            "am": f"{amount:.2f}",
            "cu": "INR",
            "tn": note,
        }
    )
    upi_link = f"upi://pay?{qs}"
    return {
        "configured": True,
        "upi_id": upi_id,
        "upi_name": upi_name,
        "plan_code": pl.code,
        "plan_name": pl.name,
        "billing_cycle": cycle,
        "amount_inr": f"{amount:.2f}",
        "txn_note": note,
        "upi_link": upi_link,
        "gpay_link": f"tez://upi/pay?{qs}",
        "phonepe_link": f"phonepe://pay?{qs}",
        "paytm_link": f"paytmmp://pay?{qs}",
        "qr_svg_data_url": _generate_upi_qr_svg_data_url(upi_link),
    }


def submit_plan_payment_request(
    db: Session,
    platform_db: Session | None,
    business: Business,
    actor: User,
    plan_code: str,
    billing_cycle: str,
    payment_mode: str,
    payment_reference: str,
    notes: str | None = None,
    ip_address: str | None = None,
) -> dict:
    """Record a Business Admin's plan choice and manual payment reference for Developer verification."""
    pl = db.query(SubscriptionPlan).filter_by(code=plan_code.strip().upper(), active=True).first()
    if not pl or is_legacy_plan(pl):
        raise HTTPException(404, "Selected subscription plan is not available.")

    existing = (
        db.query(SubscriptionPaymentRequest)
        .filter_by(business_id=business.id, status="PENDING")
        .first()
    )
    if existing:
        raise HTTPException(
            409,
            "You already have a pending plan payment request awaiting verification. Please wait for approval or contact support.",
        )

    cycle = normalize_billing_cycle(billing_cycle)
    amount = effective_plan_price(pl, cycle)
    ref = payment_reference.strip()
    if len(ref) < 3:
        raise HTTPException(422, "Please provide a valid payment/UTR reference number.")

    req = SubscriptionPaymentRequest(
        business_id=business.id,
        requested_by_user_id=actor.id,
        plan_id=pl.id,
        billing_cycle=cycle,
        amount_inr=amount,
        payment_mode=payment_mode.strip().upper(),
        payment_reference=ref,
        notes=(notes or "").strip() or None,
        status="PENDING",
    )
    db.add(req)
    db.add(
        SubscriptionHistory(
            business_id=business.id,
            plan_id=pl.id,
            event_type="PAYMENT_SUBMITTED",
            billing_cycle=cycle,
            payment_reference=ref,
            actor_user_id=actor.id,
            notes=f"Payment submitted for {pl.code} ({cycle}) — ₹{amount:.2f} via {req.payment_mode} (Ref: {ref})",
        )
    )
    db.commit()
    db.refresh(req)

    if platform_db is not None:
        log_platform_audit(
            platform_db,
            actor_user_id=actor.id,
            actor_role="ADMIN",
            action="SUBSCRIPTION_PAYMENT_SUBMITTED",
            entity_type="SUBSCRIPTION_PAYMENT_REQUEST",
            entity_id=req.id,
            target_business_id=business.id,
            details=f"{business.name} submitted payment for {pl.code} ({cycle}) ₹{amount:.2f} ref={ref}",
            ip_address=ip_address,
            commit=True,
        )

    support_email = get_settings().support_email
    if support_email and is_email_configured():
        send_email_best_effort(
            support_email,
            f"Jobills plan payment submitted — {business.name} ({pl.code} {cycle})",
            f"<p><strong>{business.name}</strong> ({actor.email}) submitted payment for <strong>{pl.name} ({cycle})</strong>.</p>"
            f"<p>Amount: <strong>₹{amount:.2f}</strong><br/>Mode: {req.payment_mode}<br/>Reference: {ref}</p>"
            f"<p>Review and activate it from the Developer Console → Subscriptions tab.</p>",
            f"{business.name} ({actor.email}) submitted ₹{amount:.2f} via {req.payment_mode} (Ref: {ref}) for {pl.name} ({cycle}).",
        )

    return {
        "id": req.id,
        "plan_code": pl.code,
        "plan_name": pl.name,
        "billing_cycle": cycle,
        "amount_inr": str(amount),
        "payment_mode": req.payment_mode,
        "payment_reference": req.payment_reference,
        "status": req.status,
    }


def review_plan_payment_request(
    db: Session,
    platform_db: Session,
    actor: User,
    request_id: int,
    decision: str,
    review_notes: str | None = None,
    ip_address: str | None = None,
) -> dict:
    """Developer approves (activates plan for 30/365 days) or rejects a pending plan payment request."""
    req = db.get(SubscriptionPaymentRequest, request_id)
    if not req:
        raise HTTPException(404, "Subscription payment request not found")
    if req.status != "PENDING":
        raise HTTPException(409, f"This request has already been {req.status.lower()}.")

    pl = db.get(SubscriptionPlan, req.plan_id)
    biz = db.get(Business, req.business_id)
    if not pl or not biz:
        raise HTTPException(404, "Associated plan or business not found")

    now = _now_naive()
    dec = decision.strip().upper()
    if dec == "APPROVE":
        transition_business_subscription(
            db=db,
            platform_db=platform_db,
            actor=actor,
            business_id=biz.id,
            action="activate",
            plan_code=pl.code,
            billing_cycle=req.billing_cycle,
            payment_reference=req.payment_reference,
            notes=(review_notes or f"Approved payment request #{req.id} ({req.payment_mode} ref {req.payment_reference})").strip(),
            ip_address=ip_address,
        )
        req.status = "APPROVED"
    elif dec == "REJECT":
        req.status = "REJECTED"
        db.add(
            SubscriptionHistory(
                business_id=biz.id,
                plan_id=pl.id,
                event_type="PAYMENT_REJECTED",
                billing_cycle=req.billing_cycle,
                payment_reference=req.payment_reference,
                actor_user_id=actor.id,
                notes=(review_notes or f"Payment request #{req.id} rejected").strip(),
            )
        )
    else:
        raise HTTPException(422, "Decision must be APPROVE or REJECT.")

    req.reviewed_by_user_id = actor.id
    req.review_notes = (review_notes or "").strip() or None
    req.reviewed_at = now
    db.commit()

    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action=f"SUBSCRIPTION_PAYMENT_{req.status}",
        entity_type="SUBSCRIPTION_PAYMENT_REQUEST",
        entity_id=req.id,
        target_business_id=biz.id,
        details=f"{biz.name}: {req.status} {pl.code} ({req.billing_cycle}) ref={req.payment_reference}",
        ip_address=ip_address,
        commit=True,
    )

    owner = db.get(User, biz.owner_id)
    if owner and owner.email and is_email_configured():
        subj = (
            f"Your Jobills {pl.name} ({req.billing_cycle}) plan is now active!"
            if req.status == "APPROVED"
            else f"Update on your Jobills plan payment request (#{req.id})"
        )
        body = (
            f"Your payment reference {req.payment_reference} (₹{req.amount_inr}) has been verified and your {pl.name} ({req.billing_cycle}) plan is now active."
            if req.status == "APPROVED"
            else f"We could not verify payment reference {req.payment_reference}. Notes: {req.review_notes or 'Please contact support.'}"
        )
        send_email_best_effort(owner.email, subj, f"<p>{body}</p>", body)

    return {"id": req.id, "status": req.status, "business_id": biz.id, "plan_code": pl.code, "billing_cycle": req.billing_cycle}


def check_usage_approaching_limits(db: Session, platform_db: Session | None) -> dict:
    """Detect businesses approaching (>=80%) or at plan quota and emit deduplicated monthly notices."""
    businesses = db.query(Business).filter(Business.deleted_at.is_(None), Business.active.is_(True)).all()
    checked = 0
    alerts_triggered = 0
    now_ym = _now_naive().strftime("%Y-%m")
    for b in businesses:
        sub, plan, _ = evaluate_business_subscription(db, platform_db, b, notify=True)
        checked += 1
        if sub.status in (SubscriptionStatus.SUSPENDED, SubscriptionStatus.CANCELLED):
            continue
        usage = get_business_usage(db, b.id)
        quota_checks = [
            ("invoices", usage["invoices_this_month"], plan.max_invoices_per_month, "Monthly Invoices"),
            ("users", usage["users_effective"], plan.max_users, "Team Members"),
            ("customers", usage["customers"], plan.max_customers, "Customers"),
            ("products", usage["products"], plan.max_products, "Products"),
            ("storage", usage["storage_mb"], plan.max_storage_mb, "Storage (MB)"),
        ]
        for key, used, cap, label in quota_checks:
            if not cap or cap <= 0:
                continue
            ratio = float(used) / float(cap)
            if ratio >= 0.8 and ratio < 1.0:
                sent_now = _send_dedup_subscription_notice(
                    db,
                    platform_db,
                    b,
                    "PLAN_USAGE_APPROACHING",
                    f"PLAN_USAGE_APPROACHING:{key}:{now_ym}",
                    f"Jobills usage alert: {label} approaching limit for {b.name}",
                    f"Your business {b.name} has used {used} of {cap} {label.lower()} ({int(ratio * 100)}%) on plan {plan.name}.",
                )
                if sent_now:
                    alerts_triggered += 1
            elif ratio >= 1.0:
                sent_now = _send_dedup_subscription_notice(
                    db,
                    platform_db,
                    b,
                    "PLAN_LIMIT_REACHED",
                    f"PLAN_LIMIT_REACHED:{key}:{now_ym}",
                    f"Jobills plan limit reached ({key}) for {b.name}",
                    f"Your business {b.name} has reached {used}/{cap} {label.lower()} on plan {plan.name}.",
                )
                if sent_now:
                    alerts_triggered += 1
    return {"checked": checked, "alerts_triggered": alerts_triggered}
