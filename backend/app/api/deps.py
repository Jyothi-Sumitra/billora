from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.database import get_db
from app.models import User, Business
oauth2_scheme=OAuth2PasswordBearer(tokenUrl="/api/auth/login")
def current_user(token:str=Depends(oauth2_scheme), db:Session=Depends(get_db)) -> User:
    try: subject=jwt.decode(token,get_settings().secret_key,algorithms=["HS256"]).get("sub")
    except JWTError: subject=None
    user=db.get(User,int(subject)) if subject else None
    if not user: raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,detail="Invalid authentication credentials")
    return user
def current_business(user:User=Depends(current_user), db:Session=Depends(get_db)) -> Business:
    business=db.query(Business).filter_by(owner_id=user.id).first()
    if not business: raise HTTPException(status_code=404,detail="Business configuration is required")
    return business
