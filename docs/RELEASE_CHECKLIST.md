# JOBILLS Production Release Checklist & Operations Runbook

> **Important:** Never print or commit actual secret values (`SECRET_KEY`, `CRON_SECRET`, `RESEND_API_KEY`, database passwords, or OAuth secrets) in Git or logs.

---

## 1. Pre-Release Release Checklist

- [ ] **1. Required Environment Variables Set (Vercel Production & Preview)**
  - `DATABASE_URL`: PostgreSQL SQLAlchemy connection string (`postgresql+psycopg://...`)
  - `DATABASE_URL_POOLED`: Pooled PostgreSQL URL used when `VERCEL=1`
  - `PLATFORM_DATABASE_URL`: Optional dedicated PostgreSQL URL for `platform` schema tables (omit to share `DATABASE_URL` under schema `platform`)
  - `SECRET_KEY`: Cryptographically random JWT signing secret (>= 32 chars)
  - `CRON_SECRET`: Random bearer token (>= 16 chars) for `/api/cron/run`
  - `ACCESS_TOKEN_EXPIRE_MINUTES`: `480` (recommended)
  - `CORS_ORIGINS`: Exact comma-separated HTTPS frontend origins (e.g. `https://jobills.vercel.app`)
  - `FRONTEND_URL`: Exact canonical HTTPS frontend URL (e.g. `https://jobills.vercel.app`)
  - `DEVELOPER_EMAILS`: Comma-separated authorized bootstrap Developer emails
  - `RESEND_API_KEY` and `EMAIL_FROM`: Verified transactional email sender on Resend
  - `GOOGLE_CLIENT_ID`: Google OAuth Web Client ID (if Google Sign-In enabled)

- [ ] **2. Verified Production Database Backup Taken**
  - Create a verified `pg_dump` snapshot outside the repository and confirm restore readability **before** running any production schema migration.
  - Note business-level JSON / Fernet-encrypted snapshots can also be downloaded from **Settings → Data Management**.

- [ ] **3. Production Database Migration Sequence Executed**
  - Inspect target revision: `cd backend && python -m alembic current`
  - Apply migrations through `0011`: `cd backend && python -m alembic upgrade head`
  - Verify target revision: `python -m alembic current` -> `0011 (head)`
  - Verify existing JK Enterprises records & subscription remain `LEGACY_EXEMPT`.

- [ ] **4. Vercel Configuration & Deployment Verified**
  - Confirm `vercel.json` builds both `frontend` (Vite static bundle) and `backend` (`app/main.py` FastAPI service) with `/api/(.*)` routed to `backend`.
  - Confirm `frontend` bundle builds cleanly (`npm run build`).

- [ ] **5. `CRON_SECRET` & External Scheduler Setup Configured**
  - Set `CRON_SECRET` in Vercel Environment Variables.
  - Configure free external cron (GitHub Actions schedule or cron-job.org every 15 minutes) — or Vercel Schedules on Pro — to call:
    `POST https://<production-domain>/api/cron/run` with header `Authorization: Bearer <CRON_SECRET>`.
  - See [OPERATIONS_AND_JOBS.md](OPERATIONS_AND_JOBS.md) for scheduler examples.

- [ ] **6. Email Provider Configuration Verified**
  - Verify sending domain DKIM/SPF in Resend matches `EMAIL_FROM`.
  - Trigger a test password reset or OTP flow and confirm `SENT` status in **Developer Console → Monitoring & Email Logs**.

- [ ] **7. Google OAuth Authorized Origins Verified**
  - In Google Cloud Console → Credentials → OAuth 2.0 Client IDs:
    - Add exact production origin (e.g. `https://jobills.vercel.app`) to **Authorized JavaScript origins** (JOBILLS uses Google Identity Services client-side ID tokens verified server-side via Google public keys; verify `GOOGLE_CLIENT_ID` matches).

- [ ] **8. Domain & CORS Settings Checked**
  - Ensure `CORS_ORIGINS` contains exact HTTPS domain(s) with no trailing slashes and no wildcard `*`.

- [ ] **9. Post-Deployment Smoke Tests**
  1. `GET /api/health` -> `200 {"status": "ok"}`.
  2. Developer login -> `/dev` loads **Platform Overview**, **Subscriptions**, **Background Jobs**, **Monitoring & Email Logs**.
  3. Trigger `subscription_lifecycle_sweep` manually from **Developer Console → Background Jobs** -> `SUCCEEDED`.
  4. Admin login -> `/dashboard` displays financial summary + **Subscription & Plan Usage** card.
  5. Issue a draft/test invoice or inspect ledger -> PDF opens cleanly, reconciliation integrity passes (`POST /api/settings/data/verify-integrity`).
  6. Cron endpoint rejects unauthenticated call (`401`) and accepts `Bearer <CRON_SECRET>` (`200`).

- [ ] **10. Rollback Procedure Ready**
  - Roll back Vercel deployment instantaneously via Vercel Dashboard **Promote Previous Deployment**.
  - If schema rollback is required: restore from the pre-migration `pg_dump` backup, or carefully run targeted `alembic downgrade <prior_rev>` only if no incompatible Phase 6/7 rows must be kept.

---

## 2. User Onboarding & Developer Operations Summary

### Developer Provisioning
Developer privileges are **never** assignable through public registration. Provision authorized Developers via CLI:
```bash
cd backend
python -m app.scripts.provision_developer --email dev@example.com --password "<StrongPassword>"
```

### Business Owner (Admin) Onboarding
1. Register with Email + 6-digit OTP (or Google Sign-In).
2. Complete Business Onboarding (Business Name, State/State Code, GSTIN optional, Indian Financial Year voucher series).
3. Configure Profile, Logo, Authorised Signature, and Tax/Invoice preferences in `/settings`.
4. Invite Accountants cleanly from **Settings → Team Members** (`24h` single-use hashed email links).

### Accountant Operations
- Accepts emailed invitation link at `/accept-invitation` (email locked to invitation).
- Gains scoped access to **Dashboard**, **Create / Edit Draft / Issue Invoices**, **Invoice History**, **Party Ledger**, **Customers**, **Products**, **Payments & Vouchers**, and **Reports** without access to Admin settings, invoice cancellation, or platform administration.

### Backup & Recovery Runbook
- **Business Snapshots**: **Settings → Data Management** exports SHA-256 checksummed JSON or passphrase-encrypted Fernet snapshots (`.enc.json`) storing customers, products, invoices, payments, ledger entries, opening balances, and adjustments.
- **Database Integrity Audit**: Run `POST /api/settings/data/verify-integrity` or click **Verify Invoice & Data Integrity** in Data Management to verify issued invoice snapshots, line items, ledger debits, and backup checksums.
