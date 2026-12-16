# Billora

GST invoice generation for small businesses. Billora is split into a FastAPI/PostgreSQL API and a React/Vite client. It supports multi-business isolation, a product/customer catalogue, immutable issued-invoice snapshots, Decimal GST calculations, and backend ReportLab PDFs.

## Architecture

- **API:** FastAPI, SQLAlchemy 2, Pydantic, JWT/password authentication.
- **Data:** PostgreSQL in production; `DATABASE_URL` can point to SQLite for local development/tests. Every tenant-owned query is restricted to the authenticated business.
- **Issuing:** an invoice is created as a draft. Issuing runs in a transaction, locks the business settings row, allocates the next unique number, snapshots business/customer/item data, and persists tax totals.
- **GST:** Decimal-only calculations. Matching business/customer state codes uses CGST+SGST; otherwise IGST.
- **PDF:** backend-only ReportLab A4 renderer, with configurable business data. It is intentionally isolated in `app/pdf/invoice.py` for template refinement.

## Setup

1. Copy `.env.example` to `backend/.env` (or set these variables in your shell) and set `DATABASE_URL` and `SECRET_KEY`.
2. Create a PostgreSQL database and run `alembic upgrade head` from `backend` after configuring migrations.
3. `cd backend; python -m venv .venv; .venv\\Scripts\\pip install -r requirements.txt; .venv\\Scripts\\uvicorn app.main:app --reload`
4. `cd frontend; npm install; npm run dev`

The API is served at `http://localhost:8000`, with API docs at `/docs`; the client defaults to `http://localhost:5173`.

## Tests

`cd backend; pytest`

`cd frontend; npm run build`

## Environment

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL SQLAlchemy URL |
| `DATABASE_URL_POOLED` | Pooled Postgres URL used when `VERCEL=1` |
| `PLATFORM_DATABASE_URL` | Optional separate Developer/Platform PostgreSQL DB (defaults to `platform` schema) |
| `SECRET_KEY` | JWT signing secret (required outside development) |
| `CRON_SECRET` | Bearer secret protecting `GET/POST /api/cron/run` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Token lifetime |
| `CORS_ORIGINS` | Comma-separated trusted frontend origins |
| `FRONTEND_URL` | Canonical frontend URL used in email links |
| `DEVELOPER_EMAILS` | Comma-separated bootstrap Developer emails |
| `GOOGLE_CLIENT_ID` | Google OAuth Client ID for Google Sign-In |
| `RESEND_API_KEY` | Resend transactional email API key |
| `EMAIL_FROM` | Verified sender email address |

## PDF reference

Place the source document at `reference/Invoice.pdf`. It was not included in the initial repository, so the current layout is a configurable professional GST layout and needs a final visual calibration pass once that file is supplied.

## Settings & Configuration Module

The `/settings` module organizes business configuration across 12 categories:

- Business Profile (GSTIN validation, Indian address, bank details, logo & signature upload)
- Invoice Configuration (voucher series, defaults, PDF options, custom PDF template management, sample PDF preview)
- Tax & GST Configuration (CGST/SGST/IGST rules, HSN defaults, rounding, inclusive/RCM flags)
- Payment Settings (bank/cash/UPI/cheque accounts, supported modes, BR/CR/ADV series)
- Financial Year & Accounting (Apr 1 – Mar 31 Indian FY, period lock date, FY close/reopen)
- User & Access Management (`OWNER`, `ADMIN`, `ACCOUNTANT`, `STAFF`, `VIEWER` roles stored in PostgreSQL)
- Notifications & Reminders (in-app alert preferences plus optional SMTP/Resend email and WhatsApp metadata fields — external provider credentials must be configured before live email/WhatsApp dispatch)
- Appearance & Preferences (light/dark theme, accent color, table density, default landing page)
- Security (password rotation, session versioning, logout all devices, PostgreSQL login history)
- Data Management (SHA-256 verified or passphrase-encrypted Fernet JSON backups, safe master-data restore, CSV exports, duplicate-safe customer/product CSV imports)
- **Audit Logs:** append-only `audit_logs` per business plus `platform.platform_audit_logs` for Developer operations.
- **Background Jobs & Automation (Phase 7):** Serverless-safe DB-backed scheduler, execution history, concurrency leases, notification outbox with exponential retries, and Developer Console job monitoring. See [docs/OPERATIONS_AND_JOBS.md](docs/OPERATIONS_AND_JOBS.md) for scheduler setup, env vars, recovery runbooks, and Phase 7 APIs.
- **Release Readiness & Runbooks (Phase 8):** Pre-release environment, migration, backup, cron, OAuth, smoke test, and rollback checklist in [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md).
- **About & Support:** application metadata and support contacts.
