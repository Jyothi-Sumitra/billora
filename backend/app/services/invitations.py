from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    check_db_rate_limit,
    hash_password,
    record_db_rate_failure,
    validate_password_strength,
    verify_password,
)
from app.models import (
    AuditLog,
    Business,
    BusinessInvitation,
    BusinessMembership,
    BusinessStatus,
    InvitationStatus,
    LoginEvent,
    MembershipRole,
    MembershipStatus,
    PlatformAdmin,
    User,
    UserRole,
    UserSession,
)
from app.services.audit import log_audit
from app.services.google_auth import verify_google_id_token
from app.services.mailer import log_email_delivery, send_accountant_invitation_email
from app.services.platform_ops import get_platform_settings_dict

DEFAULT_INVITE_EXPIRY_HOURS = 24


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def _expire_stale_pending(db: Session, business_id: int, email: str | None = None) -> int:
    now = _now_naive()
    q = db.query(BusinessInvitation).filter(
        BusinessInvitation.business_id == business_id,
        BusinessInvitation.status == InvitationStatus.PENDING,
        BusinessInvitation.expires_at <= now,
    )
    if email:
        q = q.filter(func.lower(BusinessInvitation.email) == email.lower())
    stale = q.all()
    for inv in stale:
        inv.status = InvitationStatus.EXPIRED
        log_audit(
            db,
            business_id,
            None,
            "INVITATION_EXPIRED",
            "INVITATION",
            inv.id,
            f"Accountant invitation for {inv.email} expired cleanly",
        )
    if stale:
        db.flush()
    return len(stale)


def _serialize_invitation(db: Session, inv: BusinessInvitation) -> dict:
    inviter = db.get(User, inv.invited_by_user_id) if inv.invited_by_user_id else None
    return {
        "id": inv.id,
        "business_id": inv.business_id,
        "email": inv.email,
        "role": inv.role.value,
        "status": inv.status.value,
        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
        "resent_count": inv.resent_count,
        "last_sent_at": inv.last_sent_at.isoformat() if inv.last_sent_at else None,
        "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
        "revoked_at": inv.revoked_at.isoformat() if inv.revoked_at else None,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
        "invited_by_name": inviter.full_name if inviter else None,
        "invited_by_email": inviter.email if inviter else None,
    }


def list_invitations(db: Session, business_id: int) -> list[dict]:
    _expire_stale_pending(db, business_id)
    db.commit()
    rows = (
        db.query(BusinessInvitation)
        .filter_by(business_id=business_id)
        .order_by(BusinessInvitation.id.desc())
        .all()
    )
    return [_serialize_invitation(db, r) for r in rows]


