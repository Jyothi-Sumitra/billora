from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
import hmac
import json
import threading
import time
from typing import Callable
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import HTTPException
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    BackgroundJobDefinition,
    BackgroundJobExecution,
    BusinessInvitation,
    EmailDeliveryLog,
    EmailOtp,
    InvitationStatus,
    NotificationOutbox,
    PasswordResetToken,
    PlatformErrorEvent,
    User,
    UserSession,
)
from app.services.audit import log_platform_audit
from app.services.mailer import is_email_configured, log_email_delivery, sanitize_log_text, send_email
from app.services.subscriptions import check_usage_approaching_limits, process_all_subscriptions_lifecycle

_PROCESS_JOB_LOCK = threading.RLock()

JobHandlerFn = Callable[[Session, Session], dict]
_CUSTOM_HANDLERS: dict[str, JobHandlerFn] = {}

DEFAULT_JOB_CATALOG: list[dict] = [
    {
        "job_key": "subscription_lifecycle_sweep",
        "name": "Subscription Lifecycle Sweep",
        "job_type": "SUBSCRIPTION",
        "description": "Idempotently detects trial expiry, billing period end, grace period expiry, and emits deduplicated notices (LEGACY_EXEMPT protected).",
        "cron_expression": "*/15 * * * *",
        "interval_minutes": 15,
        "timezone": "Asia/Kolkata",
        "max_retries": 3,
    },
    {
        "job_key": "subscription_usage_alerts",
        "name": "Plan Quota & Usage Alerts",
        "job_type": "NOTIFICATIONS",
        "description": "Detects tenants at >=80% or 100% plan limits and enqueues deduplicated warning emails.",
        "cron_expression": "0 * * * *",
        "interval_minutes": 60,
        "timezone": "Asia/Kolkata",
        "max_retries": 3,
    },
    {
        "job_key": "notification_retry_dispatch",
        "name": "Notification Outbox & Retry Worker",
        "job_type": "NOTIFICATIONS",
        "description": "Dispatches pending notifications and retries transient email failures with exponential backoff; monitors failed invitation/security emails.",
        "cron_expression": "*/5 * * * *",
        "interval_minutes": 5,
        "timezone": "Asia/Kolkata",
        "max_retries": 3,
    },
    {
        "job_key": "session_and_token_cleanup",
        "name": "Expired Invitations & Token Cleanup",
        "job_type": "MAINTENANCE",
        "description": "Marks overdue pending invitations as EXPIRED and prunes stale consumed OTPs/reset tokens/revoked sessions without touching financial data.",
        "cron_expression": "0 2 * * *",
        "interval_minutes": 1440,
        "timezone": "Asia/Kolkata",
        "max_retries": 2,
    },
]


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def compute_next_run_utc(now_utc: datetime, interval_minutes: int, tz_name: str) -> datetime:
    """Compute next scheduled run anchored in the job's configured IANA timezone, returned as UTC naive datetime."""
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    aware_utc = now_utc.replace(tzinfo=timezone.utc)
    local_now = aware_utc.astimezone(tz)
    local_next = local_now + timedelta(minutes=max(1, int(interval_minutes or 15)))
    return local_next.astimezone(timezone.utc).replace(tzinfo=None)


def validate_timezone_name(tz_name: str) -> str:
    try:
        ZoneInfo(tz_name)
        return tz_name
    except ZoneInfoNotFoundError as exc:
        raise HTTPException(422, f"Unknown IANA timezone: {tz_name}") from exc


