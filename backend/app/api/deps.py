from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.platform_db import get_platform_db
from app.models import (
    Business,
    BusinessMembership,
    BusinessStatus,
    MembershipStatus,
    PlatformAdmin,
    SupportAccessSession,
    User,
    UserRole,
    UserSession,
)
from app.services.audit import log_platform_audit
from app.services.permissions import has_permission, resolve_permissions

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

SUPPORT_READ_PERMISSIONS: frozenset[str] = frozenset(
    {
        "dashboard.read",
        "invoices.read",
        "customers.read",
        "products.read",
        "ledger.read",
        "payments.read",
        "reports.read",
        "audit_logs.read",
        "settings.read",
    }
)


@dataclass
class TenantContext:
    user: User
    business: Business
    membership: BusinessMembership | None
    permissions: frozenset[str]
    is_support_mode: bool = False
    support_session: SupportAccessSession | None = None


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")

    if not payload.get("sub") or (payload.get("type") and payload.get("type") != "access"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")
    return payload


def decode_refresh_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.")

    if not payload.get("sub") or payload.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")
    return payload


def current_token_claims(token: str = Depends(oauth2_scheme)) -> dict:
    return decode_access_token(token)


def current_user(
    claims: dict = Depends(current_token_claims),
    db: Session = Depends(get_db),
) -> User:
    try:
        user_id = int(claims["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")

    user = db.get(User, user_id)
    if not user or not user.active or user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is inactive or invalid")

    token_version = claims.get("tv")
    if token_version is not None and int(token_version) != int(user.token_version):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalidated. Please sign in again.")

    jti = claims.get("jti")
    if jti:
        sess = db.get(UserSession, jti)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if not sess or sess.revoked_at is not None or now > sess.expires_at:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired or revoked. Please sign in again.")
        if sess.last_seen_at is None or (now - sess.last_seen_at) > timedelta(seconds=60):
            sess.last_seen_at = now
            db.commit()

    return user


def get_active_platform_admin(db: Session, user_id: int) -> PlatformAdmin | None:
    pa = db.get(PlatformAdmin, user_id)
    if pa and pa.is_active:
        return pa
    return None


def current_developer(
    user: User = Depends(current_user),
    claims: dict = Depends(current_token_claims),
    db: Session = Depends(get_db),
) -> User:
    pa = get_active_platform_admin(db, user.id)
    if not pa:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Developer privileges require an active PlatformAdmin grant")
    if claims.get("ctx") == "BUSINESS" and claims.get("bid") is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Switch to your Developer workspace context to access platform administration",
        )
    return user


def _assert_business_active(business: Business) -> None:
    if business.deleted_at is not None or not business.active or business.status != BusinessStatus.ACTIVE:
        reason = business.suspended_reason or "Business account is suspended or inactive"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)


def current_business_context(
    request: Request,
    x_business_id: int | None = Header(default=None, alias="X-Business-Id"),
    user: User = Depends(current_user),
    claims: dict = Depends(current_token_claims),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
) -> TenantContext:
    jwt_ctx = claims.get("ctx") or "BUSINESS"
    jwt_bid = claims.get("bid")
    jwt_mtv = claims.get("mtv")
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # Developer context reading a tenant via an authorized, timed SupportAccessSession (strictly read-only & audited)
    if jwt_ctx == "DEVELOPER":
        pa = get_active_platform_admin(db, user.id)
        if not pa:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Developer privileges are not active")
        if x_business_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Developer context cannot access tenant routes without an authorized X-Business-Id support session",
            )
        support_sess = (
            db.query(SupportAccessSession)
            .filter(
                SupportAccessSession.developer_user_id == user.id,
                SupportAccessSession.business_id == x_business_id,
                SupportAccessSession.revoked_at.is_(None),
                SupportAccessSession.expires_at > now,
            )
            .order_by(SupportAccessSession.id.desc())
            .first()
        )
        if not support_sess:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No active time-limited Support Access Session for this business. Start an audited support session first.",
            )
        business = db.get(Business, x_business_id)
        if not business:
            raise HTTPException(status_code=404, detail="Business not found")
        client_ip = request.client.host if request.client else None
        log_platform_audit(
            platform_db,
            actor_user_id=user.id,
            actor_role="DEVELOPER",
            action="SUPPORT_TENANT_ACCESS",
            entity_type="BUSINESS",
            entity_id=business.id,
            target_business_id=business.id,
            details=f"Support session #{support_sess.id}: {request.method} {request.url.path}",
            ip_address=client_ip,
            commit=True,
        )
        return TenantContext(
            user=user,
            business=business,
            membership=None,
            permissions=SUPPORT_READ_PERMISSIONS,
            is_support_mode=True,
            support_session=support_sess,
        )

    # Business Membership Context
    target_biz_id: int | None = x_business_id if x_business_id is not None else jwt_bid
    if target_biz_id is not None and jwt_bid is not None and int(target_biz_id) != int(jwt_bid):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active session is bound to another business. Switch business workspace first.",
        )

    membership: BusinessMembership | None = None
    if target_biz_id is not None:
        membership = (
            db.query(BusinessMembership)
            .filter(
                BusinessMembership.user_id == user.id,
                BusinessMembership.business_id == int(target_biz_id),
            )
            .first()
        )
    else:
        active_memberships = (
            db.query(BusinessMembership)
            .filter(
                BusinessMembership.user_id == user.id,
                BusinessMembership.status == MembershipStatus.ACTIVE,
            )
            .all()
        )
        if len(active_memberships) == 1:
            membership = active_memberships[0]
            target_biz_id = membership.business_id
        elif len(active_memberships) > 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Multiple businesses belong to this account. Select an active business workspace.",
            )

    if membership:
        if membership.status != MembershipStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your access to this business has been deactivated or revoked.",
            )
        if jwt_mtv is not None and int(jwt_mtv) != int(membership.membership_token_version):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Membership session invalidated for this business. Please sign in again.",
            )
        business = db.get(Business, membership.business_id)
        if not business:
            raise HTTPException(status_code=404, detail="Business configuration not found")
        _assert_business_active(business)
        return TenantContext(
            user=user,
            business=business,
            membership=membership,
            permissions=resolve_permissions(membership),
            is_support_mode=False,
        )

    if x_business_id is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have active access to the requested business")

    raise HTTPException(status_code=404, detail="Active business membership is required")


def current_business(ctx: TenantContext = Depends(current_business_context)) -> Business:
    return ctx.business


def RequirePermission(permission_key: str, allow_support_read: bool = False):
    def _checker(request: Request, ctx: TenantContext = Depends(current_business_context)) -> TenantContext:
        if ctx.is_support_mode:
            if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Read-only Developer Support Mode: write operations are strictly forbidden.",
                )
            if not allow_support_read and permission_key not in SUPPORT_READ_PERMISSIONS:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Read-only Developer Support Mode: business financial and configuration edits are forbidden.",
                )
            return ctx
        if not ctx.membership or not has_permission(ctx.membership, permission_key):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied ({permission_key}).",
            )
        return ctx

    return _checker


def require_roles(*allowed_roles: UserRole):
    allowed = set(allowed_roles)

    def _checker(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        if UserRole.DEVELOPER in allowed and len(allowed) == 1:
            if not get_active_platform_admin(db, user.id):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Developer access required")
            return user
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required role: {', '.join(r.value for r in allowed_roles)}",
            )
        return user

    return _checker