def create_accountant_invitation(
    db: Session,
    platform_db: Session,
    business: Business,
    actor: User,
    raw_email: str,
    frontend_origin: str,
    ip_address: str | None = None,
) -> dict:
    email = raw_email.strip().lower()
    now = _now_naive()

    # Rate limit invitation creation per business and per recipient
    biz_bucket = f"inv_create_biz:{business.id}"
    email_bucket = f"inv_create_target:{business.id}:{email}"
    check_db_rate_limit(platform_db, biz_bucket, max_attempts=20, window_seconds=3600)
    check_db_rate_limit(platform_db, email_bucket, max_attempts=5, window_seconds=3600)
    record_db_rate_failure(platform_db, biz_bucket, max_attempts=20, window_seconds=3600)
    record_db_rate_failure(platform_db, email_bucket, max_attempts=5, window_seconds=3600)

    # Check if already an ACTIVE member in this business
    existing_user = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    if existing_user:
        existing_member = db.query(BusinessMembership).filter_by(business_id=business.id, user_id=existing_user.id).first()
        if existing_member and existing_member.status == MembershipStatus.ACTIVE:
            raise HTTPException(409, "This user is already an active member of your business.")

    _expire_stale_pending(db, business.id, email=email)
    pending = (
        db.query(BusinessInvitation)
        .filter(
            BusinessInvitation.business_id == business.id,
            func.lower(BusinessInvitation.email) == email,
            BusinessInvitation.status == InvitationStatus.PENDING,
        )
        .first()
    )
    if pending:
        raise HTTPException(409, "An active pending invitation already exists for this email. Use Resend or Revoke.")

    expiry_hours = int(get_platform_settings_dict(platform_db).get("default_invite_expiry_hours") or DEFAULT_INVITE_EXPIRY_HOURS)
    raw_token = secrets.token_urlsafe(32)
    inv = BusinessInvitation(
        business_id=business.id,
        email=email,
        role=MembershipRole.ACCOUNTANT,
        token_hash=_hash_token(raw_token),
        status=InvitationStatus.PENDING,
        expires_at=now + timedelta(hours=expiry_hours),
        invited_by_user_id=actor.id,
        resent_count=0,
        last_sent_at=now,
    )
    db.add(inv)
    db.flush()

    invite_url = f"{frontend_origin.rstrip('/')}/accept-invitation?token={raw_token}"
    try:
        send_accountant_invitation_email(
            to_email=email,
            business_name=business.name,
            inviter_name=actor.full_name,
            invite_url=invite_url,
            expires_hours=expiry_hours,
        )
    except Exception as exc:
        inv.status = InvitationStatus.SEND_FAILED
        log_audit(
            db,
            business.id,
            actor,
            "INVITATION_SEND_FAILED",
            "INVITATION",
            inv.id,
            f"Failed sending Accountant invitation to {email}",
            ip_address=ip_address,
        )
        db.commit()
        log_email_delivery(
            platform_db,
            event_type="INVITE",
            recipient_email=email,
            status="FAILED",
            business_id=business.id,
            error_summary=str(getattr(exc, "detail", exc)),
        )
        raise

    log_audit(
        db,
        business.id,
        actor,
        "INVITATION_CREATED",
        "INVITATION",
        inv.id,
        f"Invited {email} as Accountant (expires in {DEFAULT_INVITE_EXPIRY_HOURS}h)",
        new_values={"email": email, "role": "ACCOUNTANT"},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(inv)
    log_email_delivery(
        platform_db,
        event_type="INVITE",
        recipient_email=email,
        status="SENT",
        business_id=business.id,
    )
    return _serialize_invitation(db, inv)


def resend_accountant_invitation(
    db: Session,
    platform_db: Session,
    business: Business,
    actor: User,
    invitation_id: int,
    frontend_origin: str,
    ip_address: str | None = None,
) -> dict:
    inv = db.query(BusinessInvitation).filter_by(id=invitation_id, business_id=business.id).first()
    if not inv:
        raise HTTPException(404, "Invitation not found")
    if inv.status == InvitationStatus.ACCEPTED:
        raise HTTPException(409, "Accepted invitations cannot be resent")
    if inv.status == InvitationStatus.REVOKED:
        raise HTTPException(409, "Revoked invitations cannot be resent. Create a new invitation instead.")

    resend_bucket = f"inv_resend:{inv.id}"
    check_db_rate_limit(platform_db, resend_bucket, max_attempts=5, window_seconds=3600)
    record_db_rate_failure(platform_db, resend_bucket, max_attempts=5, window_seconds=3600)

    expiry_hours = int(get_platform_settings_dict(platform_db).get("default_invite_expiry_hours") or DEFAULT_INVITE_EXPIRY_HOURS)
    now = _now_naive()
    raw_token = secrets.token_urlsafe(32)
    inv.token_hash = _hash_token(raw_token)
    inv.expires_at = now + timedelta(hours=expiry_hours)
    inv.status = InvitationStatus.PENDING
    inv.resent_count += 1
    inv.last_sent_at = now
    db.flush()

    invite_url = f"{frontend_origin.rstrip('/')}/accept-invitation?token={raw_token}"
    try:
        send_accountant_invitation_email(
            to_email=inv.email,
            business_name=business.name,
            inviter_name=actor.full_name,
            invite_url=invite_url,
            expires_hours=expiry_hours,
        )
    except Exception as exc:
        inv.status = InvitationStatus.SEND_FAILED
        log_audit(
            db,
            business.id,
            actor,
            "INVITATION_SEND_FAILED",
            "INVITATION",
            inv.id,
            f"Resend failed for Accountant invitation {inv.email}",
            ip_address=ip_address,
        )
        db.commit()
        log_email_delivery(
            platform_db,
            event_type="INVITE",
            recipient_email=inv.email,
            status="FAILED",
            business_id=business.id,
            error_summary=str(getattr(exc, "detail", exc)),
        )
        raise

    log_audit(
        db,
        business.id,
        actor,
        "INVITATION_RESENT",
        "INVITATION",
        inv.id,
        f"Resent Accountant invitation to {inv.email} (count={inv.resent_count})",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(inv)
    log_email_delivery(
        platform_db,
        event_type="INVITE",
        recipient_email=inv.email,
        status="SENT",
        business_id=business.id,
    )
    return _serialize_invitation(db, inv)


def revoke_accountant_invitation(
    db: Session,
    business: Business,
    actor: User,
    invitation_id: int,
    ip_address: str | None = None,
) -> dict:
    inv = db.query(BusinessInvitation).filter_by(id=invitation_id, business_id=business.id).first()
    if not inv:
        raise HTTPException(404, "Invitation not found")
    _expire_stale_pending(db, business.id, email=inv.email)
    db.refresh(inv)
    if inv.status != InvitationStatus.PENDING:
        raise HTTPException(409, f"Only pending invitations can be revoked (current status: {inv.status.value})")

    now = _now_naive()
    inv.status = InvitationStatus.REVOKED
    inv.revoked_by_user_id = actor.id
    inv.revoked_at = now
    log_audit(
        db,
        business.id,
        actor,
        "INVITATION_REVOKED",
        "INVITATION",
        inv.id,
        f"Revoked Accountant invitation for {inv.email}",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(inv)
    return _serialize_invitation(db, inv)


def _lookup_valid_invitation(db: Session, raw_token: str, lock: bool = False) -> tuple[BusinessInvitation, Business]:
    thash = _hash_token(raw_token)
    q = db.query(BusinessInvitation).filter_by(token_hash=thash)
    if lock and db.bind and db.bind.dialect.name == "postgresql":
        q = q.with_for_update()
    inv = q.first()
    if not inv:
        raise HTTPException(404, "Invitation link is invalid.")
    if inv.status == InvitationStatus.REVOKED:
        raise HTTPException(410, "This invitation has been revoked.")
    if inv.status == InvitationStatus.ACCEPTED:
        raise HTTPException(409, "This invitation has already been accepted. Please sign in.")
    if inv.status == InvitationStatus.SEND_FAILED:
        raise HTTPException(400, "This invitation is inactive due to an earlier delivery error. Ask your admin to resend.")

    now = _now_naive()
    if inv.status == InvitationStatus.EXPIRED or now > inv.expires_at:
        if inv.status != InvitationStatus.EXPIRED:
            inv.status = InvitationStatus.EXPIRED
            log_audit(
                db,
                inv.business_id,
                None,
                "INVITATION_EXPIRED",
                "INVITATION",
                inv.id,
                f"Accountant invitation for {inv.email} expired on validation",
            )
            db.commit()
        raise HTTPException(410, "This invitation link has expired. Ask your business owner to resend a new invitation.")

    b = db.get(Business, inv.business_id)
    if not b or b.deleted_at is not None or not b.active or b.status != BusinessStatus.ACTIVE:
        raise HTTPException(403, "The inviting business account is suspended or inactive.")
    return inv, b


def validate_invitation_token(db: Session, platform_db: Session, raw_token: str, client_ip: str) -> dict:
    check_db_rate_limit(platform_db, f"inv_val:{client_ip}", max_attempts=30, window_seconds=300)
    record_db_rate_failure(platform_db, f"inv_val:{client_ip}", max_attempts=30, window_seconds=300)

    inv, b = _lookup_valid_invitation(db, raw_token, lock=False)
    existing_user = db.query(User).filter(func.lower(User.email) == inv.email.lower(), User.deleted_at.is_(None)).first()
    return {
        "valid": True,
        "business_name": b.name,
        "email": inv.email,
        "role": inv.role.value,
        "existing_user": bool(existing_user),
        "google_enabled": bool(get_settings().google_client_id),
        "expires_at": inv.expires_at.isoformat(),
    }


def accept_invitation(
    db: Session,
    platform_db: Session,
    raw_token: str,
    full_name: str | None,
    password: str | None,
    id_token: str | None,
    client_ip: str,
) -> tuple[User, Business, BusinessMembership]:
    check_db_rate_limit(platform_db, f"inv_accept:{client_ip}", max_attempts=15, window_seconds=300)
    record_db_rate_failure(platform_db, f"inv_accept:{client_ip}", max_attempts=15, window_seconds=300)

    inv, b = _lookup_valid_invitation(db, raw_token, lock=True)
    now = _now_naive()
    invited_email = inv.email.strip().lower()
    existing_user = db.query(User).filter(func.lower(User.email) == invited_email, User.deleted_at.is_(None)).first()

    if id_token:
        g_info = verify_google_id_token(id_token)
        if g_info["email"].strip().lower() != invited_email:
            raise HTTPException(403, "Your Google account email does not match the invited email address.")
        if existing_user:
            if not existing_user.active:
                raise HTTPException(403, "Your existing JOBILLS user account is deactivated.")
            if not existing_user.google_sub:
                existing_user.google_sub = g_info["google_sub"]
            existing_user.email_verified = True
            existing_user.last_login_at = datetime.now(timezone.utc)
            user = existing_user
        else:
            user = User(
                email=invited_email,
                full_name=g_info["full_name"] or (full_name or invited_email.split("@")[0]).strip(),
                password_hash=hash_password(secrets.token_urlsafe(32)),
                business_id=b.id,
                role=UserRole.ACCOUNTANT,
                active=True,
                auth_provider="google",
                email_verified=True,
                google_sub=g_info["google_sub"],
                token_version=1,
                created_by=inv.invited_by_user_id,
                last_login_at=datetime.now(timezone.utc),
            )
            db.add(user)
            db.flush()
    else:
        if existing_user:
            if not existing_user.active:
                raise HTTPException(403, "Your existing JOBILLS user account is deactivated.")
            if not password or not verify_password(password, existing_user.password_hash):
                raise HTTPException(
                    401,
                    "An existing JOBILLS account uses this email. Enter your current JOBILLS password (or use matching Google Sign-In) to accept.",
                )
            existing_user.last_login_at = datetime.now(timezone.utc)
            user = existing_user
        else:
            if not password:
                raise HTTPException(422, "Password is required to create your Accountant account.")
            try:
                validate_password_strength(password)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            user = User(
                email=invited_email,
                full_name=(full_name or invited_email.split("@")[0]).strip(),
                password_hash=hash_password(password),
                business_id=b.id,
                role=UserRole.ACCOUNTANT,
                active=True,
                auth_provider="email",
                email_verified=True,
                token_version=1,
                created_by=inv.invited_by_user_id,
                last_login_at=datetime.now(timezone.utc),
            )
            db.add(user)
            db.flush()

    membership = db.query(BusinessMembership).filter_by(business_id=b.id, user_id=user.id).first()
    if membership:
        if membership.status == MembershipStatus.ACTIVE:
            raise HTTPException(409, "You already hold an active membership in this business.")
        membership.role = MembershipRole.ACCOUNTANT
        membership.status = MembershipStatus.ACTIVE
        membership.deactivated_at = None
        membership.membership_token_version += 1
        membership.invited_by_user_id = inv.invited_by_user_id
    else:
        membership = BusinessMembership(
            business_id=b.id,
            user_id=user.id,
            role=MembershipRole.ACCOUNTANT,
            status=MembershipStatus.ACTIVE,
            membership_token_version=1,
            permission_profile="FIXED_V1",
            invited_by_user_id=inv.invited_by_user_id,
        )
        db.add(membership)
        db.flush()

    inv.status = InvitationStatus.ACCEPTED
    inv.accepted_user_id = user.id
    inv.accepted_at = now
    log_audit(
        db,
        b.id,
        user,
        "INVITATION_ACCEPTED",
        "INVITATION",
        inv.id,
        f"Accepted Accountant invitation for {invited_email}",
        new_values={"user_id": user.id, "role": "ACCOUNTANT"},
        ip_address=client_ip,
    )
    db.commit()
    db.refresh(user)
    db.refresh(membership)
    return user, b, membership


def list_team_members(db: Session, business_id: int) -> list[dict]:
    rows = (
        db.query(BusinessMembership, User)
        .join(User, BusinessMembership.user_id == User.id)
        .filter(BusinessMembership.business_id == business_id)
        .order_by(BusinessMembership.id.asc())
        .all()
    )
    return [
        {
            "membership_id": m.id,
            "user_id": u.id,
            "email": u.email,
            "full_name": u.full_name,
            "role": m.role.value,
            "status": m.status.value,
            "permission_profile": m.permission_profile,
            "joined_at": m.joined_at.isoformat() if m.joined_at else None,
            "deactivated_at": m.deactivated_at.isoformat() if m.deactivated_at else None,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        }
        for (m, u) in rows
    ]


def get_member_activity(db: Session, business_id: int, membership_id: int) -> dict:
    m = db.query(BusinessMembership).filter_by(id=membership_id, business_id=business_id).first()
    if not m:
        raise HTTPException(404, "Team member not found")
    u = db.get(User, m.user_id)
    audits = (
        db.query(AuditLog)
        .filter_by(business_id=business_id, user_id=m.user_id)
        .order_by(AuditLog.id.desc())
        .limit(50)
        .all()
    )
    logins = (
        db.query(LoginEvent)
        .filter_by(user_id=m.user_id)
        .order_by(LoginEvent.id.desc())
        .limit(20)
        .all()
    )
    return {
        "membership_id": m.id,
        "user_id": m.user_id,
        "email": u.email if u else "",
        "full_name": u.full_name if u else "",
        "role": m.role.value,
        "status": m.status.value,
        "audit_events": [
            {
                "id": a.id,
                "action": a.action,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "details": a.details,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in audits
        ],
        "login_events": [
            {
                "id": ev.id,
                "success": ev.success,
                "ip_address": ev.ip_address,
                "failure_reason": ev.failure_reason,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in logins
        ],
    }


def update_member_status(
    db: Session,
    platform_db: Session,
    business_id: int,
    membership_id: int,
    actor: User,
    target_status: MembershipStatus,
    sync_user_fn,
    ip_address: str | None = None,
) -> dict:
    m = db.query(BusinessMembership).filter_by(id=membership_id, business_id=business_id).first()
    if not m:
        raise HTTPException(404, "Team member not found")
    if m.user_id == actor.id:
        raise HTTPException(400, "Cannot deactivate or remove your own membership")
    if m.role == MembershipRole.ADMIN:
        raise HTTPException(403, "Cannot deactivate or remove a Business Admin via team controls")

    target = db.get(User, m.user_id)
    now = _now_naive()
    m.status = target_status
    m.membership_token_version += 1
    m.deactivated_at = None if target_status == MembershipStatus.ACTIVE else now

    if target_status != MembershipStatus.ACTIVE:
        db.query(UserSession).filter(
            UserSession.user_id == m.user_id,
            UserSession.business_id == business_id,
            UserSession.revoked_at.is_(None),
        ).update({"revoked_at": now})

    # Note: Do NOT toggle global target.active here — membership deactivation/revocation
    # is strictly scoped to this business so other businesses or future invitations stay unaffected.

    action_map = {
        MembershipStatus.ACTIVE: "ACCOUNTANT_REACTIVATED",
        MembershipStatus.DEACTIVATED: "ACCOUNTANT_DEACTIVATED",
        MembershipStatus.REVOKED: "ACCOUNTANT_REMOVED",
    }
    log_audit(
        db,
        business_id,
        actor,
        action_map[target_status],
        "MEMBERSHIP",
        m.id,
        f"{action_map[target_status]} for {target.email if target else m.user_id}",
        ip_address=ip_address,
    )
    db.commit()
    if target:
        sync_user_fn(platform_db, target)
    return {
        "membership_id": m.id,
        "user_id": m.user_id,
        "status": m.status.value,
        "role": m.role.value,
    }