def seed_default_jobs(platform_db: Session) -> list[BackgroundJobDefinition]:
    now = _now_naive()
    existing = {j.job_key: j for j in platform_db.query(BackgroundJobDefinition).all()}
    dirty = False
    for spec in DEFAULT_JOB_CATALOG:
        if spec["job_key"] not in existing:
            rec = BackgroundJobDefinition(
                job_key=spec["job_key"],
                name=spec["name"],
                job_type=spec["job_type"],
                description=spec["description"],
                cron_expression=spec["cron_expression"],
                interval_minutes=spec["interval_minutes"],
                timezone=spec["timezone"],
                max_retries=spec["max_retries"],
                is_paused=False,
                last_status="IDLE",
                retry_count=0,
                next_run_at=now,
            )
            platform_db.add(rec)
            dirty = True
    if dirty:
        try:
            platform_db.commit()
        except IntegrityError:
            platform_db.rollback()
    return platform_db.query(BackgroundJobDefinition).order_by(BackgroundJobDefinition.job_key.asc()).all()


def register_job_handler(job_key: str, fn: JobHandlerFn | None) -> None:
    """Register or clear an override handler (used for deterministic retry/failure tests)."""
    if fn is None:
        _CUSTOM_HANDLERS.pop(job_key, None)
    else:
        _CUSTOM_HANDLERS[job_key] = fn


def _run_subscription_lifecycle_job(db: Session, platform_db: Session) -> dict:
    # System sweep does not need a specific user; log under system execution
    from app.models import Business
    from app.services.subscriptions import evaluate_business_subscription, get_or_bootstrap_subscription

    businesses = db.query(Business).filter(Business.deleted_at.is_(None)).all()
    evaluated = 0
    transitioned = 0
    warnings_total = 0
    for b in businesses:
        sub, _ = get_or_bootstrap_subscription(db, b)
        prev = sub.status
        after_sub, _, warnings = evaluate_business_subscription(db, platform_db, b, notify=True)
        evaluated += 1
        warnings_total += len(warnings)
        if after_sub.status != prev:
            transitioned += 1
    return {"evaluated_businesses": evaluated, "transitioned": transitioned, "active_warnings": warnings_total}


def _run_usage_alerts_job(db: Session, platform_db: Session) -> dict:
    return check_usage_approaching_limits(db, platform_db)


def process_notification_outbox(platform_db: Session, max_batch: int = 50) -> dict:
    now = _now_naive()
    due_items = (
        platform_db.query(NotificationOutbox)
        .filter(
            NotificationOutbox.status.in_(["PENDING", "RETRYING"]),
            or_(NotificationOutbox.next_retry_at.is_(None), NotificationOutbox.next_retry_at <= now),
        )
        .order_by(NotificationOutbox.created_at.asc(), NotificationOutbox.id.asc())
        .limit(max_batch)
        .all()
    )
    sent = 0
    retrying = 0
    failed_permanent = 0
    configured = is_email_configured()

    for item in due_items:
        item.attempt_count += 1
        if not configured:
            err = "Email provider not configured; retry scheduled"
            item.last_error = err
            if item.attempt_count >= item.max_attempts:
                item.status = "FAILED_PERMANENT"
                item.next_retry_at = None
                failed_permanent += 1
            else:
                item.status = "RETRYING"
                item.next_retry_at = now + timedelta(minutes=2 * item.attempt_count)
                retrying += 1
            platform_db.commit()
            continue

        try:
            send_email(item.recipient_email, item.subject, item.body_html, item.body_text)
            item.status = "SENT"
            item.sent_at = _now_naive()
            item.next_retry_at = None
            item.last_error = None
            platform_db.commit()
            log_email_delivery(
                platform_db,
                event_type=item.notification_type,
                recipient_email=item.recipient_email,
                status="SENT",
                business_id=item.business_id,
            )
            sent += 1
        except Exception as exc:
            err_clean = sanitize_log_text(str(exc))
            item.last_error = err_clean or "Email delivery failed"
            if item.attempt_count >= item.max_attempts:
                item.status = "FAILED_PERMANENT"
                item.next_retry_at = None
                failed_permanent += 1
            else:
                item.status = "RETRYING"
                item.next_retry_at = now + timedelta(minutes=2 * (2 ** max(0, item.attempt_count - 1)))
                retrying += 1
            platform_db.commit()
            log_email_delivery(
                platform_db,
                event_type=item.notification_type,
                recipient_email=item.recipient_email,
                status="FAILED",
                business_id=item.business_id,
                error_summary=err_clean,
            )

    failed_delivery_24h = (
        platform_db.query(EmailDeliveryLog)
        .filter(
            EmailDeliveryLog.status == "FAILED",
            EmailDeliveryLog.event_type.in_(["INVITATION", "PASSWORD_RESET", "SECURITY_ALERT", "OTP"]),
            EmailDeliveryLog.created_at >= now - timedelta(hours=24),
        )
        .count()
    )
    return {
        "processed": len(due_items),
        "sent": sent,
        "retrying": retrying,
        "failed_permanent": failed_permanent,
        "recent_auth_invite_failures_24h": failed_delivery_24h,
    }


