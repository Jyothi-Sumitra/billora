from functools import lru_cache
import os
from pydantic_settings import BaseSettings, SettingsConfigDict


def _normalize_postgres_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = ""
    platform_database_url: str = ""
    secret_key: str = "development-only-change-me"
    access_token_expire_minutes: int = 480
    refresh_token_expire_days: int = 30
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    google_client_id: str = ""
    support_email: str = "jyothisumitravaddi@gmail.com"
    developer_emails: str = "jyothisumitravaddi@gmail.com"
    frontend_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    resend_api_key: str = ""
    resend_from: str = ""
    email_from: str = ""
    cron_secret: str = ""
    platform_upi_id: str = ""
    platform_upi_name: str = "Jobills"
    hindsight_api_key: str = ""
    hindsight_base_url: str = "https://api.hindsight.ai"

    def model_post_init(self, __context) -> None:
        raw = (
            (os.getenv("DATABASE_URL_POOLED") if os.getenv("VERCEL") else None)
            or self.database_url
            or os.getenv("DATABASE_URL_POOLED")
            or os.getenv("POSTGRES_URL")
            or os.getenv("POSTGRES_PRISMA_URL")
            or os.getenv("POSTGRES_URL_NON_POOLING")
            or ""
        )
        if not raw:
            raise ValueError("DATABASE_URL (or POSTGRES_URL) environment variable is required")
        self.database_url = _normalize_postgres_url(raw)
        if self.platform_database_url:
            self.platform_database_url = _normalize_postgres_url(self.platform_database_url)

    @property
    def origins(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

    @property
    def developer_email_set(self) -> set[str]:
        emails = {x.strip().lower() for x in self.developer_emails.split(",") if x.strip()}
        if self.support_email.strip():
            emails.add(self.support_email.strip().lower())
        return emails


@lru_cache
def get_settings() -> Settings:
    return Settings()
