from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import time
from fastapi import HTTPException
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    Business,
    BusinessBackup,
    BusinessMembership,
    BusinessSettings,
    BusinessStatus,
    BusinessSubscription,
    Customer,
    EmailDeliveryLog,
    FeedbackEntry,
    Invoice,
    LoginEvent,
    MembershipStatus,
    PlatformAdmin,
    PlatformAuditLog,
    PlatformConfig,
    PlatformErrorEvent,
    Product,
    SubscriptionHistory,
    SubscriptionPaymentRequest,
    SubscriptionPlan,
    SubscriptionStatus,
    SupportAccessSession,
    User,
    UserRole,
    UserSession,
)
from app.services.audit import log_platform_audit
from app.services.mailer import is_email_configured
from app.services.subscriptions import (
    VALID_STATUS_TRANSITIONS,
    effective_plan_price,
    get_business_usage,
    normalize_billing_cycle,
)

DEFAULT_PLATFORM_CONFIG: dict[str, object] = {
    "registration_enabled": True,
    "google_signin_enabled": True,
    "default_invite_expiry_hours": 24,
    "default_support_session_minutes": 30,
    "maintenance_banner": "",
    "payment_upi_id": "",
    "payment_upi_name": "Jobills",
}


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clamp_page(page: int, page_size: int) -> tuple[int, int, int]:
    p = max(1, page)
    ps = max(1, min(page_size, 100))
    return p, ps, (p - 1) * ps


def _sanitize_error_text(raw: str | None) -> str:
    if not raw:
        return ""
    s = get_settings()
    out = raw.strip()
    for secret in (s.secret_key, s.resend_api_key, s.smtp_password):
        if secret and secret in out:
            out = out.replace(secret, "[REDACTED]")
    return out[:600]


def record_platform_error(
    platform_db: Session,
    source: str,
    error_type: str,
    summary: str,
    path: str | None = None,
    status_code: int = 500,
) -> None:
    try:
        platform_db.add(
            PlatformErrorEvent(
                source=source[:40],
                path=path[:255] if path else None,
                status_code=status_code,
                error_type=error_type[:100],
                summary=_sanitize_error_text(summary) or "Operational error",
            )
        )
        platform_db.commit()
    except Exception:
        platform_db.rollback()


def get_platform_settings_dict(platform_db: Session) -> dict:
    rows = {r.key: r for r in platform_db.query(PlatformConfig).all()}
    resolved = dict(DEFAULT_PLATFORM_CONFIG)
    for k in DEFAULT_PLATFORM_CONFIG:
        if k in rows:
            try:
                resolved[k] = json.loads(rows[k].value_json)
            except Exception:
                pass
    s = get_settings()
    return {
        "registration_enabled": bool(resolved.get("registration_enabled", True)),
        "google_signin_enabled": bool(resolved.get("google_signin_enabled", True)),
        "default_invite_expiry_hours": int(resolved.get("default_invite_expiry_hours", 24)),
        "default_support_session_minutes": int(resolved.get("default_support_session_minutes", 30)),
        "maintenance_banner": str(resolved.get("maintenance_banner", "") or ""),
        "payment_upi_id": str(resolved.get("payment_upi_id", "") or s.platform_upi_id or ""),
        "payment_upi_name": str(resolved.get("payment_upi_name", "") or s.platform_upi_name or "Jobills"),
        "env_status": {
            "database_configured": True,
            "separate_platform_db": bool(s.platform_database_url),
            "email_configured": is_email_configured(),
            "resend_configured": bool(s.resend_api_key),
            "smtp_configured": bool(s.smtp_host and s.smtp_user and s.smtp_password),
            "google_client_id_configured": bool(s.google_client_id),
            "platform_upi_configured": bool(str(resolved.get("payment_upi_id", "") or s.platform_upi_id or "").strip()),
            "secret_key_custom": s.secret_key != "development-only-change-me",
        },
    }


def update_platform_settings(
    platform_db: Session,
    actor: User,
    updates: dict,
    ip_address: str | None = None,
) -> dict:
    before = {
        k: v for k, v in get_platform_settings_dict(platform_db).items() if k in DEFAULT_PLATFORM_CONFIG
    }
    now = _now_naive()
    for key in DEFAULT_PLATFORM_CONFIG:
        if key not in updates or updates[key] is None:
            continue
        row = platform_db.get(PlatformConfig, key)
        if not row:
            row = PlatformConfig(key=key, description=f"Platform setting: {key}")
            platform_db.add(row)
        row.value_json = json.dumps(updates[key])
        row.updated_by_user_id = actor.id
        row.updated_at = now

    after = {
        k: updates.get(k, before[k]) for k in DEFAULT_PLATFORM_CONFIG
    }
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="PLATFORM_SETTINGS_UPDATED",
        entity_type="PLATFORM_CONFIG",
        entity_id="global",
        details="Updated platform operational settings",
        before_values=before,
        after_values=after,
        ip_address=ip_address,
        commit=True,
    )
    return get_platform_settings_dict(platform_db)