def _run_notification_retry_job(_db: Session, platform_db: Session) -> dict:
    return process_notification_outbox(platform_db, max_batch=50)


def _run_session_token_cleanup_job(db: Session, platform_db: Session) -> dict:
    now = _now_naive()
    expired_invites = (
        db.query(BusinessInvitation)
        .filter(
            BusinessInvitation.status == InvitationStatus.PENDING,
            BusinessInvitation.expires_at < now,
        )
        .update({"status": InvitationStatus.EXPIRED}, synchronize_session=False)
    )
    pruned_sessions = (
        db.query(UserSession)
        .filter(
            or_(
                UserSession.expires_at < now - timedelta(days=30),
                UserSession.revoked_at < now - timedelta(days=30),
            )
        )
        .delete(synchronize_session=False)
    )
    db.commit()

    pruned_otps = (
        platform_db.query(EmailOtp)
        .filter(EmailOtp.expires_at < now - timedelta(days=7))
        .delete(synchronize_session=False)
    )
    pruned_resets = (
        platform_db.query(PasswordResetToken)
        .filter(PasswordResetToken.expires_at < now - timedelta(days=7))
        .delete(synchronize_session=False)
    )
    platform_db.commit()
    return {
        "expired_invitations": int(expired_invites or 0),
        "pruned_sessions": int(pruned_sessions or 0),
        "pruned_otps": int(pruned_otps or 0),
        "pruned_resets": int(pruned_resets or 0),
    }


_BUILTIN_HANDLERS: dict[str, JobHandlerFn] = {
    "subscription_lifecycle_sweep": _run_subscription_lifecycle_job,
    "subscription_usage_alerts": _run_usage_alerts_job,
    "notification_retry_dispatch": _run_notification_retry_job,
    "session_and_token_cleanup": _run_session_token_cleanup_job,
}


def recover_stale_running_jobs(platform_db: Session) -> int:
    """Release expired job leases caused by crashed/timed-out serverless functions."""
    now = _now_naive()
    stale_jobs = (
        platform_db.query(BackgroundJobDefinition)
        .filter(
            BackgroundJobDefinition.lock_token.is_not(None),
            BackgroundJobDefinition.lock_expires_at < now,
        )
        .all()
    )
    recovered = 0
    for job in stale_jobs:
        platform_db.query(BackgroundJobExecution).filter(
            BackgroundJobExecution.job_key == job.job_key,
            BackgroundJobExecution.status == "RUNNING",
        ).update(
            {
                "status": "INTERRUPTED",
                "finished_at": now,
                "error_message": "Lease expired before completion (interrupted or serverless timeout recovered safely).",
            },
            synchronize_session=False,
        )
        job.lock_token = None
        job.lock_expires_at = None
        job.last_status = "FAILED"
        job.last_error = "Previous run was interrupted and recovered safely."
        recovered += 1
    if recovered:
        platform_db.commit()
    return recovered


