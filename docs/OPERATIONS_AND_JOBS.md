# JOBILLS Operations, Background Jobs & Scheduler Guide (Phase 7)

## 1. Background Job Architecture (Why Database-Backed + HTTP Cron)

JOBILLS runs its FastAPI backend on **Vercel Serverless Functions** (`vercel.json` `services.backend`). In-process cron libraries (`APScheduler`, `schedule`, `node-cron`, or `threading.Timer`) do **not** work on serverless deployments because function containers freeze or recycle immediately after responding.

To keep operations **serverless-safe, deterministic, and \$0 on Vercel Hobby/free PostgreSQL**:

1. **Persistent Job Registry (`platform.background_jobs`)**: Stores job definitions, cron metadata, IANA timezone (default `Asia/Kolkata`), pause flags, retry limits, next/last run timestamps, and concurrency leases (`lock_token`, `lock_expires_at`).
2. **Execution Audit History (`platform.background_job_executions`)**: Records every `CRON`, `MANUAL`, and `RETRY` run with duration, attempt number, structured summary JSON, sanitized error text, and `idempotency_key` deduplication.
3. **Notification Outbox (`platform.notification_outbox`)**: Decouples subscription/threshold notifications from request lifecycles using unique deduplication keys (`dedup_key`) and exponential-backoff retries (`2m`, `4m`, `8m`, up to `max_attempts`) dispatched via existing Resend/SMTP mailers and recorded in `platform.email_delivery_logs`.
4. **Concurrency & Crash Recovery**:
   - `_acquire_job_lease()` executes an atomic conditional `UPDATE` requiring `lock_token IS NULL OR lock_expires_at < now`.
   - Before acquiring a lease, `recover_stale_running_jobs()` releases expired leases (`lock_expires_at < now`, 5-minute TTL) caused by interrupted lambdas and marks orphaned `RUNNING` rows as `INTERRUPTED`.
   - Duplicate manual runs while locked return `409 Conflict`; cron runs skip locked jobs as `SKIPPED_LOCKED`.
5. **Provider-Neutral Scheduler Dispatcher (`SchedulerDispatcher`)**:
   - Implemented in `backend/app/services/jobs.py` with `VercelCronDispatcher` validating `Authorization: Bearer <CRON_SECRET>` using constant-time `hmac.compare_digest`.
   - Any scheduler (Vercel Cron, GitHub Actions scheduled workflow, cron-job.org, or internal Developer Console buttons) can trigger `POST /api/cron/run` cleanly without vendor lock-in.

---

## 2. Scheduled Jobs Catalog

| Job Key | Cadence | Timezone | Purpose |
|---|---|---|---|
| `subscription_lifecycle_sweep` | `*/15 * * * *` (15m) | `Asia/Kolkata` | Evaluates trial end, trial expiry -> grace/suspend, billing period end, and grace expiry (`LEGACY_EXEMPT` is never auto-suspended). |
| `subscription_usage_alerts` | `0 * * * *` (60m) | `Asia/Kolkata` | Detects tenants at `>=80%` (`PLAN_USAGE_APPROACHING`) or `100%` (`PLAN_LIMIT_REACHED`) and enqueues deduplicated monthly notices. |
| `notification_retry_dispatch` | `*/5 * * * *` (5m) | `Asia/Kolkata` | Sends `PENDING`/`RETRYING` outbox emails with backoff; tracks recent failed auth/invitation emails in `email_delivery_logs`. |
| `session_and_token_cleanup` | `0 2 * * *` (daily) | `Asia/Kolkata` | Marks overdue `PENDING` invitations `EXPIRED` and prunes old expired OTPs (>7d), reset tokens (>7d), and revoked/expired sessions (>30d). Never modifies financial or audit tables. |

---

## 3. Scheduler Configuration Instructions

### Option A — Free External Scheduler (Recommended for 5–15 min cadence on Vercel Hobby)
Vercel's Hobby tier limits built-in Cron invocations to daily frequency (`0 * * * *` is Pro-only for frequent runs). Using a free **GitHub Actions cron workflow** or **cron-job.org** every 5–15 minutes costs \$0:

```yaml
# Example .github/workflows/jobills-cron.yml (do not store secrets in repo)
on:
  schedule:
    - cron: '*/15 * * * *'
jobs:
  run-jobs:
    runs-on: ubuntu-latest
    steps:
      - run: |
          curl -fsS -X POST "https://<your-jobills-domain>/api/cron/run" \
            -H "Authorization: Bearer ${{ secrets.CRON_SECRET }}"
```

### Option B — Vercel Built-In Scheduler
If upgrading to Vercel Pro (or daily cadence on Hobby), add an authorized cron target calling `POST /api/cron/run` with `CRON_SECRET` set in Vercel Project Environment Variables.

### Local Manual Invocation
```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/cron/run" -H "Authorization: Bearer <YOUR_CRON_SECRET>"
```

