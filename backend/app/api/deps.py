from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.database import get_db
from app.models import Business, User, UserRole

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
        subject = payload.get("sub")
        token_type = payload.get("type")
        token_version = payload.get("tv")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")

    if not subject or (token_type and token_type != "access"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")

    try:
        user_id = int(subject)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")

    user = db.get(User, user_id)
    if not user or not user.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is inactive or invalid")

    if token_version is not None and int(token_version) != int(user.token_version):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalidated. Please sign in again.")

    return user


def current_business(
    x_business_id: int | None = Header(default=None, alias="X-Business-Id"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Business:
    if x_business_id is not None:
        own_biz_id = user.business_id or db.query(Business.id).filter_by(owner_id=user.id).scalar()
        if user.role != UserRole.DEVELOPER and x_business_id != own_biz_id:
            raise HTTPException(status_code=403, detail="Only the Developer can access other accounts")
        business = db.get(Business, x_business_id)
        if not business:
            raise HTTPException(status_code=404, detail="Selected business account not found")
        return business

    business = db.get(Business, user.business_id) if user.business_id else None
    if not business:
        business = db.query(Business).filter_by(owner_id=user.id).first()
    if not business and user.role == UserRole.DEVELOPER:
        business = db.query(Business).filter(Business.deleted_at.is_(None)).order_by(Business.id.asc()).first()
    if not business:
        raise HTTPException(status_code=404, detail="Business configuration is required")
    return business


def require_roles(*allowed_roles: UserRole):
    allowed = set(allowed_roles)

    def _checker(user: User = Depends(current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required role: {', '.join(r.value for r in allowed_roles)}",
            )
        return user

    return _checker