def _acquire_job_lease(platform_db: Session, job_key: str, lease_seconds: int = 300) -> tuple[BackgroundJobDefinition, str] | tuple[None, None]:
    recover_stale_running_jobs(platform_db)
    now = _now_naive()
    token = str(uuid4())
    expires = now + timedelta(seconds=lease_seconds)

    stmt = (
        update(BackgroundJobDefinition)
        .where(
            BackgroundJobDefinition.job_key == job_key,
            or_(
                BackgroundJobDefinition.lock_token.is_(None),
                BackgroundJobDefinition.lock_expires_at < now,
            ),
        )
        .values(lock_token=token, lock_expires_at=expires, last_status="RUNNING", last_run_at=now)
    )
    res = platform_db.execute(stmt)
    platform_db.commit()
    if (res.rowcount or 0) == 0:
        return None, None
    job = platform_db.get(BackgroundJobDefinition, job_key)
    return job, token


def execute_job(
    db: Session,
    platform_db: Session,
    job_key: str,
    trigger_source: str = "MANUAL",
    actor: User | None = None,
    idempotency_key: str | None = None,
    reset_retries: bool = False,
    ip_address: str | None = None,
) -> dict:
    seed_default_jobs(platform_db)
    target = platform_db.get(BackgroundJobDefinition, job_key)
    if not target:
        raise HTTPException(404, f"Background job '{job_key}' not found")

    if idempotency_key:
        existing_exec = (
            platform_db.query(BackgroundJobExecution)
            .filter_by(idempotency_key=idempotency_key)
            .first()
        )
        if existing_exec:
            return {
                "execution_id": existing_exec.id,
                "job_key": job_key,
                "status": existing_exec.status,
                "deduplicated": True,
                "summary": json.loads(existing_exec.summary_json) if existing_exec.summary_json else {},
            }

    handler = _CUSTOM_HANDLERS.get(job_key) or _BUILTIN_HANDLERS.get(job_key)
    if not handler:
        raise HTTPException(422, f"No execution handler registered for '{job_key}'")

    with _PROCESS_JOB_LOCK:
        job, lease_token = _acquire_job_lease(platform_db, job_key)
        if not job or not lease_token:
            raise HTTPException(409, f"Job '{job_key}' is already running concurrently.")

        if reset_retries:
            job.retry_count = 0
            platform_db.commit()

        attempt = int(job.retry_count or 0) + 1
        started_utc = _now_naive()
        t0 = time.perf_counter()

        exec_row = BackgroundJobExecution(
            job_key=job_key,
            trigger_source=trigger_source,
            triggered_by_user_id=actor.id if actor else None,
            idempotency_key=idempotency_key,
            status="RUNNING",
            attempt=attempt,
            max_retries=job.max_retries,
            started_at=started_utc,
        )
        platform_db.add(exec_row)
        platform_db.commit()
        platform_db.refresh(exec_row)

        try:
            summary = handler(db, platform_db)
            dur_ms = int((time.perf_counter() - t0) * 1000)
            finished_utc = _now_naive()

            exec_row.status = "SUCCEEDED"
            exec_row.finished_at = finished_utc
            exec_row.duration_ms = dur_ms
            exec_row.summary_json = json.dumps(summary)
            exec_row.error_message = None

            job.last_status = "PAUSED" if job.is_paused else "SUCCEEDED"
            job.last_duration_ms = dur_ms
            job.last_error = None
            job.retry_count = 0
            job.next_run_at = compute_next_run_utc(finished_utc, job.interval_minutes, job.timezone)
            job.lock_token = None
            job.lock_expires_at = None
            platform_db.commit()

            if actor:
                log_platform_audit(
                    platform_db,
                    actor_user_id=actor.id,
                    actor_role="DEVELOPER",
                    action="BACKGROUND_JOB_EXECUTED",
                    entity_type="BACKGROUND_JOB",
                    entity_id=job_key,
                    details=f"Executed {job_key} ({trigger_source}) in {dur_ms}ms",
                    after_values=summary,
                    ip_address=ip_address,
                    commit=True,
                )

            return {
                "execution_id": exec_row.id,
                "job_key": job_key,
                "status": "SUCCEEDED",
                "duration_ms": dur_ms,
                "attempt": attempt,
                "summary": summary,
            }
        except Exception as exc:
            db.rollback()
            dur_ms = int((time.perf_counter() - t0) * 1000)
            finished_utc = _now_naive()
            clean_err = sanitize_log_text(f"{type(exc).__name__}: {exc}") or "Job execution error"

            can_retry = attempt <= int(job.max_retries or 0)
            next_retry = finished_utc + timedelta(minutes=2 * attempt) if can_retry else None

            exec_row.status = "RETRY_SCHEDULED" if can_retry else "FAILED"
            exec_row.finished_at = finished_utc
            exec_row.duration_ms = dur_ms
            exec_row.error_message = clean_err
            exec_row.next_retry_at = next_retry

            job.retry_count = attempt
            job.last_status = "RETRYING" if can_retry else "FAILED"
            job.last_duration_ms = dur_ms
            job.last_error = clean_err
            job.next_run_at = next_retry if can_retry else compute_next_run_utc(finished_utc, job.interval_minutes, job.timezone)
            job.lock_token = None
            job.lock_expires_at = None

            platform_db.add(
                PlatformErrorEvent(
                    source="BACKGROUND_JOB",
                    path=f"/jobs/{job_key}",
                    status_code=500,
                    error_type=type(exc).__name__[:100],
                    summary=clean_err,
                )
            )
            platform_db.commit()

            return {
                "execution_id": exec_row.id,
                "job_key": job_key,
                "status": exec_row.status,
                "duration_ms": dur_ms,
                "attempt": attempt,
                "retry_scheduled": can_retry,
                "next_retry_at": next_retry.isoformat() if next_retry else None,
                "error": clean_err,
            }


