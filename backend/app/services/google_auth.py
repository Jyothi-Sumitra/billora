from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
import httpx
from jose import JWTError, jwt
from app.core.config import get_settings

_GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
_CACHED_KEYS: dict | None = None
_CACHE_EXPIRES: datetime | None = None


def _get_google_jwks() -> dict:
    global _CACHED_KEYS, _CACHE_EXPIRES
    now = datetime.now(timezone.utc)
    if _CACHED_KEYS and _CACHE_EXPIRES and now < _CACHE_EXPIRES:
        return _CACHED_KEYS
    try:
        r = httpx.get(_GOOGLE_CERTS_URL, timeout=8.0)
        r.raise_for_status()
        _CACHED_KEYS = r.json()
        _CACHE_EXPIRES = now + timedelta(minutes=15)
        return _CACHED_KEYS
    except Exception as exc:
        raise HTTPException(502, f"Unable to fetch Google OAuth certificates: {exc}")


def verify_google_id_token(id_token: str) -> dict:
    s = get_settings()
    if not s.google_client_id:
        raise HTTPException(
            503,
            "Google Sign-In is not configured on the server yet. Set GOOGLE_CLIENT_ID in environment variables.",
        )
    jwks = _get_google_jwks()
    try:
        payload = jwt.decode(
            id_token,
            jwks,
            algorithms=["RS256"],
            audience=s.google_client_id,
        )
    except JWTError:
        raise HTTPException(401, "Invalid Google sign-in token")

    iss = payload.get("iss", "")
    if iss not in ("https://accounts.google.com", "accounts.google.com"):
        raise HTTPException(401, "Invalid Google token issuer")
    if not payload.get("email") or not payload.get("email_verified"):
        raise HTTPException(401, "Google account email must be verified")

    return {
        "email": str(payload["email"]).strip().lower(),
        "full_name": str(payload.get("name") or payload["email"].split("@")[0]).strip(),
        "google_sub": str(payload.get("sub") or ""),
    }
