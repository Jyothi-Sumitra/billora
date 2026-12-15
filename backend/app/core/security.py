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


def create_access_token(subject: str, token_version: int = 1, role: str | None = None) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=s.access_token_expire_minutes)
    payload: dict = {"sub": subject, "tv": token_version, "type": "access", "iat": now, "exp": exp}
    if role:
        payload["role"] = role
    return jwt.encode(payload, s.secret_key, algorithm=ALGORITHM)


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