def retry_failed_job(db: Session, platform_db: Session, job_key: str, actor: User, ip_address: str | None = None) -> dict:
    seed_default_jobs(platform_db)
    job = platform_db.get(BackgroundJobDefinition, job_key)
    if not job:
        raise HTTPException(404, f"Background job '{job_key}' not found")
    if job.is_paused:
        raise HTTPException(409, f"Resume job '{job_key}' before retrying.")
    res = execute_job(
        db=db,
        platform_db=platform_db,
        job_key=job_key,
        trigger_source="RETRY",
        actor=actor,
        reset_retries=(job.last_status == "FAILED"),
        ip_address=ip_address,
    )
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="BACKGROUND_JOB_RETRIED",
        entity_type="BACKGROUND_JOB",
        entity_id=job_key,
        details=f"Manually retried background job {job_key} -> {res['status']}",
        after_values=res,
        ip_address=ip_address,
        commit=True,
    )
    return res


def set_job_paused(platform_db: Session, job_key: str, paused: bool, actor: User, ip_address: str | None = None) -> dict:
    seed_default_jobs(platform_db)
    job = platform_db.get(BackgroundJobDefinition, job_key)
    if not job:
        raise HTTPException(404, f"Background job '{job_key}' not found")
    job.is_paused = paused
    if paused:
        job.last_status = "PAUSED"
    else:
        job.last_status = "IDLE" if job.last_status == "PAUSED" else job.last_status
        if not job.next_run_at or job.next_run_at < _now_naive():
            job.next_run_at = _now_naive()
    platform_db.commit()
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="BACKGROUND_JOB_PAUSED" if paused else "BACKGROUND_JOB_RESUMED",
        entity_type="BACKGROUND_JOB",
        entity_id=job_key,
        details=f"{'Paused' if paused else 'Resumed'} scheduled job {job_key}",
        ip_address=ip_address,
        commit=True,
    )
    return {"job_key": job.job_key, "is_paused": job.is_paused, "last_status": job.last_status}


