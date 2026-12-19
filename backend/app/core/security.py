from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import re
import threading
from fastapi import HTTPException, status
from jose import jwt
from passlib.context import CryptContext
from app.core.config import get_settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
ALGORITHM = "HS256"

_FAILED_LOGINS: dict[str, deque[datetime]] = defaultdict(deque)
_LOGIN_LOCK = threading.Lock()
_MAX_FAILED_ATTEMPTS = 10
_LOCKOUT_WINDOW = timedelta(minutes=5)


def validate_password_strength(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long")
    if not re.search(r"[A-Z]", password):
        raise ValueError("Password must include at least one uppercase letter")
    if not re.search(r"[a-z]", password):
        raise ValueError("Password must include at least one lowercase letter")
    if not re.search(r"\d", password):
        raise ValueError("Password must include at least one number")
    return password


def hash_password(value: str) -> str:
    return pwd_context.hash(value)


def verify_password(value: str, hashed: str) -> bool:
    return pwd_context.verify(value, hashed)


def create_access_token(
    subject: str,
    token_version: int = 1,
    role: str | None = None,
    business_id: int | None = None,
    membership_token_version: int | None = None,
    context_type: str = "BUSINESS",
    jti: str | None = None,
) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=s.access_token_expire_minutes)
    payload: dict = {
        "sub": subject,
        "tv": token_version,
        "type": "access",
        "ctx": context_type,
        "iat": now,
        "exp": exp,
    }
    if role:
        payload["role"] = role
    if business_id is not None:
        payload["bid"] = business_id
    if membership_token_version is not None:
        payload["mtv"] = membership_token_version
    if jti:
        payload["jti"] = jti
    return jwt.encode(payload, s.secret_key, algorithm=ALGORITHM)


def create_refresh_token(
    subject: str,
    token_version: int = 1,
    role: str | None = None,
    business_id: int | None = None,
    membership_token_version: int | None = None,
    context_type: str = "BUSINESS",
    jti: str | None = None,
) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=s.refresh_token_expire_days)
    payload: dict = {
        "sub": subject,
        "tv": token_version,
        "type": "refresh",
        "ctx": context_type,
        "iat": now,
        "exp": exp,
    }
    if role:
        payload["role"] = role
    if business_id is not None:
        payload["bid"] = business_id
    if membership_token_version is not None:
        payload["mtv"] = membership_token_version
    if jti:
        payload["jti"] = jti
    return jwt.encode(payload, s.secret_key, algorithm=ALGORITHM)


def check_db_rate_limit(platform_db, bucket_key: str, max_attempts: int = 10, window_seconds: int = 300) -> None:
    from app.models import RateLimitCounter

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = platform_db.get(RateLimitCounter, bucket_key)
    if not row:
        return
    if row.locked_until and now < row.locked_until:
        remaining = max(1, int((row.locked_until - now).total_seconds() // 60) + 1)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Please wait {remaining} minute(s) and try again.",
        )
    if (now - row.window_start).total_seconds() > window_seconds:
        row.window_start = now
        row.attempt_count = 0
        row.locked_until = None
        platform_db.commit()
    elif row.attempt_count >= max_attempts:
        row.locked_until = now + timedelta(seconds=window_seconds)
        platform_db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Please wait a few minutes and try again.",
        )


def record_db_rate_failure(platform_db, bucket_key: str, max_attempts: int = 10, window_seconds: int = 300) -> None:
    from app.models import RateLimitCounter

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = platform_db.get(RateLimitCounter, bucket_key)
    if not row:
        row = RateLimitCounter(bucket_key=bucket_key, window_start=now, attempt_count=1)
        platform_db.add(row)
    else:
        if (now - row.window_start).total_seconds() > window_seconds:
            row.window_start = now
            row.attempt_count = 1
            row.locked_until = None
        else:
            row.attempt_count += 1
            if row.attempt_count >= max_attempts:
                row.locked_until = now + timedelta(seconds=window_seconds)
    platform_db.commit()


def clear_db_rate_limit(platform_db, bucket_key: str) -> None:
    from app.models import RateLimitCounter

    row = platform_db.get(RateLimitCounter, bucket_key)
    if row:
        platform_db.delete(row)
        platform_db.commit()


def check_login_rate_limit(key: str) -> None:
    now = datetime.now(timezone.utc)
    cutoff = now - _LOCKOUT_WINDOW
    with _LOGIN_LOCK:
        q = _FAILED_LOGINS[key]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= _MAX_FAILED_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait 5 minutes and try again.",
            )


def record_failed_login(key: str) -> None:
    now = datetime.now(timezone.utc)
    with _LOGIN_LOCK:
        _FAILED_LOGINS[key].append(now)


def clear_failed_logins(key: str) -> None:
    with _LOGIN_LOCK:
        _FAILED_LOGINS.pop(key, None)