def get_platform_overview(db: Session, platform_db: Session) -> dict:
    now = _now_naive()
    since_24h = now - timedelta(hours=24)

    biz_total = db.query(func.count(Business.id)).scalar() or 0
    biz_active = db.query(func.count(Business.id)).filter(Business.status == BusinessStatus.ACTIVE).scalar() or 0
    biz_suspended = db.query(func.count(Business.id)).filter(Business.status == BusinessStatus.SUSPENDED).scalar() or 0
    biz_archived = db.query(func.count(Business.id)).filter(Business.status == BusinessStatus.ARCHIVED).scalar() or 0

    user_total = db.query(func.count(User.id)).filter(User.deleted_at.is_(None)).scalar() or 0
    user_active = db.query(func.count(User.id)).filter(User.deleted_at.is_(None), User.active.is_(True)).scalar() or 0
    dev_count = db.query(func.count(PlatformAdmin.user_id)).filter(PlatformAdmin.is_active.is_(True)).scalar() or 0

    sub_rows = db.query(BusinessSubscription.status, func.count(BusinessSubscription.id)).group_by(BusinessSubscription.status).all()
    sub_breakdown = {st.value: int(cnt) for st, cnt in sub_rows}

    active_support = (
        db.query(func.count(SupportAccessSession.id))
        .filter(SupportAccessSession.revoked_at.is_(None), SupportAccessSession.expires_at > now)
        .scalar()
        or 0
    )
    total_backups = db.query(func.count(BusinessBackup.id)).scalar() or 0
    emails_24h_sent = (
        platform_db.query(func.count(EmailDeliveryLog.id))
        .filter(EmailDeliveryLog.created_at >= since_24h, EmailDeliveryLog.status == "SENT")
        .scalar()
        or 0
    )
    emails_24h_failed = (
        platform_db.query(func.count(EmailDeliveryLog.id))
        .filter(EmailDeliveryLog.created_at >= since_24h, EmailDeliveryLog.status != "SENT")
        .scalar()
        or 0
    )
    recent_errors = (
        platform_db.query(func.count(PlatformErrorEvent.id))
        .filter(PlatformErrorEvent.created_at >= since_24h)
        .scalar()
        or 0
    )
    return {
        "businesses": {"total": biz_total, "active": biz_active, "suspended": biz_suspended, "archived": biz_archived},
        "users": {"total": user_total, "active": user_active, "developers": dev_count},
        "subscriptions": sub_breakdown,
        "active_support_sessions": active_support,
        "stored_backups": total_backups,
        "emails_24h": {"sent": emails_24h_sent, "failed": emails_24h_failed},
        "errors_24h": recent_errors,
    }