def update_job_schedule(platform_db: Session, job_key: str, data: dict, actor: User, ip_address: str | None = None) -> dict:
    seed_default_jobs(platform_db)
    job = platform_db.get(BackgroundJobDefinition, job_key)
    if not job:
        raise HTTPException(404, f"Background job '{job_key}' not found")
    if data.get("timezone"):
        job.timezone = validate_timezone_name(data["timezone"].strip())
    if data.get("cron_expression"):
        job.cron_expression = data["cron_expression"].strip()
    if data.get("interval_minutes") is not None:
        job.interval_minutes = int(data["interval_minutes"])
    if data.get("max_retries") is not None:
        job.max_retries = int(data["max_retries"])
    job.next_run_at = compute_next_run_utc(_now_naive(), job.interval_minutes, job.timezone)
    platform_db.commit()
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="BACKGROUND_JOB_SCHEDULE_UPDATED",
        entity_type="BACKGROUND_JOB",
        entity_id=job_key,
        details=f"Updated schedule for {job_key} ({job.cron_expression}, tz={job.timezone})",
        after_values=data,
        ip_address=ip_address,
        commit=True,
    )
    return {"job_key": job.job_key, "cron_expression": job.cron_expression, "timezone": job.timezone}


def retry_outbox_item(platform_db: Session, outbox_id: int, actor: User, ip_address: str | None = None) -> dict:
    item = platform_db.get(NotificationOutbox, outbox_id)
    if not item:
        raise HTTPException(404, "Notification outbox entry not found")
    if item.status == "SENT":
        return {"id": item.id, "status": "SENT", "already_sent": True}
    item.status = "PENDING"
    item.next_retry_at = _now_naive()
    if item.attempt_count >= item.max_attempts:
        item.max_attempts = item.attempt_count + 1
    platform_db.commit()
    res = process_notification_outbox(platform_db, max_batch=10)
    platform_db.refresh(item)
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="NOTIFICATION_OUTBOX_RETRIED",
        entity_type="NOTIFICATION_OUTBOX",
        entity_id=outbox_id,
        details=f"Retried notification #{outbox_id} ({item.notification_type}) -> {item.status}",
        ip_address=ip_address,
        commit=True,
    )
    return {"id": item.id, "status": item.status, "attempt_count": item.attempt_count, "batch": res}


