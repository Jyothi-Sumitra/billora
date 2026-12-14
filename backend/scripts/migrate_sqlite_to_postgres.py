"""One-time local development data migration into the configured PostgreSQL DB."""
import re
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.database import Base
from app.models import User, Business, BusinessSettings, Product, Customer, Invoice, InvoiceItem, InvoiceTemplate

ROOT = Path(__file__).resolve().parents[1]
SOURCE_URL = f"sqlite:///{ROOT / 'billora.db'}"
TABLES = [User.__table__, Business.__table__, BusinessSettings.__table__, Product.__table__, Customer.__table__, Invoice.__table__, InvoiceItem.__table__, InvoiceTemplate.__table__]


def provision_database() -> None:
    target = make_url(get_settings().database_url)
    if not target.drivername.startswith("postgresql"):
        raise RuntimeError("DATABASE_URL must target PostgreSQL")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", target.database or ""):
        raise RuntimeError("Database name contains unsupported characters")
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database}).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{target.database}"'))


def migrate() -> None:
    provision_database()
    target = create_engine(get_settings().database_url)
    Base.metadata.create_all(target)
    source = create_engine(SOURCE_URL)
    with source.connect() as src, target.begin() as dst:
        for table in TABLES:
            rows = [dict(row) for row in src.execute(table.select()).mappings()]
            if rows and not dst.execute(table.select().limit(1)).first():
                dst.execute(table.insert(), rows)
        for table in (User.__table__, Business.__table__, Product.__table__, Customer.__table__, Invoice.__table__, InvoiceItem.__table__):
            dst.execute(text(f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), COALESCE(MAX(id), 1), true) FROM {table.name}"))
    print("PostgreSQL provisioned and local Billora data migrated.")


if __name__ == "__main__":
    migrate()