def list_businesses_paginated(
    db: Session,
    search: str | None = None,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    p, ps, offset = _clamp_page(page, page_size)
    q = db.query(Business)
    if status_filter and status_filter in {s.value for s in BusinessStatus}:
        q = q.filter(Business.status == BusinessStatus(status_filter))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        q = q.filter(or_(Business.name.ilike(pat), Business.gstin.ilike(pat), Business.state.ilike(pat)))

    total = q.count()
    rows = q.order_by(Business.id.desc()).offset(offset).limit(ps).all()
    biz_ids = [b.id for b in rows]
    owner_ids = {b.owner_id for b in rows}

    owners = {u.id: u.email for u in db.query(User).filter(User.id.in_(owner_ids)).all()} if owner_ids else {}
    inv_counts = dict(db.query(Invoice.business_id, func.count(Invoice.id)).filter(Invoice.business_id.in_(biz_ids)).group_by(Invoice.business_id).all()) if biz_ids else {}
    cust_counts = dict(db.query(Customer.business_id, func.count(Customer.id)).filter(Customer.business_id.in_(biz_ids)).group_by(Customer.business_id).all()) if biz_ids else {}
    prod_counts = dict(db.query(Product.business_id, func.count(Product.id)).filter(Product.business_id.in_(biz_ids)).group_by(Product.business_id).all()) if biz_ids else {}
    mem_counts = dict(db.query(BusinessMembership.business_id, func.count(BusinessMembership.id)).filter(BusinessMembership.business_id.in_(biz_ids), BusinessMembership.status == MembershipStatus.ACTIVE).group_by(BusinessMembership.business_id).all()) if biz_ids else {}

    subs = {
        sub.business_id: (sub, plan)
        for sub, plan in db.query(BusinessSubscription, SubscriptionPlan)
        .join(SubscriptionPlan, BusinessSubscription.plan_id == SubscriptionPlan.id)
        .filter(BusinessSubscription.business_id.in_(biz_ids))
        .all()
    } if biz_ids else {}
    settings_map = {s.business_id: s for s in db.query(BusinessSettings).filter(BusinessSettings.business_id.in_(biz_ids)).all()} if biz_ids else {}

    items = []
    for b in rows:
        sub_pair = subs.get(b.id)
        bs = settings_map.get(b.id)
        items.append(
            {
                "id": b.id,
                "name": b.name,
                "slug": b.slug,
                "gstin": b.gstin,
                "state": b.state,
                "state_code": b.state_code,
                "business_type": b.business_type,
                "status": b.status.value,
                "suspended_reason": b.suspended_reason,
                "suspended_at": b.suspended_at.isoformat() if b.suspended_at else None,
                "active": b.active,
                "owner_id": b.owner_id,
                "owner_email": owners.get(b.owner_id, "-"),
                "member_count": int(mem_counts.get(b.id, 0)),
                "invoice_count": int(inv_counts.get(b.id, 0)),
                "customer_count": int(cust_counts.get(b.id, 0)),
                "product_count": int(prod_counts.get(b.id, 0)),
                "subscription_status": sub_pair[0].status.value if sub_pair else "NONE",
                "plan_code": sub_pair[1].code if sub_pair else None,
                "plan_name": sub_pair[1].name if sub_pair else None,
                "last_backup_at": bs.last_backup_at.isoformat() if (bs and bs.last_backup_at) else None,
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }
        )
    return {"items": items, "total": total, "page": p, "page_size": ps}


def get_business_metadata(db: Session, business_id: int) -> dict:
    b = db.get(Business, business_id)
    if not b:
        raise HTTPException(404, "Business not found")
    owner = db.get(User, b.owner_id)
    bs = b.settings
    members = (
        db.query(BusinessMembership, User)
        .join(User, BusinessMembership.user_id == User.id)
        .filter(BusinessMembership.business_id == b.id)
        .order_by(BusinessMembership.id.asc())
        .all()
    )
    sub_pair = (
        db.query(BusinessSubscription, SubscriptionPlan)
        .join(SubscriptionPlan, BusinessSubscription.plan_id == SubscriptionPlan.id)
        .filter(BusinessSubscription.business_id == b.id)
        .first()
    )
    latest_bkp = (
        db.query(BusinessBackup)
        .filter_by(business_id=b.id)
        .order_by(BusinessBackup.id.desc())
        .first()
    )
    return {
        "id": b.id,
        "name": b.name,
        "slug": b.slug,
        "gstin": b.gstin,
        "address": b.address,
        "city": b.city,
        "state": b.state,
        "state_code": b.state_code,
        "pincode": b.pincode,
        "phone": b.phone,
        "email": b.email,
        "website": b.website,
        "business_type": b.business_type,
        "status": b.status.value,
        "suspended_reason": b.suspended_reason,
        "suspended_at": b.suspended_at.isoformat() if b.suspended_at else None,
        "owner_email": owner.email if owner else "-",
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "counts": {
            "invoices": db.query(func.count(Invoice.id)).filter_by(business_id=b.id).scalar() or 0,
            "customers": db.query(func.count(Customer.id)).filter_by(business_id=b.id).scalar() or 0,
            "products": db.query(func.count(Product.id)).filter_by(business_id=b.id).scalar() or 0,
            "backups": db.query(func.count(BusinessBackup.id)).filter_by(business_id=b.id).scalar() or 0,
        },
        "settings_summary": {
            "active_financial_year": bs.active_financial_year if bs else None,
            "invoice_prefix": bs.invoice_prefix if bs else None,
            "auto_backup_enabled": bs.auto_backup_enabled if bs else False,
            "last_backup_at": bs.last_backup_at.isoformat() if (bs and bs.last_backup_at) else None,
        },
        "latest_backup": {
            "id": latest_bkp.id,
            "label": latest_bkp.label,
            "checksum_sha256": latest_bkp.checksum_sha256,
            "encrypted": latest_bkp.encrypted,
            "size_bytes": latest_bkp.size_bytes,
            "created_at": latest_bkp.created_at.isoformat() if latest_bkp.created_at else None,
        }
        if latest_bkp
        else None,
        "subscription": {
            "plan_code": sub_pair[1].code,
            "plan_name": sub_pair[1].name,
            "status": sub_pair[0].status.value,
            "billing_cycle": normalize_billing_cycle(getattr(sub_pair[0], "billing_cycle", None)),
            "trial_ends_at": sub_pair[0].trial_ends_at.isoformat() if sub_pair[0].trial_ends_at else None,
            "current_period_end": sub_pair[0].current_period_end.isoformat() if sub_pair[0].current_period_end else None,
        }
        if sub_pair
        else None,
        "members": [
            {
                "membership_id": m.id,
                "user_id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "role": m.role.value,
                "status": m.status.value,
            }
            for (m, u) in members
        ],
    }


def list_users_paginated(
    db: Session,
    search: str | None = None,
    role_filter: str | None = None,
    active_filter: bool | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    p, ps, offset = _clamp_page(page, page_size)
    pa_map = {pa.user_id: pa for pa in db.query(PlatformAdmin).filter_by(is_active=True).all()}
    dev_ids = list(pa_map.keys())

    q = db.query(User).filter(User.deleted_at.is_(None))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        q = q.filter(or_(User.email.ilike(pat), User.full_name.ilike(pat)))
    if active_filter is not None:
        q = q.filter(User.active.is_(active_filter))
    if role_filter == "DEVELOPER":
        q = q.filter(User.id.in_(dev_ids) if dev_ids else text("1 = 0"))
    elif role_filter in ("ADMIN", "ACCOUNTANT"):
        q = q.filter(User.role == UserRole(role_filter))

    total = q.count()
    users = q.order_by(User.id.desc()).offset(offset).limit(ps).all()
    uids = [u.id for u in users]

    mem_rows = (
        db.query(BusinessMembership, Business)
        .join(Business, BusinessMembership.business_id == Business.id)
        .filter(BusinessMembership.user_id.in_(uids))
        .all()
    ) if uids else []
    mem_by_user: dict[int, list[dict]] = {}
    for m, b in mem_rows:
        mem_by_user.setdefault(m.user_id, []).append(
            {"business_id": b.id, "business_name": b.name, "role": m.role.value, "status": m.status.value}
        )

    items = []
    for u in users:
        is_dev = u.id in pa_map
        items.append(
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "role": "DEVELOPER" if is_dev else u.role.value,
                "is_developer": is_dev,
                "platform_admin_notes": pa_map[u.id].notes if is_dev else None,
                "auth_provider": u.auth_provider,
                "email_verified": u.email_verified,
                "active": u.active,
                "business_id": u.business_id,
                "memberships": mem_by_user.get(u.id, []),
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
        )
    return {"items": items, "total": total, "page": p, "page_size": ps}


def set_platform_admin_access(
    db: Session,
    platform_db: Session,
    actor: User,
    target_user_id: int,
    grant: bool,
    notes: str | None = None,
    ip_address: str | None = None,
) -> dict:
    target = db.get(User, target_user_id)
    if not target or target.deleted_at is not None:
        raise HTTPException(404, "User not found")
    if target.id == actor.id and not grant:
        raise HTTPException(400, "Cannot revoke your own Developer access")

    now = _now_naive()
    pa = db.get(PlatformAdmin, target.id)
    was_active = bool(pa and pa.is_active)
    if grant:
        if not pa:
            pa = PlatformAdmin(
                user_id=target.id,
                is_active=True,
                mfa_enforced=False,
                provisioned_by=actor.id,
                notes=(notes or f"Granted by {actor.email}").strip(),
            )
            db.add(pa)
        else:
            pa.is_active = True
            pa.provisioned_by = actor.id
            if notes:
                pa.notes = notes.strip()
    else:
        if pa:
            pa.is_active = False
            if notes:
                pa.notes = notes.strip()
        target.token_version += 1
        db.query(UserSession).filter(
            UserSession.user_id == target.id,
            UserSession.context_type == "DEVELOPER",
            UserSession.revoked_at.is_(None),
        ).update({"revoked_at": now})

    db.commit()
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="PLATFORM_ADMIN_GRANTED" if grant else "PLATFORM_ADMIN_REVOKED",
        entity_type="PLATFORM_ADMIN",
        entity_id=target.id,
        details=f"{'Granted' if grant else 'Revoked'} Developer privileges for {target.email}",
        before_values={"is_developer": was_active},
        after_values={"is_developer": grant, "notes": notes},
        ip_address=ip_address,
        commit=True,
    )
    return {"user_id": target.id, "email": target.email, "is_developer": grant}


def list_subscriptions_view(
    db: Session,
    search: str | None = None,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    p, ps, offset = _clamp_page(page, page_size)
    plans = db.query(SubscriptionPlan).order_by(SubscriptionPlan.id.asc()).all()

    q = (
        db.query(BusinessSubscription, Business, SubscriptionPlan)
        .join(Business, BusinessSubscription.business_id == Business.id)
        .join(SubscriptionPlan, BusinessSubscription.plan_id == SubscriptionPlan.id)
    )
    if status_filter and status_filter in {s.value for s in SubscriptionStatus}:
        q = q.filter(BusinessSubscription.status == SubscriptionStatus(status_filter))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        q = q.filter(or_(Business.name.ilike(pat), SubscriptionPlan.code.ilike(pat), SubscriptionPlan.name.ilike(pat)))

    total = q.count()
    rows = q.order_by(BusinessSubscription.id.desc()).offset(offset).limit(ps).all()
    hist_rows = (
        db.query(SubscriptionHistory, Business, SubscriptionPlan)
        .join(Business, SubscriptionHistory.business_id == Business.id)
        .join(SubscriptionPlan, SubscriptionHistory.plan_id == SubscriptionPlan.id)
        .order_by(SubscriptionHistory.id.desc())
        .limit(30)
        .all()
    )
    req_rows = (
        db.query(SubscriptionPaymentRequest, Business, SubscriptionPlan, User)
        .join(Business, SubscriptionPaymentRequest.business_id == Business.id)
        .join(SubscriptionPlan, SubscriptionPaymentRequest.plan_id == SubscriptionPlan.id)
        .join(User, SubscriptionPaymentRequest.requested_by_user_id == User.id)
        .order_by(
            (SubscriptionPaymentRequest.status == "PENDING").desc(),
            SubscriptionPaymentRequest.id.desc(),
        )
        .limit(50)
        .all()
    )
    return {
        "plans": [
            {
                "id": pl.id,
                "code": pl.code,
                "name": pl.name,
                "description": pl.description,
                "price_inr_monthly": str(pl.price_inr_monthly),
                "price_inr_yearly": str(pl.price_inr_yearly),
                "trial_days": pl.trial_days,
                "grace_period_days": pl.grace_period_days,
                "max_users": pl.max_users,
                "max_invoices_per_month": pl.max_invoices_per_month,
                "max_customers": pl.max_customers,
                "max_products": pl.max_products,
                "max_storage_mb": pl.max_storage_mb,
                "features_json": pl.features_json,
                "active": pl.active,
            }
            for pl in plans
        ],
        "items": [
            {
                "id": sub.id,
                "business_id": b.id,
                "business_name": b.name,
                "business_status": b.status.value,
                "plan_id": pl.id,
                "plan_code": pl.code,
                "plan_name": pl.name,
                "status": sub.status.value,
                "billing_cycle": normalize_billing_cycle(getattr(sub, "billing_cycle", None)),
                "effective_price_inr": str(effective_plan_price(pl, getattr(sub, "billing_cycle", None))),
                "price_inr_monthly": str(pl.price_inr_monthly),
                "price_inr_yearly": str(pl.price_inr_yearly),
                "trial_ends_at": sub.trial_ends_at.isoformat() if sub.trial_ends_at else None,
                "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
                "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
                "grace_ends_at": sub.grace_ends_at.isoformat() if sub.grace_ends_at else None,
                "usage": get_business_usage(db, b.id),
                "limits": {
                    "max_users": pl.max_users,
                    "max_invoices_per_month": pl.max_invoices_per_month,
                    "max_customers": pl.max_customers,
                    "max_products": pl.max_products,
                    "max_storage_mb": pl.max_storage_mb,
                },
                "updated_at": sub.updated_at.isoformat() if sub.updated_at else None,
            }
            for (sub, b, pl) in rows
        ],
        "payment_requests": [
            {
                "id": pr.id,
                "business_id": b.id,
                "business_name": b.name,
                "requested_by_email": u.email,
                "plan_code": pl.code,
                "plan_name": pl.name,
                "billing_cycle": pr.billing_cycle,
                "amount_inr": str(pr.amount_inr),
                "payment_mode": pr.payment_mode,
                "payment_reference": pr.payment_reference,
                "notes": pr.notes,
                "status": pr.status,
                "review_notes": pr.review_notes,
                "created_at": pr.created_at.isoformat() if pr.created_at else None,
            }
            for (pr, b, pl, u) in req_rows
        ],
        "history": [
            {
                "id": h.id,
                "business_id": b.id,
                "business_name": b.name,
                "plan_code": pl.code,
                "event_type": h.event_type,
                "billing_cycle": h.billing_cycle,
                "effective_to": h.effective_to.isoformat() if h.effective_to else None,
                "notes": h.notes,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
            for (h, b, pl) in hist_rows
        ],
        "total": total,
        "page": p,
        "page_size": ps,
    }


def upsert_subscription_plan(
    db: Session,
    platform_db: Session,
    actor: User,
    data: dict,
    ip_address: str | None = None,
) -> dict:
    code = data["code"].strip().upper()
    pl = db.query(SubscriptionPlan).filter_by(code=code).first()
    created = pl is None
    if not pl:
        pl = SubscriptionPlan(code=code, name=data["name"].strip())
        db.add(pl)
    pl.name = data["name"].strip()
    pl.description = (data.get("description") or "").strip() or None
    pl.price_inr_monthly = Decimal(str(data.get("price_inr_monthly", "0")))
    pl.price_inr_yearly = Decimal(str(data.get("price_inr_yearly", "0")))
    pl.trial_days = int(data.get("trial_days", 14))
    pl.grace_period_days = int(data.get("grace_period_days", 7))
    pl.max_users = data.get("max_users")
    pl.max_invoices_per_month = data.get("max_invoices_per_month")
    pl.max_customers = data.get("max_customers")
    pl.max_products = data.get("max_products")
    pl.max_storage_mb = data.get("max_storage_mb")
    pl.features_json = data.get("features_json") or "{}"
    pl.active = bool(data.get("active", True))
    db.commit()
    db.refresh(pl)
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="SUBSCRIPTION_PLAN_CREATED" if created else "SUBSCRIPTION_PLAN_UPDATED",
        entity_type="SUBSCRIPTION_PLAN",
        entity_id=pl.code,
        details=f"Saved plan {pl.code} ({pl.name})",
        after_values={"code": pl.code, "name": pl.name, "active": pl.active},
        ip_address=ip_address,
        commit=True,
    )
    return {"id": pl.id, "code": pl.code, "name": pl.name, "active": pl.active}


def update_business_subscription(
    db: Session,
    platform_db: Session,
    actor: User,
    business_id: int,
    data: dict,
    ip_address: str | None = None,
) -> dict:
    b = db.get(Business, business_id)
    if not b:
        raise HTTPException(404, "Business not found")
    pl = db.query(SubscriptionPlan).filter_by(code=data["plan_code"].strip().upper()).first()
    if not pl:
        raise HTTPException(404, "Subscription plan not found")
    next_status = SubscriptionStatus(data["status"])

    sub = db.query(BusinessSubscription).filter_by(business_id=b.id).first()
    if sub and next_status not in VALID_STATUS_TRANSITIONS.get(sub.status, set()):
        raise HTTPException(422, f"Invalid subscription transition from {sub.status.value} to {next_status.value}")

    now = _now_naive()
    prev_cycle = normalize_billing_cycle(getattr(sub, "billing_cycle", None)) if sub else "MONTHLY"
    next_cycle = normalize_billing_cycle(data.get("billing_cycle")) if data.get("billing_cycle") else prev_cycle
    prev = {"plan_id": sub.plan_id, "status": sub.status.value, "billing_cycle": prev_cycle} if sub else None
    if not sub:
        sub = BusinessSubscription(business_id=b.id, plan_id=pl.id, status=next_status, billing_cycle=next_cycle, auto_renew=False)
        db.add(sub)
    sub.plan_id = pl.id
    sub.status = next_status
    sub.billing_cycle = next_cycle
    sub.trial_ends_at = datetime.combine(data["trial_ends_at"], datetime.min.time()) if data.get("trial_ends_at") else None
    sub.current_period_start = datetime.combine(data["current_period_start"], datetime.min.time()) if data.get("current_period_start") else None
    sub.current_period_end = datetime.combine(data["current_period_end"], datetime.min.time()) if data.get("current_period_end") else None
    sub.grace_ends_at = datetime.combine(data["grace_ends_at"], datetime.min.time()) if data.get("grace_ends_at") else None
    if next_status == SubscriptionStatus.PAST_DUE and not sub.past_due_since:
        sub.past_due_since = now
    elif next_status == SubscriptionStatus.ACTIVE:
        sub.past_due_since = None
        sub.suspended_at = None
        sub.cancelled_at = None
    elif next_status == SubscriptionStatus.SUSPENDED:
        sub.suspended_at = now
    elif next_status == SubscriptionStatus.CANCELLED:
        sub.cancelled_at = now
    if data.get("notes"):
        sub.notes = str(data["notes"]).strip()
    db.flush()

    db.add(
        SubscriptionHistory(
            business_id=b.id,
            plan_id=pl.id,
            event_type=f"STATUS_{next_status.value}",
            billing_cycle=next_cycle,
            effective_from=sub.current_period_start,
            effective_to=sub.grace_ends_at or sub.current_period_end or sub.trial_ends_at,
            payment_reference=str(data["payment_reference"]).strip() if data.get("payment_reference") else None,
            actor_user_id=actor.id,
            notes=(data.get("notes") or f"Assigned {pl.code} ({next_status.value}, {next_cycle})").strip(),
        )
    )
    db.commit()
    db.refresh(sub)

    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="BUSINESS_SUBSCRIPTION_UPDATED",
        entity_type="SUBSCRIPTION",
        entity_id=sub.id,
        target_business_id=b.id,
        details=f"Updated {b.name} subscription to {pl.code} ({next_status.value}, {next_cycle})",
        before_values=prev,
        after_values={"plan_code": pl.code, "status": next_status.value, "billing_cycle": next_cycle},
        ip_address=ip_address,
        commit=True,
    )
    return {"id": sub.id, "business_id": b.id, "plan_code": pl.code, "status": sub.status.value}


def get_system_health(db: Session, platform_db: Session) -> dict:
    app_ok, app_ms = False, None
    t0 = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        app_ok = True
        app_ms = round((time.perf_counter() - t0) * 1000, 2)
    except Exception:
        app_ok = False

    plat_ok, plat_ms = False, None
    t1 = time.perf_counter()
    try:
        platform_db.execute(text("SELECT 1"))
        plat_ok = True
        plat_ms = round((time.perf_counter() - t1) * 1000, 2)
    except Exception:
        plat_ok = False

    s = get_settings()
    errors = (
        platform_db.query(PlatformErrorEvent)
        .order_by(PlatformErrorEvent.id.desc())
        .limit(30)
        .all()
    )
    failed_logins = (
        db.query(LoginEvent)
        .filter(LoginEvent.success.is_(False))
        .order_by(LoginEvent.id.desc())
        .limit(15)
        .all()
    )
    return {
        "api_status": "ok",
        "app_db": {"connected": app_ok, "latency_ms": app_ms, "dialect": db.bind.dialect.name if db.bind else "unknown"},
        "platform_db": {"connected": plat_ok, "latency_ms": plat_ms, "separate": bool(s.platform_database_url)},
        "email_service": {
            "configured": is_email_configured(),
            "provider": "resend" if s.resend_api_key else ("smtp" if s.smtp_host else "unconfigured"),
        },
        "google_oauth_enabled": bool(s.google_client_id),
        "recent_errors": [
            {
                "id": e.id,
                "source": e.source,
                "path": e.path,
                "status_code": e.status_code,
                "error_type": e.error_type,
                "summary": e.summary,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in errors
        ],
        "recent_failed_logins": [
            {
                "id": ev.id,
                "email": ev.email,
                "ip_address": ev.ip_address,
                "failure_reason": ev.failure_reason,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in failed_logins
        ],
    }


def list_email_logs_paginated(
    platform_db: Session,
    search: str | None = None,
    event_type: str | None = None,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict:
    p, ps, offset = _clamp_page(page, page_size)
    q = platform_db.query(EmailDeliveryLog)
    if event_type and event_type.strip():
        q = q.filter(EmailDeliveryLog.event_type == event_type.strip().upper())
    if status_filter and status_filter.strip():
        q = q.filter(EmailDeliveryLog.status == status_filter.strip().upper())
    if search and search.strip():
        pat = f"%{search.strip()}%"
        q = q.filter(or_(EmailDeliveryLog.recipient_email.ilike(pat), EmailDeliveryLog.error_summary.ilike(pat)))
    total = q.count()
    rows = q.order_by(EmailDeliveryLog.id.desc()).offset(offset).limit(ps).all()
    return {
        "items": [
            {
                "id": r.id,
                "business_id": r.business_id,
                "event_type": r.event_type,
                "recipient_email": r.recipient_email,
                "provider": r.provider,
                "status": r.status,
                "error_summary": _sanitize_error_text(r.error_summary) if r.error_summary else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": total,
        "page": p,
        "page_size": ps,
    }


def list_platform_audit_logs_paginated(
    db: Session,
    platform_db: Session,
    search: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    business_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict:
    p, ps, offset = _clamp_page(page, page_size)
    q = platform_db.query(PlatformAuditLog)
    if action and action.strip():
        q = q.filter(PlatformAuditLog.action.ilike(f"%{action.strip()}%"))
    if entity_type and entity_type.strip():
        q = q.filter(PlatformAuditLog.entity_type == entity_type.strip().upper())
    if business_id is not None:
        q = q.filter(PlatformAuditLog.target_business_id == business_id)
    if search and search.strip():
        pat = f"%{search.strip()}%"
        q = q.filter(
            or_(
                PlatformAuditLog.action.ilike(pat),
                PlatformAuditLog.details.ilike(pat),
                PlatformAuditLog.entity_type.ilike(pat),
            )
        )
    total = q.count()
    rows = q.order_by(PlatformAuditLog.id.desc()).offset(offset).limit(ps).all()
    actor_ids = {r.actor_user_id for r in rows if r.actor_user_id}
    actors = {u.id: u.email for u in db.query(User).filter(User.id.in_(actor_ids)).all()} if actor_ids else {}
    return {
        "items": [
            {
                "id": r.id,
                "actor_user_id": r.actor_user_id,
                "actor_email": actors.get(r.actor_user_id, "-") if r.actor_user_id else "system",
                "actor_role": r.actor_role,
                "target_business_id": r.target_business_id,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "details": r.details,
                "before_json": r.before_json,
                "after_json": r.after_json,
                "ip_address": r.ip_address,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": total,
        "page": p,
        "page_size": ps,
    }


def list_support_sessions_paginated(
    db: Session,
    active_only: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    p, ps, offset = _clamp_page(page, page_size)
    now = _now_naive()
    q = db.query(SupportAccessSession)
    if active_only:
        q = q.filter(SupportAccessSession.revoked_at.is_(None), SupportAccessSession.expires_at > now)
    total = q.count()
    rows = q.order_by(SupportAccessSession.id.desc()).offset(offset).limit(ps).all()
    biz_ids = {r.business_id for r in rows}
    dev_ids = {r.developer_user_id for r in rows}
    biz_names = {b.id: b.name for b in db.query(Business).filter(Business.id.in_(biz_ids)).all()} if biz_ids else {}
    dev_emails = {u.id: u.email for u in db.query(User).filter(User.id.in_(dev_ids)).all()} if dev_ids else {}
    return {
        "items": [
            {
                "id": r.id,
                "business_id": r.business_id,
                "business_name": biz_names.get(r.business_id, f"#{r.business_id}"),
                "developer_email": dev_emails.get(r.developer_user_id, "-"),
                "reason": r.reason,
                "expires_at": r.expires_at.isoformat(),
                "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
                "active": r.revoked_at is None and now <= r.expires_at,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": total,
        "page": p,
        "page_size": ps,
    }


def list_backup_status_paginated(
    db: Session,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    p, ps, offset = _clamp_page(page, page_size)
    q = db.query(Business)
    if search and search.strip():
        q = q.filter(Business.name.ilike(f"%{search.strip()}%"))
    total = q.count()
    businesses = q.order_by(Business.id.desc()).offset(offset).limit(ps).all()
    biz_ids = [b.id for b in businesses]

    settings_map = {s.business_id: s for s in db.query(BusinessSettings).filter(BusinessSettings.business_id.in_(biz_ids)).all()} if biz_ids else {}
    bkps = (
        db.query(BusinessBackup)
        .filter(BusinessBackup.business_id.in_(biz_ids))
        .order_by(BusinessBackup.id.desc())
        .all()
    ) if biz_ids else []
    counts_by_biz: dict[int, int] = {}
    latest_by_biz: dict[int, BusinessBackup] = {}
    for bkp in bkps:
        counts_by_biz[bkp.business_id] = counts_by_biz.get(bkp.business_id, 0) + 1
        if bkp.business_id not in latest_by_biz:
            latest_by_biz[bkp.business_id] = bkp

    items = []
    for b in businesses:
        bs = settings_map.get(b.id)
        latest = latest_by_biz.get(b.id)
        items.append(
            {
                "business_id": b.id,
                "business_name": b.name,
                "business_status": b.status.value,
                "auto_backup_enabled": bool(bs.auto_backup_enabled) if bs else False,
                "last_backup_at": bs.last_backup_at.isoformat() if (bs and bs.last_backup_at) else None,
                "stored_snapshots": counts_by_biz.get(b.id, 0),
                "latest_label": latest.label if latest else None,
                "latest_checksum_sha256": latest.checksum_sha256 if latest else None,
                "latest_encrypted": latest.encrypted if latest else None,
                "latest_size_bytes": latest.size_bytes if latest else None,
                "latest_created_at": latest.created_at.isoformat() if (latest and latest.created_at) else None,
            }
        )
    return {"items": items, "total": total, "page": p, "page_size": ps}