def list_jobs_and_history(platform_db: Session, job_key: str | None = None, page: int = 1, page_size: int = 25) -> dict:
    recover_stale_running_jobs(platform_db)
    jobs = seed_default_jobs(platform_db)

    eq = platform_db.query(BackgroundJobExecution)
    if job_key:
        eq = eq.filter(BackgroundJobExecution.job_key == job_key)
    total_exec = eq.count()
    history = (
        eq.order_by(BackgroundJobExecution.started_at.desc(), BackgroundJobExecution.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    outbox_rows = (
        platform_db.query(NotificationOutbox)
        .order_by(NotificationOutbox.created_at.desc(), NotificationOutbox.id.desc())
        .limit(30)
        .all()
    )
    outbox_summary = {
        "pending_or_retrying": platform_db.query(NotificationOutbox).filter(NotificationOutbox.status.in_(["PENDING", "RETRYING"])).count(),
        "sent": platform_db.query(NotificationOutbox).filter(NotificationOutbox.status == "SENT").count(),
        "failed_permanent": platform_db.query(NotificationOutbox).filter(NotificationOutbox.status == "FAILED_PERMANENT").count(),
    }

    return {
        "jobs": [
            {
                "job_key": j.job_key,
                "name": j.name,
                "job_type": j.job_type,
                "description": j.description,
                "cron_expression": j.cron_expression,
                "interval_minutes": j.interval_minutes,
                "timezone": j.timezone,
                "is_paused": j.is_paused,
                "max_retries": j.max_retries,
                "last_run_at": j.last_run_at.isoformat() if j.last_run_at else None,
                "next_run_at": j.next_run_at.isoformat() if j.next_run_at else None,
                "last_status": j.last_status,
                "last_duration_ms": j.last_duration_ms,
                "last_error": j.last_error,
                "retry_count": j.retry_count,
                "is_locked": bool(j.lock_token),
            }
            for j in jobs
        ],
        "history": {
            "items": [
                {
                    "id": h.id,
                    "job_key": h.job_key,
                    "trigger_source": h.trigger_source,
                    "status": h.status,
                    "attempt": h.attempt,
                    "max_retries": h.max_retries,
                    "started_at": h.started_at.isoformat() if h.started_at else None,
                    "finished_at": h.finished_at.isoformat() if h.finished_at else None,
                    "duration_ms": h.duration_ms,
                    "summary": json.loads(h.summary_json) if h.summary_json else None,
                    "error_message": h.error_message,
                    "next_retry_at": h.next_retry_at.isoformat() if h.next_retry_at else None,
                }
                for h in history
            ],
            "total": total_exec,
            "page": page,
            "page_size": page_size,
        },
        "outbox_summary": outbox_summary,
        "outbox": [
            {
                "id": o.id,
                "business_id": o.business_id,
                "notification_type": o.notification_type,
                "recipient_email": o.recipient_email,
                "subject": o.subject,
                "status": o.status,
                "attempt_count": o.attempt_count,
                "max_attempts": o.max_attempts,
                "next_retry_at": o.next_retry_at.isoformat() if o.next_retry_at else None,
                "last_error": o.last_error,
                "created_at": o.created_at.isoformat() if o.created_at else None,
                "sent_at": o.sent_at.isoformat() if o.sent_at else None,
            }
            for o in outbox_rows
        ],
    }


def run_due_cron_jobs(db: Session, platform_db: Session, job_key_filter: str | None = None, dispatcher_name: str = "vercel-cron") -> dict:
    """Execute all non-paused jobs that are due (or overdue retry) idempotently."""
    recover_stale_running_jobs(platform_db)
    jobs = seed_default_jobs(platform_db)
    now = _now_naive()
    results = []
    for j in jobs:
        if job_key_filter and j.job_key != job_key_filter:
            continue
        if j.is_paused:
            results.append({"job_key": j.job_key, "status": "SKIPPED_PAUSED"})
            continue
        if j.next_run_at and j.next_run_at > now and not job_key_filter:
            results.append({"job_key": j.job_key, "status": "NOT_DUE"})
            continue
        try:
            res = execute_job(
                db=db,
                platform_db=platform_db,
                job_key=j.job_key,
                trigger_source=f"CRON:{dispatcher_name}",
                actor=None,
            )
            results.append(res)
        except HTTPException as exc:
            results.append({"job_key": j.job_key, "status": "SKIPPED_LOCKED" if exc.status_code == 409 else "ERROR", "detail": exc.detail})
    return {"ran_at": now.isoformat(), "dispatcher": dispatcher_name, "results": results}


class SchedulerDispatcher(ABC):
    """Provider-neutral cron/scheduler adapter interface."""

    adapter_name: str

    @abstractmethod
    def verify_request(self, authorization_header: str | None) -> None:
        ...

    def dispatch(self, db: Session, platform_db: Session, job_key: str | None = None) -> dict:
        return run_due_cron_jobs(db, platform_db, job_key_filter=job_key, dispatcher_name=self.adapter_name)


class VercelCronDispatcher(SchedulerDispatcher):
    adapter_name = "vercel-cron"

    def verify_request(self, authorization_header: str | None) -> None:
        secret = (get_settings().cron_secret or "").strip()
        if not secret:
            raise HTTPException(503, "CRON_SECRET is not configured on the server.")
        expected = f"Bearer {secret}"
        if not authorization_header or not hmac.compare_digest(authorization_header.strip(), expected):
            raise HTTPException(401, "Invalid or missing cron authorization token.")