---

## 4. Environment Variables

Configure these in Vercel Project Settings (Production & Preview) and local `backend/.env`. **Never commit real secrets.**

| Variable | Required | Purpose |
|---|---|---|
| `DATABASE_URL` | Yes | Primary PostgreSQL SQLAlchemy URL (`postgresql+psycopg://...`) |
| `DATABASE_URL_POOLED` | Vercel Prod | Pooled Postgres connection string used automatically when `VERCEL=1` |
| `PLATFORM_DATABASE_URL` | Optional | Separate Developer/Platform PostgreSQL DB; defaults to `platform` schema in `DATABASE_URL` |
| `SECRET_KEY` | Yes | JWT HS256 signing secret (long random string) |
| `CRON_SECRET` | Yes (Cron) | Bearer token required by `/api/cron/run` (`>=16` random characters) |
| `RESEND_API_KEY` | Recommended | Resend transactional email API key |
| `EMAIL_FROM` | Recommended | Verified sender email address (e.g. `noreply@yourdomain.com`) |
| `GOOGLE_CLIENT_ID` | Optional | Google OAuth Client ID for Sign-In |
| `CORS_ORIGINS` | Yes | Comma-separated allowed frontend origins |
| `FRONTEND_URL` | Optional | Canonical base URL used in reset/invitation email links |
| `DEVELOPER_EMAILS` | Yes | Comma-separated bootstrap Developer email addresses |

---

## 5. Job Recovery, Retry & Troubleshooting Procedures

1. **Transient Failures**: Failed runs automatically schedule `next_retry_at` (`2m * attempt`) up to `max_retries` (`RETRY_SCHEDULED`). Inspect details under **Developer Console → Background Jobs**.
2. **Manual Retry / Immediate Run**: Click **Run Now** or **Retry** next to any job in **Developer Console → Background Jobs** (audited in `platform_audit_logs`).
3. **Stuck / Interrupted Jobs**: If a serverless worker times out, its lease expires after 5 minutes. The next cron or console load automatically transitions orphaned `RUNNING` rows to `INTERRUPTED` and unlocks the job cleanly.
4. **Pause Maintenance**: Click **Pause** on any job during incident triage; **Resume** re-enables scheduled dispatch cleanly.
5. **Email Failures**: Failed subscription/usage emails stay queued in **Notification Outbox** (`NotificationOutbox`). Once `RESEND_API_KEY` / SMTP is restored, either wait for `notification_retry_dispatch` or click **Retry Send** on an outbox entry. Passwords, OTPs, and raw invitation/reset tokens are **never** stored in outbox payloads or error summaries (`sanitize_log_text` redacts secrets/tokens).

---

## 6. Key API Endpoints Added in Phase 7

- `GET` / `POST /api/cron/run?job_key=<optional>` — Cron dispatcher (`Authorization: Bearer <CRON_SECRET>` required).
- `GET /api/developer/jobs` — List scheduled jobs, execution history, and notification outbox (`DEVELOPER`).
- `POST /api/developer/jobs/{job_key}/run` — Trigger a job manually (`DEVELOPER`).
- `POST /api/developer/jobs/{job_key}/retry` — Retry a failed/retrying job (`DEVELOPER`).
- `POST /api/developer/jobs/{job_key}/pause` & `/resume` — Pause or resume scheduled execution (`DEVELOPER`).
- `PUT /api/developer/jobs/{job_key}/schedule` — Configure `cron_expression`, `interval_minutes`, IANA `timezone`, and `max_retries` (`DEVELOPER`).
- `POST /api/developer/notifications/outbox/{outbox_id}/retry` — Immediately retry an outbox notification (`DEVELOPER`).
- `PUT /api/invoices/{invoice_id}` — Edit an existing `DRAFT` invoice (`invoices.create`; immutable once issued).

---

## 7. Deployment Instructions

1. Push approved code to `main` (only after explicit user approval).
2. Run database migrations against production PostgreSQL:
   `cd backend && alembic upgrade head` (applies `0011_phase7_background_jobs.py`; startup Postgres guards are also idempotent).
3. Set `CRON_SECRET` in Vercel Environment Variables and configure your scheduler (GitHub Actions / Vercel Cron) to hit `POST /api/cron/run`.
4. Verify health (`GET /api/health`), Developer Console → **Background Jobs**, and Admin Dashboard **Subscription & Plan Usage** card.

---

## 8. Known Limitations

- Password reset, registration OTP, and accountant invitation links are sent synchronously during user requests because they carry short-lived raw tokens that must never be persisted in plaintext inside `NotificationOutbox`; delivery failures are logged cleanly in `platform.email_delivery_logs` so Admins/Developers can resend invitations safely.
- On Vercel Hobby without an external cron trigger, scheduled jobs run only when `GET/POST /api/cron/run` is triggered externally (or on-demand from the Developer Console).
