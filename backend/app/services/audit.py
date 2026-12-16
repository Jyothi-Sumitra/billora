from datetime import date, datetime
import json
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models import AuditLog, Business, BusinessSettings, LoginEvent, PlatformAuditLog, User
from app.services.financial_year import date_to_fy_short

SENSITIVE_KEYS = {"password", "password_hash", "new_password", "current_password", "secret", "secret_key", "token", "access_token"}


def _mask_account_number(val: str) -> str:
    clean = str(val).strip()
    if len(clean) <= 4:
        return "****"
    return f"{'*' * (len(clean) - 4)}{clean[-4:]}"


def _sanitize_dict(payload: dict | None) -> str | None:
    if payload is None:
        return None
    sanitized = {}
    for k, v in payload.items():
        kl = k.lower()
        if kl in SENSITIVE_KEYS or "password" in kl or "secret" in kl or "token" in kl:
            sanitized[k] = "[REDACTED]"
        elif kl == "account_number" and v:
            sanitized[k] = _mask_account_number(str(v))
        elif isinstance(v, (date, datetime)):
            sanitized[k] = v.isoformat()
        else:
            sanitized[k] = v
    return json.dumps(sanitized, default=str)


def parse_closed_fys(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except Exception:
        pass
    return [x.strip() for x in raw.split(",") if x.strip()]


def assert_period_open(business: Business, txn_date: date) -> None:
    s: BusinessSettings | None = business.settings
    if not s:
        return
    if s.locked_until_date and txn_date <= s.locked_until_date:
        raise HTTPException(
            409,
            f"Accounting period is locked up to {s.locked_until_date.isoformat()}. Unlock period in Settings -> Financial Year & Accounting to post entries on {txn_date.isoformat()}.",
        )
    fy = date_to_fy_short(txn_date)
    if fy in parse_closed_fys(s.closed_financial_years):
        raise HTTPException(
            409,
            f"Financial year {fy} is closed. Reopen FY {fy} in Settings -> Financial Year & Accounting to modify entries in that period.",
        )


def log_audit(
    db: Session,
    business_id: int,
    user: User | None,
    action: str,
    entity_type: str,
    entity_id: int | str | None = None,
    details: str = "",
    previous_values: dict | None = None,
    new_values: dict | None = None,
    ip_address: str | None = None,
    commit: bool = False,
) -> AuditLog:
    entry = AuditLog(
        business_id=business_id,
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details=details or f"{action} on {entity_type}",
        previous_values=_sanitize_dict(previous_values),
        new_values=_sanitize_dict(new_values),
        ip_address=ip_address,
    )
    db.add(entry)
    if commit:
        db.commit()
    return entry


def log_platform_audit(
    platform_db: Session,
    actor_user_id: int | None,
    actor_role: str | None,
    action: str,
    entity_type: str,
    entity_id: int | str | None = None,
    target_business_id: int | None = None,
    details: str = "",
    before_values: dict | None = None,
    after_values: dict | None = None,
    ip_address: str | None = None,
    correlation_id: str | None = None,
    commit: bool = False,
) -> PlatformAuditLog:
    entry = PlatformAuditLog(
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        target_business_id=target_business_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        correlation_id=correlation_id,
        details=details or f"{action} on {entity_type}",
        before_json=_sanitize_dict(before_values),
        after_json=_sanitize_dict(after_values),
        ip_address=ip_address,
    )
    platform_db.add(entry)
    if commit:
        platform_db.commit()
    return entry


def record_login_event(
    db: Session,
    email: str,
    success: bool,
    user: User | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    failure_reason: str | None = None,
) -> None:
    biz_id = user.business_id if user else None
    if not biz_id and user and user.business:
        biz_id = user.business.id
    db.add(
        LoginEvent(
            business_id=biz_id,
            user_id=user.id if user else None,
            email=email.strip().lower(),
            success=success,
            ip_address=ip_address,
            user_agent=(user_agent or "")[:255] or None,
            failure_reason=failure_reason,
        )
    )
    db.commit()
