import argparse
import sys
from sqlalchemy import func
from app.core.database import SessionLocal
from app.core.platform_db import PlatformSessionLocal
from app.core.security import hash_password, validate_password_strength
from app.models import PlatformAdmin, PlatformRegisteredUser, User, UserRole


def provision_developer(
    email: str,
    full_name: str | None = None,
    password: str | None = None,
    revoke: bool = False,
    notes: str | None = None,
) -> int:
    clean_email = email.strip().lower()
    with SessionLocal() as db, PlatformSessionLocal() as plat_db:
        user = db.query(User).filter(func.lower(User.email) == clean_email, User.deleted_at.is_(None)).first()
        if revoke:
            if not user:
                print(f"User not found for email: {clean_email}")
                return 1
            pa = db.get(PlatformAdmin, user.id)
            if pa:
                pa.is_active = False
                user.token_version += 1
                db.commit()
                print(f"Revoked PlatformAdmin access for {clean_email} (user_id={user.id}).")
            else:
                print(f"No PlatformAdmin row found for {clean_email}.")
            return 0

        if not user:
            if not password:
                print("Password is required when creating a new Developer user.")
                return 1
            validate_password_strength(password)
            user = User(
                email=clean_email,
                full_name=(full_name or clean_email.split("@")[0]).strip(),
                password_hash=hash_password(password),
                role=UserRole.DEVELOPER,
                active=True,
                auth_provider="email",
                email_verified=True,
                token_version=1,
            )
            db.add(user)
            db.flush()

        pa = db.get(PlatformAdmin, user.id)
        if not pa:
            pa = PlatformAdmin(user_id=user.id, is_active=True, notes=notes or "Provisioned via CLI")
            db.add(pa)
        else:
            pa.is_active = True
            if notes:
                pa.notes = notes

        user.role = UserRole.DEVELOPER
        db.commit()

        reg = plat_db.query(PlatformRegisteredUser).filter_by(app_user_id=user.id).first()
        if not reg:
            reg = PlatformRegisteredUser(
                app_user_id=user.id,
                email=user.email,
                full_name=user.full_name,
                auth_provider=user.auth_provider,
                email_verified=True,
                business_id=user.business_id,
                role="DEVELOPER",
                active=user.active,
            )
            plat_db.add(reg)
        else:
            reg.role = "DEVELOPER"
        plat_db.commit()
        print(f"Provisioned PlatformAdmin for {clean_email} (user_id={user.id}).")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision or revoke JOBILLS PlatformAdmin (Developer) access.")
    parser.add_argument("--email", required=True, help="Developer email address")
    parser.add_argument("--name", default=None, help="Full name if creating a new user")
    parser.add_argument("--password", default=None, help="Password if creating a new user")
    parser.add_argument("--notes", default=None, help="Audit notes")
    parser.add_argument("--revoke", action="store_true", help="Revoke PlatformAdmin access")
    args = parser.parse_args()
    return provision_developer(
        email=args.email,
        full_name=args.name,
        password=args.password,
        revoke=args.revoke,
        notes=args.notes,
    )


if __name__ == "__main__":
    sys.exit(main())
