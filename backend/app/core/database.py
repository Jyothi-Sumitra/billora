from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.core.config import get_settings

settings = get_settings()
engine = create_engine(settings.database_url, connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
class Base(DeclarativeBase):
    # Legacy-style relationship attributes in the domain models are intentionally
    # untyped; columns themselves use SQLAlchemy 2's Mapped annotations.
    __allow_unmapped__ = True
def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()
