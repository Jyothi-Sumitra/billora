from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import logging
from pathlib import Path
import re
import secrets
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from app.api.deps import (
    RequirePermission,
    TenantContext,
    current_business,
    current_business_context,
    current_developer,
    current_token_claims,
    current_user,
    decode_refresh_token,
    get_active_platform_admin,
    require_roles,
)
from app.core.config import get_settings
from app.core.database import Base, engine, get_db
from app.core.platform_db import get_platform_db, init_platform_schema
from app.core.security import (
    check_db_rate_limit,
    check_login_rate_limit,
    clear_db_rate_limit,
    clear_failed_logins,
    create_access_token,
    create_refresh_token,
    hash_password,
    record_db_rate_failure,
    record_failed_login,
    verify_password,
)
from app.models import (
    AuditLog,
    Business,
    BusinessBackup,
    BusinessMembership,
    BusinessSettings,
    BusinessStatus,
    BusinessSubscription,
    Customer,
    CustomerTransaction,
    EmailOtp,
    FeedbackEntry,
    FinancialAdjustment,
    Invoice,
    InvoiceStatus,
    InvoiceTemplate,
    LoginEvent,
    LoginSecurityState,
    MembershipRole,
    MembershipStatus,
    OpeningBalance,
    PasswordResetToken,
    PaymentAllocation,
    PaymentReceipt,
    PaymentStatus,
    PlatformAdmin,
    PlatformAuditLog,
    PlatformRegisteredBusiness,
    PlatformRegisteredUser,
    Product,
    SubscriptionPlan,
    SubscriptionStatus,
    SupportAccessSession,
    User,
    UserRole,
    UserSession,
    VoucherSeries,
    VoucherSeriesKind,
)
from app.pdf.invoice import render_invoice, render_sample_invoice
from app.pdf.statement import render_statement_csv, render_statement_pdf
from app.schemas import (
    BackupRequestIn,
    BackgroundJobScheduleUpdateIn,
    BusinessIn,
    BusinessStatusUpdateIn,
    BusinessSubscriptionUpdateIn,
    ChangePasswordIn,
    CustomerIn,
    CustomerOut,
    DeleteAccountIn,
    FeedbackIn,
    FinancialAdjustmentIn,
    GoogleLoginIn,
    InvitationAcceptIn,
    InvitationCreateIn,
    InvoiceCancelIn,
    InvoiceIn,
    OpeningBalanceIn,
    OpeningBalanceOut,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    PaymentIn,
    PaymentPreviewIn,
    PaymentReceiptOut,
    PaymentReverseIn,
    PaymentUpdateIn,
    PlatformAdminGrantIn,
    PlatformSettingsIn,
    ProductIn,
    ProductOut,
    RefreshTokenIn,
    RegisterIn,
    RegisterOtpVerifyIn,
    SettingsFinancialYearIn,
    SettingsInvoiceIn,
    SettingsNotificationsIn,
    SettingsPaymentIn,
    SettingsProfileIn,
    SettingsSecurityIn,
    SettingsTaxIn,
    SubscriptionPaymentReviewIn,
    SubscriptionPlanIn,
    SubscriptionPlanRequestIn,
    SubscriptionTransitionIn,
    SupportSessionCreateIn,
    SwitchContextIn,
    ThemePreferenceIn,
    TokenOut,
    UserCreateIn,
    UserOut,
    UserResetPasswordIn,
    UserUpdateIn,
    VoucherSeriesIn,
    VoucherSeriesOut,
)
from app.services.audit import log_audit, log_platform_audit, parse_closed_fys, record_login_event
from app.services.invitations import (
    accept_invitation,
    create_accountant_invitation,
    get_member_activity,
    list_invitations,
    list_team_members,
    resend_accountant_invitation,
    revoke_accountant_invitation,
    update_member_status,
    validate_invitation_token,
)
from app.services.permissions import ALL_BUSINESS_PERMISSIONS_V1, resolve_permissions, seed_permissions
from app.services.data_mgmt import (
    export_business_backup,
    export_customers_csv,
    export_invoices_csv,
    export_payments_csv,
    import_customers_csv,
    import_products_csv,
    list_business_backups,
    restore_business_backup,
    verify_invoice_and_data_integrity,
)
from app.services.google_auth import verify_google_id_token
from app.services.mailer import (
    is_email_configured,
    log_email_delivery,
    sanitize_log_text,
    send_account_locked_email,
    send_email_best_effort,
    send_failed_attempts_warning_email,
    send_password_reset_email,
    send_registration_otp_email,
)
from app.services.platform_ops import (
    get_business_metadata,
    get_platform_overview,
    get_platform_settings_dict,
    get_system_health,
    list_backup_status_paginated,
    list_businesses_paginated,
    list_email_logs_paginated,
    list_platform_audit_logs_paginated,
    list_subscriptions_view,
    list_support_sessions_paginated,
    list_users_paginated,
    record_platform_error,
    set_platform_admin_access,
    update_business_subscription,
    update_platform_settings,
    upsert_subscription_plan,
)
from app.services.subscriptions import (
    build_subscription_overview,
    build_upi_payment_intent,
    enforce_entitlement,
    get_business_usage,
    process_all_subscriptions_lifecycle,
    review_plan_payment_request,
    submit_plan_payment_request,
    transition_business_subscription,
)
from app.services.financial_year import available_financial_years, date_to_fy_short
from app.services.dashboard import get_dashboard_data
from app.services.gst import money
from app.services.invoices import cancel_invoice, create_draft, issue, update_draft
from app.services.jobs import (
    VercelCronDispatcher,
    execute_job,
    list_jobs_and_history,
    retry_failed_job,
    retry_outbox_item,
    set_job_paused,
    update_job_schedule,
)
from app.services.ledger import (
    balance_label,
    get_customer_balance,
    get_customer_ledger,
    get_outstanding_balances_report,
    record_adjustment,
    record_opening_balance,
)
from app.services.payments import (
    get_outstanding_invoices,
    preview_payment_classification,
    record_payment,
    reverse_payment,
    update_payment,
)
from app.services.vouchers import configure_voucher_series

def _ensure_postgres_enums() -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for enum_sql in (
            "DO $$ BEGIN CREATE TYPE userrole AS ENUM ('DEVELOPER', 'ADMIN', 'ACCOUNTANT'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
            "ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'DEVELOPER';",
            "DO $$ BEGIN CREATE TYPE businessstatus AS ENUM ('ACTIVE', 'SUSPENDED', 'ARCHIVED'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
            "DO $$ BEGIN CREATE TYPE membershiprole AS ENUM ('ADMIN', 'ACCOUNTANT'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
            "DO $$ BEGIN CREATE TYPE membershipstatus AS ENUM ('ACTIVE', 'DEACTIVATED', 'REVOKED'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
            "DO $$ BEGIN CREATE TYPE invitationstatus AS ENUM ('PENDING', 'ACCEPTED', 'EXPIRED', 'REVOKED', 'SEND_FAILED'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
            "DO $$ BEGIN CREATE TYPE subscriptionstatus AS ENUM ('TRIALING', 'ACTIVE', 'PAST_DUE', 'SUSPENDED', 'CANCELLED', 'LEGACY_EXEMPT'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
        ):
            conn.execute(text(enum_sql))


def _ensure_postgres_user_columns() -> None:
    if engine.dialect.name != "postgresql":
        return
    stmts = [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS business_id INTEGER REFERENCES businesses(id);",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS role userrole NOT NULL DEFAULT 'ADMIN';",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS created_by INTEGER REFERENCES users(id);",
        "CREATE INDEX IF NOT EXISTS ix_users_business_id ON users (business_id);",
        "ALTER TABLE invoice_templates ADD COLUMN IF NOT EXISTS template_bytes BYTEA;",
        "UPDATE users u SET business_id = b.id FROM businesses b WHERE b.owner_id = u.id AND u.business_id IS NULL;",
        "UPDATE users SET role = 'ADMIN' WHERE role::text = 'OWNER';",
        "UPDATE users SET role = 'ACCOUNTANT' WHERE role::text IN ('STAFF', 'VIEWER');",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS website VARCHAR(255);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS registration_details TEXT;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS business_type VARCHAR(80) DEFAULT 'Manufacturing';",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS city VARCHAR(100);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS pincode VARCHAR(10);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS logo_bytes BYTEA;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS logo_mime VARCHAR(80);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS signature_bytes BYTEA;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS signature_mime VARCHAR(80);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS account_holder_name VARCHAR(150);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS manual_numbering BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS fy_numbering BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_notes TEXT;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_payment_terms VARCHAR(150);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_due_days INTEGER NOT NULL DEFAULT 30;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS invoice_footer TEXT;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS pdf_page_size VARCHAR(20) NOT NULL DEFAULT 'A4';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS pdf_filename_format VARCHAR(120) NOT NULL DEFAULT '{number}';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS invoice_layout VARCHAR(40) NOT NULL DEFAULT 'standard';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_dc_fields BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_transport_fields BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_bank_details BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS show_signature BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS gst_registration_type VARCHAR(40) NOT NULL DEFAULT 'REGULAR';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_gst_rate NUMERIC(5,2) NOT NULL DEFAULT 18.00;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_hsn_code VARCHAR(20);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS tax_inclusive_pricing BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS reverse_charge_applicable BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS rounding_mode VARCHAR(30) NOT NULL DEFAULT 'ROUND_HALF_UP';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS gst_invoice_format VARCHAR(40) NOT NULL DEFAULT 'TAX_INVOICE';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS upi_id VARCHAR(120);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS upi_name VARCHAR(120);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS cash_account_name VARCHAR(150) NOT NULL DEFAULT 'Cash in Hand';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS cheque_favouring VARCHAR(150);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS supported_payment_modes VARCHAR(200) NOT NULL DEFAULT 'CASH,BANK_TRANSFER,UPI,CHEQUE,OTHER';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_payment_mode VARCHAR(30) NOT NULL DEFAULT 'BANK_TRANSFER';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS payment_receipt_format VARCHAR(40) NOT NULL DEFAULT 'STANDARD';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS require_payment_reference BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS payment_narration_template VARCHAR(255);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS allow_customer_advance BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS auto_allocate_fifo BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS fy_start_month INTEGER NOT NULL DEFAULT 4;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS fy_start_day INTEGER NOT NULL DEFAULT 1;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS date_format VARCHAR(20) NOT NULL DEFAULT 'DD-MM-YYYY';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS number_format VARCHAR(20) NOT NULL DEFAULT 'INDIAN';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS decimal_precision INTEGER NOT NULL DEFAULT 2;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS locked_until_date DATE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS closed_financial_years TEXT;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_invoice_created BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_payment_received BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_overdue_invoices BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS overdue_alert_days INTEGER NOT NULL DEFAULT 30;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_outstanding_balance BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_payment_reminders BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_backup_completion BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS notify_security_alerts BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS email_provider VARCHAR(60);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS email_sender VARCHAR(255);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS email_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS whatsapp_provider VARCHAR(60);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS whatsapp_number VARCHAR(30);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS whatsapp_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS theme_mode VARCHAR(20) NOT NULL DEFAULT 'light';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS accent_color VARCHAR(20) NOT NULL DEFAULT '#175ea8';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS sidebar_collapsed BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS language VARCHAR(10) NOT NULL DEFAULT 'en';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS currency_display VARCHAR(10) NOT NULL DEFAULT '₹';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_dashboard_period VARCHAR(20) NOT NULL DEFAULT 'fy';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS table_density VARCHAR(20) NOT NULL DEFAULT 'comfortable';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS default_landing_page VARCHAR(40) NOT NULL DEFAULT '/dashboard';",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS invoice_preview_zoom INTEGER NOT NULL DEFAULT 100;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS session_timeout_minutes INTEGER NOT NULL DEFAULT 480;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS two_factor_ready BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS recovery_email VARCHAR(255);",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS auto_backup_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE business_settings ADD COLUMN IF NOT EXISTS last_backup_at TIMESTAMP;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS auth_provider VARCHAR(30) NOT NULL DEFAULT 'email';",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS google_sub VARCHAR(120);",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;",
        "CREATE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;",
        """
        DO $$
        DECLARE r record;
        BEGIN
          FOR r IN
            SELECT c.conname
            FROM pg_constraint c
            WHERE c.conrelid = 'businesses'::regclass
              AND c.contype = 'u'
              AND (SELECT array_agg(a.attname::text ORDER BY x.ord)
                   FROM unnest(c.conkey) WITH ORDINALITY AS x(attnum, ord)
                   JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = x.attnum) = ARRAY['owner_id']
          LOOP
            EXECUTE format('ALTER TABLE businesses DROP CONSTRAINT %I', r.conname);
          END LOOP;
        END $$;
        """,
        "CREATE INDEX IF NOT EXISTS ix_businesses_owner_id ON businesses (owner_id);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS slug VARCHAR(120);",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS status businessstatus NOT NULL DEFAULT 'ACTIVE';",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS suspended_reason TEXT;",
        "ALTER TABLE businesses ADD COLUMN IF NOT EXISTS suspended_at TIMESTAMP;",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_businesses_slug ON businesses (slug);",
        "UPDATE businesses SET status = CASE WHEN deleted_at IS NOT NULL OR active = FALSE THEN 'ARCHIVED'::businessstatus ELSE 'ACTIVE'::businessstatus END WHERE status = 'ACTIVE'::businessstatus AND (deleted_at IS NOT NULL OR active = FALSE);",
        "ALTER TABLE invoice_items ADD COLUMN IF NOT EXISTS business_id INTEGER REFERENCES businesses(id);",
        "UPDATE invoice_items SET business_id = (SELECT invoices.business_id FROM invoices WHERE invoices.id = invoice_items.invoice_id) WHERE business_id IS NULL;",
        """
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='invoice_items' AND column_name='business_id' AND is_nullable='YES')
             AND NOT EXISTS (SELECT 1 FROM invoice_items WHERE business_id IS NULL) THEN
            ALTER TABLE invoice_items ALTER COLUMN business_id SET NOT NULL;
          END IF;
        END $$;
        """,
        "CREATE INDEX IF NOT EXISTS ix_invoice_items_business_id ON invoice_items (business_id);",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_customers_id_biz') THEN ALTER TABLE customers ADD CONSTRAINT uq_customers_id_biz UNIQUE (id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_invoices_id_biz') THEN ALTER TABLE invoices ADD CONSTRAINT uq_invoices_id_biz UNIQUE (id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_payment_receipts_id_biz') THEN ALTER TABLE payment_receipts ADD CONSTRAINT uq_payment_receipts_id_biz UNIQUE (id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_invoice_item_invoice_biz') THEN ALTER TABLE invoice_items ADD CONSTRAINT fk_invoice_item_invoice_biz FOREIGN KEY (invoice_id, business_id) REFERENCES invoices(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_opening_bal_cust_biz') THEN ALTER TABLE opening_balances ADD CONSTRAINT fk_opening_bal_cust_biz FOREIGN KEY (customer_id, business_id) REFERENCES customers(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_payment_cust_biz') THEN ALTER TABLE payment_receipts ADD CONSTRAINT fk_payment_cust_biz FOREIGN KEY (customer_id, business_id) REFERENCES customers(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_alloc_payment_biz') THEN ALTER TABLE payment_allocations ADD CONSTRAINT fk_alloc_payment_biz FOREIGN KEY (payment_receipt_id, business_id) REFERENCES payment_receipts(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_alloc_invoice_biz') THEN ALTER TABLE payment_allocations ADD CONSTRAINT fk_alloc_invoice_biz FOREIGN KEY (invoice_id, business_id) REFERENCES invoices(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_fin_adj_cust_biz') THEN ALTER TABLE financial_adjustments ADD CONSTRAINT fk_fin_adj_cust_biz FOREIGN KEY (customer_id, business_id) REFERENCES customers(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_cust_txn_cust_biz') THEN ALTER TABLE customer_transactions ADD CONSTRAINT fk_cust_txn_cust_biz FOREIGN KEY (customer_id, business_id) REFERENCES customers(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_cust_txn_invoice_biz') THEN ALTER TABLE customer_transactions ADD CONSTRAINT fk_cust_txn_invoice_biz FOREIGN KEY (invoice_id, business_id) REFERENCES invoices(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_cust_txn_payment_biz') THEN ALTER TABLE customer_transactions ADD CONSTRAINT fk_cust_txn_payment_biz FOREIGN KEY (payment_receipt_id, business_id) REFERENCES payment_receipts(id, business_id); END IF; END $$;",
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_cust_txn_source_entry') THEN ALTER TABLE customer_transactions DROP CONSTRAINT uq_cust_txn_source_entry; END IF; END $$;",
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_cust_txn_biz_source_entry') THEN ALTER TABLE customer_transactions ADD CONSTRAINT uq_cust_txn_biz_source_entry UNIQUE (business_id, source_type, source_id, entry_type); END IF; END $$;",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_invite_biz_email_pending ON business_invitations (business_id, lower(email)) WHERE status = 'PENDING';",
        "CREATE INDEX IF NOT EXISTS ix_invoices_biz_status_created ON invoices (business_id, status, created_at);",
        "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS description TEXT;",
        "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS trial_days INTEGER NOT NULL DEFAULT 14;",
        "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS grace_period_days INTEGER NOT NULL DEFAULT 7;",
        "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS max_customers INTEGER;",
        "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS max_products INTEGER;",
        "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS max_storage_mb INTEGER;",
        "ALTER TABLE business_subscriptions ADD COLUMN IF NOT EXISTS grace_ends_at TIMESTAMP;",
        "ALTER TABLE business_subscriptions ADD COLUMN IF NOT EXISTS past_due_since TIMESTAMP;",
        "ALTER TABLE business_subscriptions ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMP;",
        "ALTER TABLE business_subscriptions ADD COLUMN IF NOT EXISTS suspended_at TIMESTAMP;",
        "ALTER TABLE business_subscriptions ADD COLUMN IF NOT EXISTS notes TEXT;",
        """
        CREATE TABLE IF NOT EXISTS subscription_notifications (
            id SERIAL PRIMARY KEY,
            business_id INTEGER NOT NULL REFERENCES businesses(id),
            notification_type VARCHAR(40) NOT NULL,
            dedup_key VARCHAR(120) NOT NULL,
            recipient_email VARCHAR(255) NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            sent_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_sub_notif_biz_dedup UNIQUE (business_id, dedup_key)
        );
        """,
        "CREATE INDEX IF NOT EXISTS ix_sub_notif_biz_type ON subscription_notifications (business_id, notification_type);",
        "ALTER TABLE business_subscriptions ADD COLUMN IF NOT EXISTS billing_cycle VARCHAR(20) NOT NULL DEFAULT 'MONTHLY';",
        "ALTER TABLE subscription_history ADD COLUMN IF NOT EXISTS billing_cycle VARCHAR(20);",
        """
        CREATE TABLE IF NOT EXISTS subscription_payment_requests (
            id SERIAL PRIMARY KEY,
            business_id INTEGER NOT NULL REFERENCES businesses(id),
            requested_by_user_id INTEGER NOT NULL REFERENCES users(id),
            plan_id INTEGER NOT NULL REFERENCES subscription_plans(id),
            billing_cycle VARCHAR(20) NOT NULL DEFAULT 'MONTHLY',
            amount_inr NUMERIC(12, 2) NOT NULL DEFAULT 0,
            payment_mode VARCHAR(30) NOT NULL DEFAULT 'UPI',
            payment_reference VARCHAR(120) NOT NULL,
            notes TEXT,
            status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
            reviewed_by_user_id INTEGER REFERENCES users(id),
            review_notes TEXT,
            reviewed_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """,
        "CREATE INDEX IF NOT EXISTS ix_sub_pay_req_biz_status ON subscription_payment_requests (business_id, status);",
    ]
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(780142008)"))
        for sql in stmts:
            conn.execute(text(sql))


def _ensure_postgres_v1_backfill() -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(780142009)"))
        conn.execute(
            text(
                "INSERT INTO subscription_plans (code, name, price_inr_monthly, price_inr_yearly, features_json, active) "
                "SELECT 'FREE_LEGACY', 'Founder / Free Legacy', 0, 0, '{\"backups\": true, \"reports\": true}', TRUE "
                "WHERE NOT EXISTS (SELECT 1 FROM subscription_plans WHERE code = 'FREE_LEGACY')"
            )
        )
        conn.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
        ver = conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
        if ver not in ("0008", "0009", "0010", "0011", "0012", "0013", "0014"):
            conn.execute(
                text(
                    "INSERT INTO platform_admins (user_id, is_active, mfa_enforced, notes) "
                    "SELECT id, active, FALSE, 'Migrated in 0008' FROM users "
                    "WHERE role::text = 'DEVELOPER' AND deleted_at IS NULL "
                    "ON CONFLICT (user_id) DO NOTHING"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO business_memberships (business_id, user_id, role, status, membership_token_version, permission_profile) "
                    "SELECT b.id, b.owner_id, 'ADMIN'::membershiprole, "
                    "CASE WHEN u.active THEN 'ACTIVE'::membershipstatus ELSE 'DEACTIVATED'::membershipstatus END, 1, 'FIXED_V1' "
                    "FROM businesses b JOIN users u ON u.id = b.owner_id "
                    "ON CONFLICT (business_id, user_id) DO NOTHING"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO business_memberships (business_id, user_id, role, status, membership_token_version, permission_profile) "
                    "SELECT u.business_id, u.id, "
                    "CASE WHEN u.role::text = 'ADMIN' THEN 'ADMIN'::membershiprole ELSE 'ACCOUNTANT'::membershiprole END, "
                    "CASE WHEN u.active THEN 'ACTIVE'::membershipstatus ELSE 'DEACTIVATED'::membershipstatus END, 1, 'FIXED_V1' "
                    "FROM users u WHERE u.business_id IS NOT NULL AND u.role::text IN ('ADMIN', 'ACCOUNTANT') "
                    "ON CONFLICT (business_id, user_id) DO NOTHING"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO business_subscriptions (business_id, plan_id, status, auto_renew) "
                    "SELECT b.id, (SELECT id FROM subscription_plans WHERE code = 'FREE_LEGACY' LIMIT 1), 'LEGACY_EXEMPT'::subscriptionstatus, FALSE "
                    "FROM businesses b ON CONFLICT (business_id) DO NOTHING"
                )
            )
        if ver != "0011":
            conn.execute(text("DELETE FROM alembic_version"))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('0011')"))


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sync_platform_user(platform_db: Session, u: User) -> None:
    rec = platform_db.query(PlatformRegisteredUser).filter_by(app_user_id=u.id).first()
    if not rec:
        rec = PlatformRegisteredUser(app_user_id=u.id, email=u.email, full_name=u.full_name)
        platform_db.add(rec)
    rec.email = u.email
    rec.full_name = u.full_name
    rec.auth_provider = u.auth_provider or "email"
    rec.email_verified = bool(u.email_verified)
    rec.business_id = u.business_id
    rec.role = u.role.value if hasattr(u.role, "value") else str(u.role)
    rec.active = bool(u.active)
    rec.deleted_at = u.deleted_at
    rec.last_login_at = u.last_login_at
    platform_db.commit()


def _sync_platform_business(platform_db: Session, b: Business, owner_email: str) -> None:
    rec = platform_db.query(PlatformRegisteredBusiness).filter_by(app_business_id=b.id).first()
    if not rec:
        rec = PlatformRegisteredBusiness(
            app_business_id=b.id,
            owner_user_id=b.owner_id,
            owner_email=owner_email,
            name=b.name,
            state=b.state,
            state_code=b.state_code,
        )
        platform_db.add(rec)
    rec.owner_email = owner_email
    rec.name = b.name
    rec.gstin = b.gstin
    rec.business_type = b.business_type
    rec.state = b.state
    rec.state_code = b.state_code
    rec.active = bool(b.active)
    rec.deleted_at = b.deleted_at
    platform_db.commit()


def _resolve_frontend_origin(request: Request) -> str:
    cfg = get_settings().frontend_url.strip().rstrip("/")
    if cfg:
        return cfg
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin:
        return origin
    return str(request.base_url).rstrip("/")


def _run_startup_schema_init() -> None:
    _ensure_postgres_enums()
    Base.metadata.create_all(bind=engine)
    _ensure_postgres_user_columns()
    init_platform_schema()
    _ensure_postgres_v1_backfill()
    with next(get_db()) as app_db, next(get_platform_db()) as plat_db:
        seed_permissions(app_db)
        app_db.commit()
        existing_uids = {r[0] for r in plat_db.query(PlatformRegisteredUser.app_user_id).all()}
        missing_users = app_db.query(User).filter(~User.id.in_(existing_uids)).all() if existing_uids else app_db.query(User).all()
        for u in missing_users:
            _sync_platform_user(plat_db, u)

        existing_bids = {r[0] for r in plat_db.query(PlatformRegisteredBusiness.app_business_id).all()}
        missing_bizs = app_db.query(Business).filter(~Business.id.in_(existing_bids)).all() if existing_bids else app_db.query(Business).all()
        owner_ids = {b.owner_id for b in missing_bizs}
        owners_map = {u.id: u.email for u in app_db.query(User).filter(User.id.in_(owner_ids)).all()} if owner_ids else {}
        for b in missing_bizs:
            _sync_platform_business(plat_db, b, owners_map.get(b.owner_id, ""))


def _is_postgres_schema_current() -> bool:
    """Single lightweight query so Vercel cold starts skip 200+ redundant DDL statements."""
    if engine.dialect.name != "postgresql":
        return False
    try:
        with engine.connect() as conn:
            found = conn.execute(
                text(
                    "SELECT COUNT(*) FROM information_schema.columns "
                    "WHERE (table_name = 'business_subscriptions' AND column_name = 'billing_cycle') "
                    "   OR (table_name = 'business_settings' AND column_name = 'overdue_alert_days') "
                    "   OR (table_name = 'subscription_payment_requests' AND column_name = 'payment_reference')"
                )
            ).scalar()
            return int(found or 0) == 3
    except Exception:
        return False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        if engine.dialect.name == "postgresql":
            if _is_postgres_schema_current():
                yield
                return
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock_conn:
                lock_conn.execute(text("SELECT pg_advisory_lock(780142007)"))
                try:
                    _run_startup_schema_init()
                finally:
                    lock_conn.execute(text("SELECT pg_advisory_unlock(780142007)"))
        else:
            _run_startup_schema_init()
    except Exception:
        logging.getLogger("jobills.startup").exception("Startup schema initialization encountered an error")
    yield


app = FastAPI(title="Jobills API", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
def unhandled_exception_handler(request: Request, exc: Exception):
    logging.getLogger("jobills.api").exception("Unhandled server exception on %s", request.url.path)
    try:
        with next(get_platform_db()) as plat_db:
            record_platform_error(
                plat_db,
                source="API",
                error_type=type(exc).__name__,
                summary=sanitize_log_text(str(exc)),
                path=request.url.path,
                status_code=500,
            )
    except Exception:
        pass
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/health")
@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/auth/providers")
def auth_providers(platform_db: Session = Depends(get_platform_db)):
    s = get_settings()
    cfg = get_platform_settings_dict(platform_db)
    return {
        "google_enabled": bool(s.google_client_id) and bool(cfg.get("google_signin_enabled", True)),
        "google_client_id": (s.google_client_id or None) if cfg.get("google_signin_enabled", True) else None,
        "email_configured": is_email_configured(),
        "registration_enabled": bool(cfg.get("registration_enabled", True)),
        "maintenance_banner": cfg.get("maintenance_banner") or "",
        "support_email": s.support_email,
    }


@app.post("/api/auth/register/request-otp")
def request_register_otp(
    data: RegisterIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    cfg = get_platform_settings_dict(platform_db)
    if not cfg.get("registration_enabled", True):
        raise HTTPException(403, "New business registrations are currently paused by the platform administrator.")
    email = data.email.lower().strip()
    existing = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    if existing:
        raise HTTPException(409, "Email already registered")

    now = _utc_now_naive()
    platform_db.query(EmailOtp).filter(
        EmailOtp.email == email,
        EmailOtp.consumed_at.is_(None),
    ).update({"consumed_at": now})

    otp = f"{secrets.randbelow(1_000_000):06d}"
    otp_hash = hashlib.sha256(otp.encode("utf-8")).hexdigest()
    rec = EmailOtp(
        email=email,
        full_name=data.full_name.strip(),
        password_hash=hash_password(data.password),
        otp_hash=otp_hash,
        attempts=0,
        max_attempts=5,
        expires_at=now + timedelta(minutes=10),
    )
    platform_db.add(rec)
    platform_db.commit()

    try:
        send_registration_otp_email(email, data.full_name.strip(), otp)
    except Exception as exc:
        platform_db.delete(rec)
        platform_db.commit()
        log_email_delivery(platform_db, event_type="OTP", recipient_email=email, status="FAILED", error_summary=str(getattr(exc, "detail", exc)))
        raise

    log_email_delivery(platform_db, event_type="OTP", recipient_email=email, status="SENT")
    return {"otp_sent": True, "email": email, "expires_minutes": 10}


def _issue_session_tokens(
    db: Session,
    u: User,
    role_str: str,
    context_type: str = "BUSINESS",
    business_id: int | None = None,
    membership_token_version: int | None = None,
    request: Request | None = None,
) -> tuple[str, str]:
    jti = uuid4().hex
    now = _utc_now_naive()
    expires_at = now + timedelta(days=get_settings().refresh_token_expire_days)
    db.add(
        UserSession(
            jti=jti,
            user_id=u.id,
            business_id=business_id,
            context_type=context_type,
            ip_address=request.client.host if (request and request.client) else None,
            user_agent=(request.headers.get("user-agent") or "")[:255] or None if request else None,
            expires_at=expires_at,
        )
    )
    db.commit()
    access = create_access_token(
        str(u.id),
        u.token_version,
        role_str,
        business_id=business_id,
        membership_token_version=membership_token_version,
        context_type=context_type,
        jti=jti,
    )
    refresh = create_refresh_token(
        str(u.id),
        u.token_version,
        role_str,
        business_id=business_id,
        membership_token_version=membership_token_version,
        context_type=context_type,
        jti=jti,
    )
    return access, refresh


def _issue_session_token(
    db: Session,
    u: User,
    role_str: str,
    context_type: str = "BUSINESS",
    business_id: int | None = None,
    membership_token_version: int | None = None,
    request: Request | None = None,
) -> str:
    access, _ = _issue_session_tokens(
        db=db,
        u=u,
        role_str=role_str,
        context_type=context_type,
        business_id=business_id,
        membership_token_version=membership_token_version,
        request=request,
    )
    return access


def _active_memberships_for_user(db: Session, user_id: int) -> list[tuple[BusinessMembership, Business]]:
    return (
        db.query(BusinessMembership, Business)
        .join(Business, BusinessMembership.business_id == Business.id)
        .filter(
            BusinessMembership.user_id == user_id,
            BusinessMembership.status == MembershipStatus.ACTIVE,
            Business.deleted_at.is_(None),
        )
        .order_by(BusinessMembership.id.asc())
        .all()
    )


def _auth_payload(request: Request, u: User, db: Session) -> dict:
    is_dev = bool(get_active_platform_admin(db, u.id))
    all_rows = _active_memberships_for_user(db, u.id)
    active_rows = [(m, b) for (m, b) in all_rows if b.active and b.status == BusinessStatus.ACTIVE]

    if all_rows and not active_rows and not is_dev:
        reason = all_rows[0][1].suspended_reason or "Business account is suspended or inactive. Contact support."
        raise HTTPException(403, reason)

    any_memberships_count = db.query(BusinessMembership).filter_by(user_id=u.id).count()
    if not is_dev and not active_rows and any_memberships_count > 0:
        raise HTTPException(403, "Your business access has been deactivated or removed. Contact your business administrator.")

    memberships_out = [
        {
            "business_id": b.id,
            "business_name": b.name,
            "business_status": b.status.value,
            "role": m.role.value,
        }
        for (m, b) in active_rows
    ]

    if is_dev:
        ctx = "DEVELOPER"
        role_str = "DEVELOPER"
        bid = None
        mtv = None
        needs_setup = False
    elif active_rows:
        m, b = active_rows[0]
        ctx = "BUSINESS"
        role_str = m.role.value
        bid = b.id
        mtv = m.membership_token_version
        needs_setup = False
    else:
        ctx = "BUSINESS"
        role_str = "ADMIN"
        bid = None
        mtv = None
        needs_setup = True

    token, refresh = _issue_session_tokens(
        db=db,
        u=u,
        role_str=role_str,
        context_type=ctx,
        business_id=bid,
        membership_token_version=mtv,
        request=request,
    )
    return {
        "access_token": token,
        "refresh_token": refresh,
        "token_type": "bearer",
        "role": role_str,
        "is_developer": is_dev,
        "context_type": ctx,
        "active_business_id": bid,
        "select_workspace_required": (len(active_rows) > 1 or (is_dev and len(active_rows) > 0)),
        "memberships": memberships_out,
        "needs_business_setup": needs_setup,
    }


@app.post("/api/auth/register/verify-otp")
def verify_register_otp(
    request: Request,
    data: RegisterOtpVerifyIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    email = data.email.lower().strip()
    existing = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    if existing:
        raise HTTPException(409, "Email already registered")

    now = _utc_now_naive()
    rec = (
        platform_db.query(EmailOtp)
        .filter(EmailOtp.email == email, EmailOtp.consumed_at.is_(None))
        .order_by(EmailOtp.id.desc())
        .first()
    )
    if not rec:
        raise HTTPException(400, "No active OTP verification found. Please request a new code.")
    if now > rec.expires_at:
        raise HTTPException(400, "Verification OTP has expired. Please request a new code.")
    if rec.attempts >= rec.max_attempts:
        raise HTTPException(429, "Too many incorrect OTP attempts. Please request a new code.")

    cand_hash = hashlib.sha256(data.otp.strip().encode("utf-8")).hexdigest()
    if not secrets.compare_digest(cand_hash, rec.otp_hash):
        rec.attempts += 1
        platform_db.commit()
        raise HTTPException(400, f"Incorrect verification code ({rec.max_attempts - rec.attempts} attempts left).")

    rec.consumed_at = now
    u = User(
        email=email,
        full_name=rec.full_name,
        password_hash=rec.password_hash,
        role=UserRole.ADMIN,
        active=True,
        auth_provider="email",
        email_verified=True,
        token_version=1,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    platform_db.commit()
    _sync_platform_user(platform_db, u)

    token, refresh = _issue_session_tokens(db=db, u=u, role_str="ADMIN", context_type="BUSINESS", request=request)
    return {
        "access_token": token,
        "refresh_token": refresh,
        "token_type": "bearer",
        "role": "ADMIN",
        "is_developer": False,
        "context_type": "BUSINESS",
        "needs_business_setup": True,
    }


@app.post("/api/auth/google")
def google_login(
    request: Request,
    data: GoogleLoginIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    cfg = get_platform_settings_dict(platform_db)
    if not cfg.get("google_signin_enabled", True):
        raise HTTPException(403, "Google Sign-In is currently disabled by the platform administrator.")
    info = verify_google_id_token(data.id_token)
    email = info["email"]
    client_ip = request.client.host if request.client else "unknown"
    ua = request.headers.get("user-agent")

    u = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    if u:
        if not u.active:
            record_login_event(db, email, False, user=u, ip_address=client_ip, user_agent=ua, failure_reason="Account disabled")
            raise HTTPException(403, "User account has been deactivated.")
        if not u.google_sub:
            u.google_sub = info["google_sub"]
        u.email_verified = True
        u.last_login_at = datetime.now(timezone.utc)
        db.commit()
    else:
        if not cfg.get("registration_enabled", True):
            raise HTTPException(403, "New business registrations are currently paused by the platform administrator.")
        u = User(
            email=email,
            full_name=info["full_name"],
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role=UserRole.ADMIN,
            active=True,
            auth_provider="google",
            email_verified=True,
            google_sub=info["google_sub"],
            token_version=1,
            last_login_at=datetime.now(timezone.utc),
        )
        db.add(u)
        db.commit()
        db.refresh(u)

    record_login_event(db, email, True, user=u, ip_address=client_ip, user_agent=ua)
    _sync_platform_user(platform_db, u)
    return _auth_payload(request, u, db)


@app.post("/api/auth/login")
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    email = form.username.lower().strip()
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{email}"
    now = _utc_now_naive()

    sec_state = platform_db.get(LoginSecurityState, email)
    if sec_state and sec_state.locked_until:
        if now < sec_state.locked_until:
            remaining_mins = max(1, int((sec_state.locked_until - now).total_seconds() // 60) + 1)
            raise HTTPException(
                429,
                f"Account access blocked for security after repeated failed attempts. Try again in {remaining_mins} minute(s).",
            )
        sec_state.consecutive_failures = 0
        sec_state.locked_until = None
        sec_state.alert_5_sent_at = None
        sec_state.lock_email_sent_at = None
        platform_db.commit()

    check_login_rate_limit(rate_key)
    check_db_rate_limit(platform_db, f"login_ip:{client_ip}", max_attempts=25, window_seconds=300)

    u = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None)).first()
    ua = request.headers.get("user-agent")
    if not u or not verify_password(form.password, u.password_hash):
        record_failed_login(rate_key)
        record_db_rate_failure(platform_db, f"login_ip:{client_ip}", max_attempts=25, window_seconds=300)
        record_login_event(db, email, False, user=u, ip_address=client_ip, user_agent=ua, failure_reason="Invalid credentials")

        if u and u.active:
            if not sec_state:
                sec_state = LoginSecurityState(email=email, consecutive_failures=0)
                platform_db.add(sec_state)
            sec_state.consecutive_failures += 1
            if sec_state.consecutive_failures == 5:
                sent_ok = send_failed_attempts_warning_email(u.email, 5, client_ip)
                sec_state.alert_5_sent_at = now
                log_email_delivery(platform_db, event_type="SECURITY_ALERT", recipient_email=u.email, status="SENT" if sent_ok else "FAILED", business_id=u.business_id)
            elif sec_state.consecutive_failures > 10:
                sec_state.locked_until = now + timedelta(hours=1)
                sent_ok = send_account_locked_email(u.email, sec_state.consecutive_failures, client_ip)
                sec_state.lock_email_sent_at = now
                platform_db.commit()
                log_email_delivery(platform_db, event_type="SECURITY_ALERT", recipient_email=u.email, status="SENT" if sent_ok else "FAILED", business_id=u.business_id)
                raise HTTPException(
                    429,
                    "Access blocked for 1 hour due to more than 10 failed login attempts. An alert email has been sent.",
                )
            platform_db.commit()

        raise HTTPException(401, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"})

    if not u.active:
        record_login_event(db, email, False, user=u, ip_address=client_ip, user_agent=ua, failure_reason="Account disabled")
        raise HTTPException(403, "User account has been deactivated or deleted.")

    clear_failed_logins(rate_key)
    clear_db_rate_limit(platform_db, f"login_ip:{client_ip}")
    if sec_state:
        sec_state.consecutive_failures = 0
        sec_state.locked_until = None
        sec_state.alert_5_sent_at = None
        sec_state.lock_email_sent_at = None
        platform_db.commit()

    u.last_login_at = datetime.now(timezone.utc)
    db.commit()
    record_login_event(db, email, True, user=u, ip_address=client_ip, user_agent=ua)
    _sync_platform_user(platform_db, u)
    return _auth_payload(request, u, db)


def _issue_and_send_reset_link(request: Request, u: User, platform_db: Session) -> dict:
    raw_token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = _utc_now_naive()
    rec = PasswordResetToken(
        user_id=u.id,
        email=u.email,
        token_hash=token_hash,
        expires_at=now + timedelta(minutes=30),
    )
    platform_db.add(rec)
    platform_db.commit()

    origin = _resolve_frontend_origin(request)
    reset_url = f"{origin}/reset-password?token={raw_token}"
    try:
        send_password_reset_email(u.email, reset_url)
    except Exception as exc:
        platform_db.delete(rec)
        platform_db.commit()
        log_email_delivery(platform_db, event_type="PASSWORD_RESET", recipient_email=u.email, status="FAILED", business_id=u.business_id, error_summary=str(getattr(exc, "detail", exc)))
        raise
    log_email_delivery(platform_db, event_type="PASSWORD_RESET", recipient_email=u.email, status="SENT", business_id=u.business_id)
    return {"sent": True, "email": u.email, "expires_minutes": 30}


@app.post("/api/auth/password-reset/request")
def request_password_reset(
    request: Request,
    data: PasswordResetRequestIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    email = data.email.lower().strip()
    u = db.query(User).filter(func.lower(User.email) == email, User.deleted_at.is_(None), User.active.is_(True)).first()
    if not u:
        raise HTTPException(404, "No registered account found with that email address.")
    return _issue_and_send_reset_link(request, u, platform_db)


@app.post("/api/settings/security/request-password-reset")
def request_security_password_reset(
    request: Request,
    user: User = Depends(current_user),
    platform_db: Session = Depends(get_platform_db),
):
    return _issue_and_send_reset_link(request, user, platform_db)


@app.get("/api/auth/password-reset/validate")
def validate_password_reset_token(token: str = Query(..., min_length=10), platform_db: Session = Depends(get_platform_db)):
    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    rec = platform_db.query(PasswordResetToken).filter_by(token_hash=token_hash).first()
    now = _utc_now_naive()
    if not rec or rec.used_at is not None or now > rec.expires_at:
        raise HTTPException(400, "This password reset link is invalid or has expired (links expire after 30 minutes).")
    return {"valid": True, "email": rec.email}


@app.post("/api/auth/password-reset/confirm")
def confirm_password_reset(
    data: PasswordResetConfirmIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    token_hash = hashlib.sha256(data.token.strip().encode("utf-8")).hexdigest()
    rec = platform_db.query(PasswordResetToken).filter_by(token_hash=token_hash).first()
    now = _utc_now_naive()
    if not rec or rec.used_at is not None or now > rec.expires_at:
        raise HTTPException(400, "This password reset link is invalid or has expired.")

    u = db.get(User, rec.user_id)
    if not u or not u.active or u.deleted_at is not None:
        raise HTTPException(404, "Account is no longer active.")

    u.password_hash = hash_password(data.new_password)
    u.auth_provider = "email" if u.auth_provider != "google" else "google"
    u.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == u.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})
    rec.used_at = now

    sec_state = platform_db.get(LoginSecurityState, u.email.lower())
    if sec_state:
        sec_state.consecutive_failures = 0
        sec_state.locked_until = None
        sec_state.alert_5_sent_at = None
        sec_state.lock_email_sent_at = None

    biz_id = u.business_id or (u.business.id if u.business else None)
    if biz_id:
        log_audit(db, biz_id, u, "PASSWORD_RESET_COMPLETED", "USER", u.id, "Password updated via verified email reset link")
    db.commit()
    platform_db.commit()
    return {"reset": True}


@app.post("/api/auth/delete-account")
def delete_own_account(
    data: DeleteAccountIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    if data.confirmation_text.strip().upper() != "DELETE MY ACCOUNT":
        raise HTTPException(422, 'Please type "DELETE MY ACCOUNT" exactly to confirm.')
    if user.auth_provider == "google":
        if not data.confirm_email or data.confirm_email.strip().lower() != user.email.lower():
            raise HTTPException(422, "Please confirm your registered Google email address.")
    else:
        if not data.password or not verify_password(data.password, user.password_hash):
            raise HTTPException(400, "Incorrect password confirmation.")

    now = _utc_now_naive()
    orig_email = user.email
    owned_businesses = (
        db.query(Business)
        .filter(Business.owner_id == user.id, Business.deleted_at.is_(None))
        .all()
    )
    for b in owned_businesses:
        try:
            export_business_backup(db, b, label="Pre-Account-Deletion Archive", user_id=user.id, persist_record=True)
        except Exception:
            pass
        b.active = False
        b.status = BusinessStatus.ARCHIVED
        b.deleted_at = now
        db.query(UserSession).filter(UserSession.business_id == b.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})
        log_audit(db, b.id, user, "ACCOUNT_DELETED", "USER", user.id, f"Account {orig_email} deleted by owner")
        _sync_platform_business(platform_db, b, orig_email)

    memberships = db.query(BusinessMembership).filter_by(user_id=user.id).all()
    for m in memberships:
        if m.status != MembershipStatus.REVOKED:
            m.status = MembershipStatus.REVOKED
            m.deactivated_at = now
        m.membership_token_version += 1
    pa = db.get(PlatformAdmin, user.id)
    if pa:
        pa.is_active = False

    user.active = False
    user.deleted_at = now
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})
    user.email = f"{orig_email}.deleted.{user.id}.{int(now.timestamp())}"
    db.commit()
    _sync_platform_user(platform_db, user)
    return {"deleted": True}


@app.post("/api/auth/logout")
def logout_current_session(
    user: User = Depends(current_user),
    claims: dict = Depends(current_token_claims),
    db: Session = Depends(get_db),
):
    now = _utc_now_naive()
    jti = claims.get("jti")
    if jti:
        sess = db.get(UserSession, jti)
        if sess and sess.user_id == user.id and sess.revoked_at is None:
            sess.revoked_at = now
            db.commit()
    return {"logged_out": True}


@app.post("/api/auth/logout-all")
def logout_all_sessions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    now = _utc_now_naive()
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})
    biz_id = user.business_id or (user.business.id if user.business else None)
    if biz_id:
        log_audit(db, biz_id, user, "LOGOUT_ALL_DEVICES", "USER", user.id, "Revoked all active sessions")
    db.commit()
    return {"logged_out_all": True}


@app.post("/api/auth/refresh")
def refresh_session_token(
    data: RefreshTokenIn,
    db: Session = Depends(get_db),
):
    claims = decode_refresh_token(data.refresh_token)
    try:
        user_id = int(claims["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    user = db.get(User, user_id)
    if not user or not user.active or user.deleted_at is not None:
        raise HTTPException(status_code=401, detail="Account is inactive or invalid")

    tv = claims.get("tv")
    if tv is not None and int(tv) != int(user.token_version):
        raise HTTPException(status_code=401, detail="Session invalidated. Please sign in again.")

    jti = claims.get("jti")
    now = _utc_now_naive()
    sess = db.get(UserSession, jti) if jti else None
    if not sess or sess.user_id != user.id or sess.revoked_at is not None or now > sess.expires_at:
        raise HTTPException(status_code=401, detail="Session expired or revoked. Please sign in again.")

    ctx_type = claims.get("ctx") or sess.context_type or "BUSINESS"
    bid = claims.get("bid") if claims.get("bid") is not None else sess.business_id
    mtv = claims.get("mtv")

    if ctx_type == "DEVELOPER":
        if not get_active_platform_admin(db, user.id):
            raise HTTPException(status_code=401, detail="Developer privileges are no longer active")
        role_str = "DEVELOPER"
        bid = None
        mtv = None
    elif bid is not None:
        membership = db.query(BusinessMembership).filter_by(user_id=user.id, business_id=int(bid)).first()
        if not membership or membership.status != MembershipStatus.ACTIVE:
            raise HTTPException(status_code=401, detail="Business membership is no longer active")
        if mtv is not None and int(mtv) != int(membership.membership_token_version):
            raise HTTPException(status_code=401, detail="Business membership session was revoked")
        b = db.get(Business, int(bid))
        if not b or b.deleted_at is not None or not b.active or b.status != BusinessStatus.ACTIVE:
            raise HTTPException(status_code=401, detail="Business account is suspended or inactive")
        role_str = membership.role.value
        mtv = membership.membership_token_version
    else:
        role_str = user.role.value
        mtv = None

    sess.last_seen_at = now
    sess.expires_at = now + timedelta(days=get_settings().refresh_token_expire_days)
    db.commit()

    new_access = create_access_token(
        str(user.id),
        user.token_version,
        role_str,
        business_id=int(bid) if bid is not None else None,
        membership_token_version=int(mtv) if mtv is not None else None,
        context_type=ctx_type,
        jti=sess.jti,
    )
    new_refresh = create_refresh_token(
        str(user.id),
        user.token_version,
        role_str,
        business_id=int(bid) if bid is not None else None,
        membership_token_version=int(mtv) if mtv is not None else None,
        context_type=ctx_type,
        jti=sess.jti,
    )
    return {
        "access_token": new_access,
        "refresh_token": new_refresh,
        "token_type": "bearer",
        "role": role_str,
        "context_type": ctx_type,
        "active_business_id": int(bid) if bid is not None else None,
    }


@app.post("/api/auth/switch-context")
def switch_workspace_context(
    request: Request,
    data: SwitchContextIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if data.context_type == "DEVELOPER":
        if not get_active_platform_admin(db, user.id):
            raise HTTPException(403, "Developer privileges require an active PlatformAdmin grant")
        token, refresh = _issue_session_tokens(db=db, u=user, role_str="DEVELOPER", context_type="DEVELOPER", request=request)
        return {"access_token": token, "refresh_token": refresh, "token_type": "bearer", "context_type": "DEVELOPER", "role": "DEVELOPER", "business_id": None}

    if data.business_id is None:
        raise HTTPException(422, "business_id is required when switching to BUSINESS context")
    membership = db.query(BusinessMembership).filter_by(user_id=user.id, business_id=data.business_id).first()
    if not membership or membership.status != MembershipStatus.ACTIVE:
        raise HTTPException(403, "No active membership for the selected business")
    b = db.get(Business, data.business_id)
    if not b or b.deleted_at is not None or not b.active or b.status != BusinessStatus.ACTIVE:
        raise HTTPException(403, "Selected business account is suspended or inactive")

    token, refresh = _issue_session_tokens(
        db=db,
        u=user,
        role_str=membership.role.value,
        context_type="BUSINESS",
        business_id=b.id,
        membership_token_version=membership.membership_token_version,
        request=request,
    )
    return {
        "access_token": token,
        "refresh_token": refresh,
        "token_type": "bearer",
        "context_type": "BUSINESS",
        "role": membership.role.value,
        "business_id": b.id,
        "business_name": b.name,
    }


@app.get("/api/auth/me")
def auth_me(
    user: User = Depends(current_user),
    claims: dict = Depends(current_token_claims),
    db: Session = Depends(get_db),
):
    is_dev = bool(get_active_platform_admin(db, user.id))
    ctx_type = claims.get("ctx") or ("DEVELOPER" if is_dev else "BUSINESS")
    bid = claims.get("bid")
    all_rows = _active_memberships_for_user(db, user.id)
    active_rows = [(m, b) for (m, b) in all_rows if b.active and b.status == BusinessStatus.ACTIVE]

    active_membership = None
    active_biz = None
    if ctx_type == "BUSINESS":
        if bid is not None:
            pair = next(((m, b) for (m, b) in active_rows if b.id == int(bid)), None)
            if pair:
                active_membership, active_biz = pair
        elif len(active_rows) == 1:
            active_membership, active_biz = active_rows[0]

    role_out = (
        "DEVELOPER"
        if (ctx_type == "DEVELOPER" and is_dev)
        else (active_membership.role.value if active_membership else user.role.value)
    )
    perms_out = sorted(resolve_permissions(active_membership)) if active_membership else []
    theme_mode = active_biz.settings.theme_mode if (active_biz and active_biz.settings) else "light"
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": role_out,
        "is_developer": is_dev,
        "context_type": ctx_type,
        "active_business_id": active_biz.id if active_biz else None,
        "active": user.active,
        "business_id": active_biz.id if active_biz else user.business_id,
        "permissions": perms_out,
        "memberships": [
            {"business_id": b.id, "business_name": b.name, "role": m.role.value}
            for (m, b) in active_rows
        ],
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "theme_mode": theme_mode,
    }


@app.post("/api/auth/change-password", response_model=TokenOut)
def change_password(
    request: Request,
    data: ChangePasswordIn,
    user: User = Depends(current_user),
    claims: dict = Depends(current_token_claims),
    db: Session = Depends(get_db),
):
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    now = _utc_now_naive()
    user.password_hash = hash_password(data.new_password)
    user.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})

    ctx_type = claims.get("ctx") or "BUSINESS"
    bid = claims.get("bid")
    mtv = claims.get("mtv")
    role_str = user.role.value
    if ctx_type == "DEVELOPER" and get_active_platform_admin(db, user.id):
        role_str = "DEVELOPER"
        bid = None
        mtv = None
    elif bid is not None:
        m = db.query(BusinessMembership).filter_by(user_id=user.id, business_id=int(bid), status=MembershipStatus.ACTIVE).first()
        if m:
            role_str = m.role.value
            mtv = m.membership_token_version
            log_audit(db, m.business_id, user, "PASSWORD_CHANGED", "USER", user.id, "Password updated by user")
    db.commit()
    token, refresh = _issue_session_tokens(
        db=db,
        u=user,
        role_str=role_str,
        context_type=ctx_type,
        business_id=int(bid) if bid is not None else None,
        membership_token_version=int(mtv) if mtv is not None else None,
        request=request,
    )
    return TokenOut(access_token=token, refresh_token=refresh)


@app.post("/api/business")
def create_business(
    request: Request,
    data: BusinessIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    is_dev = bool(get_active_platform_admin(db, user.id))
    has_existing_biz = bool(
        db.query(BusinessMembership).filter_by(user_id=user.id).first()
        or db.query(Business).filter_by(owner_id=user.id).first()
    )
    if has_existing_biz and not is_dev:
        raise HTTPException(409, "Business or membership already exists for this account")
    b = Business(
        owner_id=user.id,
        status=BusinessStatus.ACTIVE,
        **data.model_dump(
            exclude={
                "bank_name",
                "account_number",
                "ifsc_code",
                "branch",
                "invoice_prefix",
                "starting_invoice_number",
                "invoice_type",
                "terms",
                "default_place_of_supply",
            }
        ),
    )
    db.add(b)
    db.flush()
    if not user.business_id:
        user.business_id = b.id
    if not is_dev:
        user.role = UserRole.ADMIN
    db.add(
        BusinessMembership(
            business_id=b.id,
            user_id=user.id,
            role=MembershipRole.ADMIN,
            status=MembershipStatus.ACTIVE,
            membership_token_version=1,
            permission_profile="FIXED_V1",
        )
    )
    seed_permissions(db)
    free_plan = db.query(SubscriptionPlan).filter_by(code="FREE_LEGACY").first()
    if not free_plan:
        free_plan = SubscriptionPlan(
            code="FREE_LEGACY",
            name="Founder / Free Legacy",
            features_json='{"backups": true, "reports": true}',
            active=True,
        )
        db.add(free_plan)
        db.flush()
    db.add(
        BusinessSubscription(
            business_id=b.id,
            plan_id=free_plan.id,
            status=SubscriptionStatus.LEGACY_EXEMPT,
        )
    )
    fy = date_to_fy_short(date.today())
    prefix = (data.invoice_prefix or "GST").strip().upper()
    db.add(
        BusinessSettings(
            business_id=b.id,
            bank_name=data.bank_name,
            account_number=data.account_number,
            ifsc_code=data.ifsc_code,
            branch=data.branch,
            invoice_prefix=prefix,
            next_invoice_number=data.starting_invoice_number,
            invoice_type=data.invoice_type,
            terms=data.terms,
            default_place_of_supply=data.default_place_of_supply,
            voucher_prefix=prefix,
            active_financial_year=fy,
            voucher_padding=0,
        )
    )
    db.commit()
    db.refresh(b)
    _sync_platform_user(platform_db, user)
    _sync_platform_business(platform_db, b, user.email)
    scoped_token, scoped_refresh = _issue_session_tokens(
        db=db,
        u=user,
        role_str="ADMIN",
        context_type="BUSINESS",
        business_id=b.id,
        membership_token_version=1,
        request=request,
    )
    return {"id": b.id, "name": b.name, "access_token": scoped_token, "refresh_token": scoped_refresh}


@app.get("/api/business")
def get_business(ctx: TenantContext = Depends(current_business_context)):
    b = ctx.business
    user = ctx.user
    s = b.settings
    role_out = ctx.membership.role.value if ctx.membership else ("DEVELOPER_SUPPORT" if ctx.is_support_mode else user.role.value)
    return {
        "id": b.id,
        "name": b.name,
        "gstin": b.gstin,
        "address": b.address,
        "state": b.state,
        "state_code": b.state_code,
        "phone": b.phone,
        "email": b.email,
        "status": b.status.value,
        "support_mode": ctx.is_support_mode,
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": role_out,
        },
        "settings": {
            "bank_name": s.bank_name if s else None,
            "account_number": s.account_number if s else None,
            "ifsc_code": s.ifsc_code if s else None,
            "branch": s.branch if s else None,
            "voucher_prefix": s.voucher_prefix if s else "GST",
            "active_financial_year": s.active_financial_year if s else date_to_fy_short(date.today()),
            "next_invoice_number": s.next_invoice_number if s else 1,
            "voucher_padding": s.voucher_padding if s else 0,
        },
    }


def _assert_user_manage_allowed(
    db: Session,
    actor_ctx: TenantContext,
    target: User,
    target_membership: BusinessMembership | None,
    new_role: UserRole | None = None,
    new_active: bool | None = None,
) -> None:
    actor = actor_ctx.user
    is_target_dev = bool(get_active_platform_admin(db, target.id))
    target_role = target_membership.role.value if target_membership else target.role.value
    actor_role = actor_ctx.membership.role.value if actor_ctx.membership else actor.role.value

    if is_target_dev:
        if new_role is not None and new_role != UserRole.DEVELOPER:
            raise HTTPException(403, "Cannot change the Developer role")
        if new_active is False and actor.id != target.id:
            raise HTTPException(403, "Only the Developer can manage the Developer account")
        if actor.id != target.id:
            raise HTTPException(403, "Only the Developer can manage the Developer account")
    if new_role == UserRole.DEVELOPER:
        raise HTTPException(403, "Cannot promote a user to Developer")
    if actor_role == "ADMIN":
        if target_role == "ADMIN" and target.id != actor.id:
            raise HTTPException(403, "Admin cannot modify another Business Owner")
        if new_role == UserRole.ADMIN and target_role != "ADMIN":
            raise HTTPException(403, "Cannot assign Admin role through team management")


@app.get("/api/developer/overview")
def developer_overview(
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return get_platform_overview(db, platform_db)


@app.get("/api/developer/businesses")
def developer_list_businesses(
    search: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
):
    return list_businesses_paginated(db, search=search, status_filter=status, page=page, page_size=page_size)


@app.get("/api/developer/businesses/{business_id}")
def developer_business_detail(
    business_id: int,
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
):
    return get_business_metadata(db, business_id)


@app.get("/api/developer/users")
def developer_list_users(
    search: str | None = None,
    role: str | None = None,
    active: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
):
    return list_users_paginated(db, search=search, role_filter=role, active_filter=active, page=page, page_size=page_size)


@app.post("/api/developer/users/{user_id}/platform-admin")
def developer_manage_platform_admin(
    user_id: int,
    data: PlatformAdminGrantIn,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return set_platform_admin_access(
        db=db,
        platform_db=platform_db,
        actor=actor,
        target_user_id=user_id,
        grant=data.grant,
        notes=data.notes,
        ip_address=request.client.host if request.client else None,
    )


@app.get("/api/developer/subscriptions")
def developer_list_subscriptions(
    search: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
):
    return list_subscriptions_view(db, search=search, status_filter=status, page=page, page_size=page_size)


@app.post("/api/developer/subscription-plans")
def developer_upsert_plan(
    data: SubscriptionPlanIn,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return upsert_subscription_plan(
        db=db,
        platform_db=platform_db,
        actor=actor,
        data=data.model_dump(),
        ip_address=request.client.host if request.client else None,
    )


@app.put("/api/developer/businesses/{business_id}/subscription")
def developer_update_subscription(
    business_id: int,
    data: BusinessSubscriptionUpdateIn,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return update_business_subscription(
        db=db,
        platform_db=platform_db,
        actor=actor,
        business_id=business_id,
        data=data.model_dump(),
        ip_address=request.client.host if request.client else None,
    )


@app.post("/api/developer/businesses/{business_id}/subscription/transition")
def developer_transition_subscription(
    business_id: int,
    data: SubscriptionTransitionIn,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return transition_business_subscription(
        db=db,
        platform_db=platform_db,
        actor=actor,
        business_id=business_id,
        action=data.action,
        plan_code=data.plan_code,
        billing_cycle=data.billing_cycle,
        trial_days=data.trial_days,
        period_days=data.period_days,
        grace_days=data.grace_days,
        notes=data.notes,
        payment_reference=data.payment_reference,
        ip_address=request.client.host if request.client else None,
    )


@app.post("/api/developer/subscriptions/process-lifecycle")
def developer_process_subscriptions_lifecycle(
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return process_all_subscriptions_lifecycle(db, platform_db, actor)


@app.post("/api/developer/subscription-requests/{request_id}/review")
def developer_review_subscription_request(
    request_id: int,
    data: SubscriptionPaymentReviewIn,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return review_plan_payment_request(
        db=db,
        platform_db=platform_db,
        actor=actor,
        request_id=request_id,
        decision=data.decision,
        review_notes=data.review_notes,
        ip_address=request.client.host if request.client else None,
    )


@app.get("/api/developer/businesses/{business_id}/usage")
def developer_business_usage(
    business_id: int,
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    b = db.get(Business, business_id)
    if not b:
        raise HTTPException(404, "Business not found")
    return build_subscription_overview(db, platform_db, b)


@app.get("/api/developer/jobs")
def developer_list_jobs(
    job_key: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return list_jobs_and_history(platform_db, job_key=job_key, page=page, page_size=page_size)


@app.post("/api/developer/jobs/{job_key}/run")
def developer_run_job(
    job_key: str,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return execute_job(
        db=db,
        platform_db=platform_db,
        job_key=job_key,
        trigger_source="MANUAL",
        actor=actor,
        ip_address=request.client.host if request.client else None,
    )


@app.post("/api/developer/jobs/{job_key}/retry")
def developer_retry_job(
    job_key: str,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return retry_failed_job(
        db=db,
        platform_db=platform_db,
        job_key=job_key,
        actor=actor,
        ip_address=request.client.host if request.client else None,
    )


@app.post("/api/developer/jobs/{job_key}/pause")
def developer_pause_job(
    job_key: str,
    request: Request,
    actor: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return set_job_paused(platform_db, job_key, True, actor, ip_address=request.client.host if request.client else None)


@app.post("/api/developer/jobs/{job_key}/resume")
def developer_resume_job(
    job_key: str,
    request: Request,
    actor: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return set_job_paused(platform_db, job_key, False, actor, ip_address=request.client.host if request.client else None)


@app.put("/api/developer/jobs/{job_key}/schedule")
def developer_update_job_schedule(
    job_key: str,
    data: BackgroundJobScheduleUpdateIn,
    request: Request,
    actor: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return update_job_schedule(
        platform_db,
        job_key,
        data.model_dump(exclude_none=True),
        actor,
        ip_address=request.client.host if request.client else None,
    )


@app.post("/api/developer/notifications/outbox/{outbox_id}/retry")
def developer_retry_outbox_item(
    outbox_id: int,
    request: Request,
    actor: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return retry_outbox_item(platform_db, outbox_id, actor, ip_address=request.client.host if request.client else None)


@app.api_route("/api/cron/run", methods=["GET", "POST"])
def cron_run_jobs(
    request: Request,
    job_key: str | None = None,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    dispatcher = VercelCronDispatcher()
    dispatcher.verify_request(request.headers.get("authorization"))
    return dispatcher.dispatch(db, platform_db, job_key=job_key)


@app.get("/api/developer/system-health")
def developer_system_health(
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return get_system_health(db, platform_db)


@app.get("/api/developer/email-logs")
def developer_email_logs(
    search: str | None = None,
    event_type: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return list_email_logs_paginated(
        platform_db,
        search=search,
        event_type=event_type,
        status_filter=status,
        page=page,
        page_size=page_size,
    )


@app.get("/api/developer/audit-logs")
def developer_audit_logs(
    search: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    business_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return list_platform_audit_logs_paginated(
        db=db,
        platform_db=platform_db,
        search=search,
        action=action,
        entity_type=entity_type,
        business_id=business_id,
        page=page,
        page_size=page_size,
    )


@app.get("/api/developer/support-sessions")
def developer_list_support_sessions(
    active_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
):
    return list_support_sessions_paginated(db, active_only=active_only, page=page, page_size=page_size)


@app.get("/api/developer/backups")
def developer_backup_status(
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
):
    return list_backup_status_paginated(db, search=search, page=page, page_size=page_size)


@app.get("/api/developer/settings")
def developer_get_settings(
    _: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return get_platform_settings_dict(platform_db)


@app.put("/api/developer/settings")
def developer_save_settings(
    data: PlatformSettingsIn,
    request: Request,
    actor: User = Depends(current_developer),
    platform_db: Session = Depends(get_platform_db),
):
    return update_platform_settings(
        platform_db=platform_db,
        actor=actor,
        updates=data.model_dump(exclude_none=True),
        ip_address=request.client.host if request.client else None,
    )


@app.get("/api/developer/accounts")
def developer_list_all_accounts(
    _: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    businesses = db.query(Business).order_by(Business.id.desc()).all()
    inv_counts = dict(db.query(Invoice.business_id, func.count(Invoice.id)).group_by(Invoice.business_id).all())
    cust_counts = dict(db.query(Customer.business_id, func.count(Customer.id)).group_by(Customer.business_id).all())
    prod_counts = dict(db.query(Product.business_id, func.count(Product.id)).group_by(Product.business_id).all())
    users = db.query(User).order_by(User.id.desc()).all()
    pa_ids = {pa.user_id for pa in db.query(PlatformAdmin).filter_by(is_active=True).all()}
    feedback = platform_db.query(FeedbackEntry).order_by(FeedbackEntry.id.desc()).limit(50).all()
    audit_logs = platform_db.query(PlatformAuditLog).order_by(PlatformAuditLog.id.desc()).limit(50).all()
    return {
        "businesses": [
            {
                "id": b.id,
                "name": b.name,
                "gstin": b.gstin,
                "state": b.state,
                "business_type": b.business_type,
                "status": b.status.value,
                "suspended_reason": b.suspended_reason,
                "active": b.active,
                "deleted_at": b.deleted_at.isoformat() if b.deleted_at else None,
                "owner_id": b.owner_id,
                "owner_email": next((u.email for u in users if u.id == b.owner_id), "-"),
                "invoice_count": int(inv_counts.get(b.id, 0)),
                "customer_count": int(cust_counts.get(b.id, 0)),
                "product_count": int(prod_counts.get(b.id, 0)),
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }
            for b in businesses
        ],
        "users": [
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "role": "DEVELOPER" if u.id in pa_ids else u.role.value,
                "is_developer": u.id in pa_ids,
                "business_id": u.business_id,
                "auth_provider": u.auth_provider,
                "active": u.active,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ],
        "feedback": [
            {
                "id": f.id,
                "business_name": f.business_name,
                "user_email": f.user_email,
                "category": f.category,
                "rating": f.rating,
                "subject": f.subject,
                "message": f.message,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in feedback
        ],
        "platform_audit_logs": [
            {
                "id": a.id,
                "actor_user_id": a.actor_user_id,
                "target_business_id": a.target_business_id,
                "action": a.action,
                "entity_type": a.entity_type,
                "details": a.details,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in audit_logs
        ],
    }


@app.post("/api/developer/users/{user_id}/toggle-active")
def developer_toggle_user_active(
    user_id: int,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.id == actor.id:
        raise HTTPException(400, "Cannot deactivate your own Developer account")
    if get_active_platform_admin(db, target.id):
        raise HTTPException(400, "Revoke Developer privilege before disabling this user")
    target.active = not target.active
    target.token_version += 1
    if not target.active:
        now = _utc_now_naive()
        db.query(UserSession).filter(UserSession.user_id == target.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})
    db.commit()
    _sync_platform_user(platform_db, target)
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="PLATFORM_USER_STATUS_CHANGED",
        entity_type="USER",
        entity_id=target.id,
        details=f"Toggled user {target.email} active={target.active}",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return {"id": target.id, "active": target.active}


@app.post("/api/developer/businesses/{business_id}/status")
def developer_update_business_status(
    business_id: int,
    data: BusinessStatusUpdateIn,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    b = db.get(Business, business_id)
    if not b:
        raise HTTPException(404, "Business not found")
    next_status = BusinessStatus(data.status)
    prev_status = b.status.value
    now = _utc_now_naive()
    b.status = next_status
    b.active = next_status == BusinessStatus.ACTIVE
    if next_status == BusinessStatus.SUSPENDED:
        b.suspended_reason = (data.reason or "Suspended by platform administrator").strip()
        b.suspended_at = now
        db.query(UserSession).filter(UserSession.business_id == b.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})
    elif next_status == BusinessStatus.ACTIVE:
        b.suspended_reason = None
        b.suspended_at = None
        b.deleted_at = None
    elif next_status == BusinessStatus.ARCHIVED:
        b.deleted_at = now
        db.query(UserSession).filter(UserSession.business_id == b.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})

    owner = db.get(User, b.owner_id)
    db.commit()
    _sync_platform_business(platform_db, b, owner.email if owner else "")
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="BUSINESS_STATUS_CHANGED",
        entity_type="BUSINESS",
        entity_id=b.id,
        target_business_id=b.id,
        details=f"Changed {b.name} status {prev_status} -> {next_status.value}",
        before_values={"status": prev_status},
        after_values={"status": next_status.value, "reason": b.suspended_reason},
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return {"id": b.id, "status": b.status.value, "active": b.active}


@app.post("/api/developer/support-sessions")
def create_support_session(
    data: SupportSessionCreateIn,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    b = db.get(Business, data.business_id)
    if not b:
        raise HTTPException(404, "Business not found")
    now = _utc_now_naive()
    expires = now + timedelta(minutes=data.duration_minutes)
    sess = SupportAccessSession(
        developer_user_id=actor.id,
        business_id=b.id,
        reason=data.reason.strip(),
        expires_at=expires,
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="SUPPORT_ACCESS_GRANTED",
        entity_type="SUPPORT_SESSION",
        entity_id=sess.id,
        target_business_id=b.id,
        details=f"Granted {data.duration_minutes}m read-only support access: {sess.reason}",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return {
        "id": sess.id,
        "business_id": sess.business_id,
        "expires_at": sess.expires_at.isoformat(),
        "read_only": True,
    }


@app.post("/api/developer/support-sessions/{session_id}/revoke")
def revoke_support_session(
    session_id: int,
    request: Request,
    actor: User = Depends(current_developer),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    sess = db.get(SupportAccessSession, session_id)
    if not sess:
        raise HTTPException(404, "Support session not found")
    sess.revoked_at = _utc_now_naive()
    db.commit()
    log_platform_audit(
        platform_db,
        actor_user_id=actor.id,
        actor_role="DEVELOPER",
        action="SUPPORT_ACCESS_REVOKED",
        entity_type="SUPPORT_SESSION",
        entity_id=sess.id,
        target_business_id=sess.business_id,
        details="Revoked support access session early",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return {"revoked": True, "id": sess.id}


@app.get("/api/users", response_model=list[UserOut])
def list_users(
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    member_rows = (
        db.query(BusinessMembership, User)
        .join(User, BusinessMembership.user_id == User.id)
        .filter(BusinessMembership.business_id == b.id)
        .order_by(User.id.asc())
        .all()
    )
    if member_rows:
        out = []
        for m, u in member_rows:
            out.append(
                {
                    "id": u.id,
                    "email": u.email,
                    "full_name": u.full_name,
                    "role": UserRole(m.role.value),
                    "active": (m.status == MembershipStatus.ACTIVE and u.active),
                    "business_id": b.id,
                    "created_at": u.created_at,
                    "last_login_at": u.last_login_at,
                }
            )
        return out
    return (
        db.query(User)
        .filter(or_(User.business_id == b.id, User.id == b.owner_id))
        .order_by(User.id.asc())
        .all()
    )


@app.post("/api/users", response_model=UserOut)
def create_user(
    data: UserCreateIn,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    if data.role == UserRole.DEVELOPER:
        raise HTTPException(403, "Cannot create another Developer account")
    if ctx.membership and ctx.membership.role == MembershipRole.ADMIN and data.role != UserRole.ACCOUNTANT:
        raise HTTPException(403, "Business Owner (Admin) can only create Accountant (Manager) accounts")
    enforce_entitlement(db, platform_db, b, "users", increment=1)
    email = data.email.strip().lower()
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(409, "Email already registered")
    u = User(
        email=email,
        full_name=data.full_name.strip(),
        password_hash=hash_password(data.password),
        business_id=b.id,
        role=data.role,
        active=True,
        auth_provider="email",
        email_verified=True,
        token_version=1,
        created_by=actor.id,
    )
    db.add(u)
    db.flush()
    db.add(
        BusinessMembership(
            business_id=b.id,
            user_id=u.id,
            role=MembershipRole(data.role.value),
            status=MembershipStatus.ACTIVE,
            membership_token_version=1,
            permission_profile="FIXED_V1",
            invited_by_user_id=actor.id,
        )
    )
    log_audit(db, b.id, actor, "USER_CREATED", "USER", u.id, f"Created user {u.email} with role {u.role.value}", new_values={"email": u.email, "role": u.role.value})
    db.commit()
    db.refresh(u)
    _sync_platform_user(platform_db, u)
    return u


@app.put("/api/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdateIn,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    membership = db.query(BusinessMembership).filter_by(business_id=b.id, user_id=user_id).first()
    target = db.get(User, user_id)
    if not target or (not membership and target.business_id != b.id and b.owner_id != target.id):
        raise HTTPException(404, "User not found")
    if target.id == actor.id and data.active is False:
        raise HTTPException(400, "Cannot deactivate your own account")
    _assert_user_manage_allowed(db, ctx, target, membership, new_role=data.role, new_active=data.active)

    now = _utc_now_naive()
    invalidate_membership = False
    if data.full_name is not None:
        target.full_name = data.full_name.strip()
    if data.role is not None:
        if data.role == UserRole.DEVELOPER:
            raise HTTPException(403, "Cannot assign Developer role")
        if membership and membership.role.value != data.role.value:
            membership.role = MembershipRole(data.role.value)
            invalidate_membership = True
        other_memberships = (
            db.query(BusinessMembership)
            .filter(BusinessMembership.user_id == target.id, BusinessMembership.business_id != b.id)
            .count()
        )
        if other_memberships == 0:
            target.role = data.role
    if data.active is not None:
        next_status = MembershipStatus.ACTIVE if data.active else MembershipStatus.DEACTIVATED
        if membership and membership.status != next_status:
            if data.active:
                enforce_entitlement(db, platform_db, b, "users", increment=1)
            membership.status = next_status
            membership.deactivated_at = None if data.active else now
            invalidate_membership = True

    if invalidate_membership:
        if membership:
            membership.membership_token_version += 1
        db.query(UserSession).filter(
            UserSession.user_id == target.id,
            UserSession.business_id == b.id,
            UserSession.revoked_at.is_(None),
        ).update({"revoked_at": now})

    log_audit(
        db,
        b.id,
        actor,
        "USER_UPDATED",
        "USER",
        target.id,
        f"Updated membership for {target.email}",
        new_values={"role": membership.role.value if membership else target.role.value, "active": membership.status == MembershipStatus.ACTIVE if membership else target.active},
    )
    db.commit()
    db.refresh(target)
    _sync_platform_user(platform_db, target)
    return {
        "id": target.id,
        "email": target.email,
        "full_name": target.full_name,
        "role": UserRole(membership.role.value) if membership else target.role,
        "active": (membership.status == MembershipStatus.ACTIVE and target.active) if membership else target.active,
        "business_id": b.id,
        "created_at": target.created_at,
        "last_login_at": target.last_login_at,
    }


@app.post("/api/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    data: UserResetPasswordIn,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    membership = db.query(BusinessMembership).filter_by(business_id=b.id, user_id=user_id).first()
    target = db.get(User, user_id)
    if not target or (not membership and target.business_id != b.id and b.owner_id != target.id):
        raise HTTPException(404, "User not found")
    _assert_user_manage_allowed(db, ctx, target, membership)
    other_memberships = (
        db.query(BusinessMembership)
        .filter(BusinessMembership.user_id == target.id, BusinessMembership.business_id != b.id)
        .count()
    )
    if other_memberships > 0 or get_active_platform_admin(db, target.id):
        raise HTTPException(
            403,
            "Cannot reset password directly for a user belonging to multiple businesses or platform administration.",
        )
    now = _utc_now_naive()
    target.password_hash = hash_password(data.new_password)
    target.token_version += 1
    db.query(UserSession).filter(UserSession.user_id == target.id, UserSession.revoked_at.is_(None)).update({"revoked_at": now})
    log_audit(db, b.id, actor, "USER_PASSWORD_RESET", "USER", target.id, f"Reset password for {target.email}")
    db.commit()
    return {"updated": True, "id": target.id}


@app.get("/api/team/invitations")
def team_list_invitations(
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
):
    return list_invitations(db, ctx.business.id)


@app.post("/api/team/invitations")
def team_create_invitation(
    data: InvitationCreateIn,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    client_ip = request.client.host if request.client else None
    enforce_entitlement(db, platform_db, ctx.business, "users", increment=1)
    return create_accountant_invitation(
        db=db,
        platform_db=platform_db,
        business=ctx.business,
        actor=ctx.user,
        raw_email=data.email,
        frontend_origin=_resolve_frontend_origin(request),
        ip_address=client_ip,
    )


@app.post("/api/team/invitations/{invitation_id}/resend")
def team_resend_invitation(
    invitation_id: int,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    client_ip = request.client.host if request.client else None
    return resend_accountant_invitation(
        db=db,
        platform_db=platform_db,
        business=ctx.business,
        actor=ctx.user,
        invitation_id=invitation_id,
        frontend_origin=_resolve_frontend_origin(request),
        ip_address=client_ip,
    )


@app.post("/api/team/invitations/{invitation_id}/revoke")
def team_revoke_invitation(
    invitation_id: int,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else None
    return revoke_accountant_invitation(
        db=db,
        business=ctx.business,
        actor=ctx.user,
        invitation_id=invitation_id,
        ip_address=client_ip,
    )


@app.get("/api/team/members")
def team_list_members(
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
):
    return list_team_members(db, ctx.business.id)


@app.get("/api/team/members/{membership_id}/activity")
def team_member_activity(
    membership_id: int,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
):
    return get_member_activity(db, ctx.business.id, membership_id)


@app.post("/api/team/members/{membership_id}/deactivate")
def team_deactivate_member(
    membership_id: int,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return update_member_status(
        db=db,
        platform_db=platform_db,
        business_id=ctx.business.id,
        membership_id=membership_id,
        actor=ctx.user,
        target_status=MembershipStatus.DEACTIVATED,
        sync_user_fn=_sync_platform_user,
        ip_address=request.client.host if request.client else None,
    )


@app.post("/api/team/members/{membership_id}/reactivate")
def team_reactivate_member(
    membership_id: int,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    enforce_entitlement(db, platform_db, ctx.business, "users", increment=1)
    return update_member_status(
        db=db,
        platform_db=platform_db,
        business_id=ctx.business.id,
        membership_id=membership_id,
        actor=ctx.user,
        target_status=MembershipStatus.ACTIVE,
        sync_user_fn=_sync_platform_user,
        ip_address=request.client.host if request.client else None,
    )


@app.delete("/api/team/members/{membership_id}")
def team_remove_member(
    membership_id: int,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("team.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return update_member_status(
        db=db,
        platform_db=platform_db,
        business_id=ctx.business.id,
        membership_id=membership_id,
        actor=ctx.user,
        target_status=MembershipStatus.REVOKED,
        sync_user_fn=_sync_platform_user,
        ip_address=request.client.host if request.client else None,
    )


@app.get("/api/invitations/validate")
def public_validate_invitation(
    request: Request,
    token: str = Query(..., min_length=20),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    client_ip = request.client.host if request.client else "unknown"
    return validate_invitation_token(db=db, platform_db=platform_db, raw_token=token, client_ip=client_ip)


@app.post("/api/invitations/accept")
def public_accept_invitation(
    request: Request,
    data: InvitationAcceptIn,
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    client_ip = request.client.host if request.client else "unknown"
    user, b, membership = accept_invitation(
        db=db,
        platform_db=platform_db,
        raw_token=data.token,
        full_name=data.full_name,
        password=data.password,
        id_token=data.id_token,
        client_ip=client_ip,
    )
    _sync_platform_user(platform_db, user)
    scoped_token, scoped_refresh = _issue_session_tokens(
        db=db,
        u=user,
        role_str=membership.role.value,
        context_type="BUSINESS",
        business_id=b.id,
        membership_token_version=membership.membership_token_version,
        request=request,
    )
    return {
        "accepted": True,
        "access_token": scoped_token,
        "refresh_token": scoped_refresh,
        "token_type": "bearer",
        "role": membership.role.value,
        "business_id": b.id,
        "business_name": b.name,
        "context_type": "BUSINESS",
    }


@app.get("/api/dashboard")
def dashboard(
    period: str = "fy",
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    chart_range: str = "fy",
    ctx: TenantContext = Depends(RequirePermission("dashboard.read")),
    db: Session = Depends(get_db),
):
    return get_dashboard_data(
        db=db,
        business=ctx.business,
        period=period,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        chart_range=chart_range,
    )


@app.get("/api/subscription/me")
def get_my_subscription(
    ctx: TenantContext = Depends(RequirePermission("dashboard.read")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return build_subscription_overview(db, platform_db, ctx.business)


@app.get("/api/subscription/upi-intent")
def get_subscription_upi_intent(
    plan_code: str = Query(min_length=2, max_length=40),
    billing_cycle: str = Query(default="MONTHLY", pattern=r"^(MONTHLY|ANNUAL|YEARLY)$"),
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return build_upi_payment_intent(
        db=db,
        platform_db=platform_db,
        business=ctx.business,
        plan_code=plan_code,
        billing_cycle=billing_cycle,
    )


@app.post("/api/subscription/request-plan")
def request_subscription_plan(
    data: SubscriptionPlanRequestIn,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    return submit_plan_payment_request(
        db=db,
        platform_db=platform_db,
        business=ctx.business,
        actor=ctx.user,
        plan_code=data.plan_code,
        billing_cycle=data.billing_cycle,
        payment_mode=data.payment_mode,
        payment_reference=data.payment_reference,
        notes=data.notes,
        ip_address=request.client.host if request.client else None,
    )


@app.get("/api/financial-years")
def list_financial_years(
    ctx: TenantContext = Depends(RequirePermission("invoices.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    txn_fys = [r[0] for r in db.query(CustomerTransaction.financial_year).filter_by(business_id=b.id).distinct().all()]
    series_fys = [r[0] for r in db.query(VoucherSeries.financial_year).filter_by(business_id=b.id).distinct().all()]
    return available_financial_years(extra_fys=txn_fys + series_fys)


@app.get("/api/voucher-series", response_model=list[VoucherSeriesOut])
def list_voucher_series(
    ctx: TenantContext = Depends(RequirePermission("invoices.read")),
    db: Session = Depends(get_db),
):
    return (
        db.query(VoucherSeries)
        .filter_by(business_id=ctx.business.id)
        .order_by(VoucherSeries.series_kind.asc(), VoucherSeries.financial_year.desc(), VoucherSeries.id.desc())
        .all()
    )


@app.post("/api/voucher-series", response_model=VoucherSeriesOut)
def upsert_voucher_series(
    data: VoucherSeriesIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    return configure_voucher_series(
        db=db,
        business=ctx.business,
        series_kind=data.series_kind,
        prefix=data.prefix,
        financial_year=data.financial_year,
        starting_number=data.starting_number,
        padding=data.padding,
        active=data.active,
    )


@app.get("/api/business/template")
def get_template(
    ctx: TenantContext = Depends(RequirePermission("settings.manage", allow_support_read=True)),
    db: Session = Depends(get_db),
):
    t = db.get(InvoiceTemplate, ctx.business.id)
    return {"uploaded": bool(t), "filename": t.original_filename if t else None, "mode": "custom" if t else "jobills-default"}


@app.post("/api/business/template")
async def upload_template(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    if file.content_type != "application/pdf" or not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(422, "Upload a PDF invoice template")
    content = await file.read()
    if not content.startswith(b"%PDF") or len(content) > 15 * 1024 * 1024:
        raise HTTPException(422, "Template must be a valid PDF smaller than 15 MB")
    existing = db.get(InvoiceTemplate, b.id)
    prev_len = len(existing.template_bytes or b"") if existing else 0
    enforce_entitlement(db, platform_db, b, "storage", increment=0, extra_bytes=max(0, len(content) - prev_len))
    storage_ref = f"db://business-{b.id}/{uuid4()}.pdf"
    try:
        directory = Path("uploads") / f"business-{b.id}"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{uuid4()}.pdf"
        path.write_bytes(content)
        storage_ref = str(path)
    except OSError:
        pass
    if existing:
        existing.original_filename = file.filename or "invoice-template.pdf"
        existing.storage_path = storage_ref
        existing.template_bytes = content
    else:
        db.add(
            InvoiceTemplate(
                business_id=b.id,
                original_filename=file.filename or "invoice-template.pdf",
                storage_path=storage_ref,
                template_bytes=content,
            )
        )
    log_audit(db, b.id, actor, "TEMPLATE_UPLOADED", "INVOICE_TEMPLATE", b.id, f"Uploaded custom template {file.filename}")
    db.commit()
    return {"uploaded": True, "filename": file.filename, "mode": "custom"}


@app.delete("/api/business/template")
def delete_template(
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    existing = db.get(InvoiceTemplate, b.id)
    if existing:
        db.delete(existing)
        log_audit(db, b.id, actor, "TEMPLATE_REMOVED", "INVOICE_TEMPLATE", b.id, "Reverted to default invoice template")
        db.commit()
    return {"uploaded": False, "filename": None, "mode": "jobills-default"}


@app.get("/api/products", response_model=list[ProductOut])
def products(
    q: str = "",
    ctx: TenantContext = Depends(RequirePermission("products.read")),
    db: Session = Depends(get_db),
):
    return db.query(Product).filter(Product.business_id == ctx.business.id, Product.name.ilike(f"%{q}%")).order_by(Product.name).all()


@app.post("/api/products", response_model=ProductOut)
def add_product(
    data: ProductIn,
    ctx: TenantContext = Depends(RequirePermission("products.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    enforce_entitlement(db, platform_db, ctx.business, "products", increment=1)
    p = Product(business_id=ctx.business.id, **data.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


@app.put("/api/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    data: ProductIn,
    ctx: TenantContext = Depends(RequirePermission("products.manage")),
    db: Session = Depends(get_db),
):
    p = db.query(Product).filter_by(id=product_id, business_id=ctx.business.id).first()
    if not p:
        raise HTTPException(404, "Product not found")
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return p


def _infer_area_from_address(billing_address: str | None, state: str | None = None) -> str | None:
    if not billing_address:
        return state.strip() if state else None
    parts = [re.sub(r"\s*[-–]?\s*\d{6}\s*$", "", p).strip() for p in re.split(r"[,\n]+", billing_address)]
    meaningful = [p for p in parts if p and not p.isdigit()]
    if meaningful:
        return meaningful[-1][:120]
    return state.strip()[:120] if state else None


@app.get("/api/customers/areas")
def customer_areas(
    ctx: TenantContext = Depends(RequirePermission("customers.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    customers_list = db.query(Customer).filter(Customer.business_id == b.id).all()
    areas_set: set[str] = set()
    dirty = False
    for c in customers_list:
        area_val = (c.area or "").strip()
        if not area_val:
            inferred = _infer_area_from_address(c.billing_address, c.state)
            if inferred:
                c.area = inferred
                area_val = inferred
                dirty = True
        if area_val:
            areas_set.add(area_val)
    if dirty:
        db.commit()
    return sorted(areas_set)


@app.get("/api/customers", response_model=list[CustomerOut])
def customers(
    q: str = "",
    area: str = "",
    active_only: bool = False,
    ctx: TenantContext = Depends(RequirePermission("customers.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    cq = db.query(Customer).filter(Customer.business_id == b.id, Customer.company_name.ilike(f"%{q}%"))
    if area and area.upper() != "ALL":
        cq = cq.filter(Customer.area == area)
    if active_only:
        cq = cq.filter(Customer.active.is_(True))
    return cq.order_by(Customer.company_name).all()


@app.post("/api/customers", response_model=CustomerOut)
def add_customer(
    data: CustomerIn,
    ctx: TenantContext = Depends(RequirePermission("customers.create")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    b = ctx.business
    enforce_entitlement(db, platform_db, b, "customers", increment=1)
    payload = data.model_dump()
    if not (payload.get("area") or "").strip():
        payload["area"] = _infer_area_from_address(payload.get("billing_address"), payload.get("state"))
    c = Customer(business_id=b.id, **payload)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@app.put("/api/customers/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int,
    data: CustomerIn,
    ctx: TenantContext = Depends(RequirePermission("customers.update")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    c = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    payload = data.model_dump()
    if not (payload.get("area") or "").strip():
        payload["area"] = _infer_area_from_address(payload.get("billing_address"), payload.get("state"))
    for k, v in payload.items():
        setattr(c, k, v)
    c.deactivated_at = None if c.active else (c.deactivated_at or datetime.now(timezone.utc))
    db.commit()
    db.refresh(c)
    return c


@app.post("/api/customers/{customer_id}/deactivate", response_model=CustomerOut)
def deactivate_customer(
    customer_id: int,
    ctx: TenantContext = Depends(RequirePermission("customers.delete")),
    db: Session = Depends(get_db),
):
    c = db.query(Customer).filter_by(id=customer_id, business_id=ctx.business.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    c.active = False
    c.deactivated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(c)
    return c


@app.post("/api/customers/{customer_id}/activate", response_model=CustomerOut)
def activate_customer(
    customer_id: int,
    ctx: TenantContext = Depends(RequirePermission("customers.delete")),
    db: Session = Depends(get_db),
):
    c = db.query(Customer).filter_by(id=customer_id, business_id=ctx.business.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    c.active = True
    c.deactivated_at = None
    db.commit()
    db.refresh(c)
    return c


@app.delete("/api/customers/{customer_id}")
def delete_customer(
    customer_id: int,
    ctx: TenantContext = Depends(RequirePermission("customers.delete")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    c = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    has_history = any(
        [
            db.query(Invoice.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(PaymentReceipt.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(OpeningBalance.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(FinancialAdjustment.id).filter_by(business_id=b.id, customer_id=c.id).first(),
            db.query(CustomerTransaction.id).filter_by(business_id=b.id, customer_id=c.id).first(),
        ]
    )
    if has_history:
        raise HTTPException(
            409,
            "Cannot delete customer with existing invoices, payments, or ledger entries. Deactivate the customer instead to preserve financial history.",
        )
    db.delete(c)
    db.commit()
    return {"deleted": True, "id": customer_id}


@app.post("/api/customers/{customer_id}/opening-balance", response_model=OpeningBalanceOut)
def set_opening_balance(
    customer_id: int,
    data: OpeningBalanceIn,
    ctx: TenantContext = Depends(RequirePermission("opening_balance.manage")),
    db: Session = Depends(get_db),
):
    return record_opening_balance(
        db=db,
        business=ctx.business,
        customer_id=customer_id,
        amount=data.amount,
        balance_type=data.balance_type,
        effective_date=data.effective_date,
        narration=data.narration,
        user=ctx.user,
    )


@app.post("/api/customers/{customer_id}/adjustments")
def add_adjustment(
    customer_id: int,
    data: FinancialAdjustmentIn,
    ctx: TenantContext = Depends(RequirePermission("adjustments.manage")),
    db: Session = Depends(get_db),
):
    adj = record_adjustment(
        db=db,
        business=ctx.business,
        customer_id=customer_id,
        adjustment_date=data.adjustment_date,
        adjustment_type=data.adjustment_type,
        debit_amount=data.debit_amount,
        credit_amount=data.credit_amount,
        reason=data.reason,
        user=ctx.user,
    )
    return {
        "id": adj.id,
        "voucher_type": adj.voucher_type,
        "voucher_number": adj.voucher_number,
        "debit_amount": str(adj.debit_amount),
        "credit_amount": str(adj.credit_amount),
    }


@app.get("/api/customers/{customer_id}/ledger")
def customer_ledger(
    customer_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    voucher_type: str | None = None,
    transaction_type: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    ctx: TenantContext = Depends(RequirePermission("ledger.read")),
    db: Session = Depends(get_db),
):
    return get_customer_ledger(
        db=db,
        business_id=ctx.business.id,
        customer_id=customer_id,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        voucher_type=voucher_type,
        transaction_type=transaction_type,
        page=page,
        page_size=page_size,
    )


@app.get("/api/customers/{customer_id}/statement/pdf")
def customer_statement_pdf(
    customer_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    voucher_type: str | None = None,
    transaction_type: str | None = None,
    ctx: TenantContext = Depends(RequirePermission("ledger.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    ledger = get_customer_ledger(
        db=db,
        business_id=b.id,
        customer_id=customer_id,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        voucher_type=voucher_type,
        transaction_type=transaction_type,
        page=1,
        page_size=500,
    )
    pdf = render_statement_pdf(b, ledger)
    filename = f"statement-customer-{customer_id}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{filename}"'})


@app.get("/api/customers/{customer_id}/statement/csv")
def customer_statement_csv(
    customer_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    voucher_type: str | None = None,
    transaction_type: str | None = None,
    ctx: TenantContext = Depends(RequirePermission("ledger.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    ledger = get_customer_ledger(
        db=db,
        business_id=b.id,
        customer_id=customer_id,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        voucher_type=voucher_type,
        transaction_type=transaction_type,
        page=1,
        page_size=500,
    )
    csv_text = render_statement_csv(b, ledger)
    filename = f"statement-customer-{customer_id}.csv"
    return Response(csv_text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/customers/{customer_id}/outstanding-invoices")
def customer_outstanding_invoices(
    customer_id: int,
    ctx: TenantContext = Depends(RequirePermission("ledger.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    customer = db.query(Customer).filter_by(id=customer_id, business_id=b.id).first()
    if not customer:
        raise HTTPException(404, "Customer not found")
    rows = get_outstanding_invoices(db, b.id, customer_id)
    balance = get_customer_balance(db, b.id, customer_id)
    return {
        "customer_id": customer_id,
        "outstanding_balance": str(balance),
        "outstanding_balance_display": balance_label(balance),
        "invoices": [
            {
                "id": r["id"],
                "number": r["number"],
                "issue_date": r["issue_date"].isoformat(),
                "financial_year": r["financial_year"],
                "voucher_type": r["voucher_type"],
                "grand_total": str(r["grand_total"]),
                "paid_amount": str(r["paid_amount"]),
                "remaining_balance": str(r["remaining_balance"]),
            }
            for r in rows
        ],
    }


@app.post("/api/invoices")
def create_invoice(
    data: InvoiceIn,
    ctx: TenantContext = Depends(RequirePermission("invoices.create")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    enforce_entitlement(db, platform_db, ctx.business, "invoices", increment=1)
    return {"id": create_draft(db, ctx.business, data, user=ctx.user).id}


@app.put("/api/invoices/{invoice_id}")
def edit_invoice_draft(
    invoice_id: int,
    data: InvoiceIn,
    ctx: TenantContext = Depends(RequirePermission("invoices.create")),
    db: Session = Depends(get_db),
):
    prev_inv = db.query(Invoice).filter_by(id=invoice_id, business_id=ctx.business.id).first()
    prev_total = str(prev_inv.grand_total) if prev_inv else None
    inv = update_draft(db, ctx.business, invoice_id, data, user=ctx.user)
    action = "INVOICE_ISSUED_EDITED" if inv.status == InvoiceStatus.ISSUED else "INVOICE_DRAFT_UPDATED"
    detail = (
        f"Edited issued invoice {inv.number} (total {prev_total} -> {inv.grand_total})"
        if inv.status == InvoiceStatus.ISSUED
        else f"Updated draft invoice #{inv.id}"
    )
    log_audit(db, ctx.business.id, ctx.user, action, "INVOICE", inv.id, detail, commit=True)
    return {
        "id": inv.id,
        "number": inv.number,
        "voucher_type": inv.voucher_type,
        "voucher_number": inv.voucher_number,
        "status": inv.status,
        "grand_total": str(inv.grand_total),
    }


@app.post("/api/invoices/{invoice_id}/issue")
def issue_invoice(
    invoice_id: int,
    ctx: TenantContext = Depends(RequirePermission("invoices.create")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    user = ctx.user
    i = issue(db, b, invoice_id, user=user)
    log_audit(db, b.id, user, "INVOICE_ISSUED", "INVOICE", i.id, f"Issued invoice {i.number}", commit=True)
    return {
        "id": i.id,
        "number": i.number,
        "status": i.status,
        "financial_year": i.financial_year,
        "voucher_type": i.voucher_type,
        "voucher_number": i.voucher_number,
    }


@app.post("/api/invoices/{invoice_id}/cancel")
def cancel_issued_invoice(
    invoice_id: int,
    data: InvoiceCancelIn,
    ctx: TenantContext = Depends(RequirePermission("invoices.cancel")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    user = ctx.user
    i = cancel_invoice(db, b, invoice_id, data.reason, user=user)
    log_audit(db, b.id, user, "INVOICE_CANCELLED", "INVOICE", i.id, f"Cancelled invoice {i.number}: {data.reason}", commit=True)
    return {"id": i.id, "number": i.number, "status": i.status, "cancellation_reason": i.cancellation_reason}


@app.get("/api/invoices")
def invoices(
    payment_status: str = "ALL",
    customer_id: int | None = None,
    issue_date: date | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    q: str = "",
    ctx: TenantContext = Depends(RequirePermission("invoices.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    iq = db.query(Invoice).filter_by(business_id=b.id)
    if customer_id is not None:
        iq = iq.filter(Invoice.customer_id == customer_id)
    if issue_date is not None:
        iq = iq.filter(Invoice.issue_date == issue_date)
    else:
        if from_date is not None:
            iq = iq.filter(Invoice.issue_date >= from_date)
        if to_date is not None:
            iq = iq.filter(Invoice.issue_date <= to_date)
    if financial_year and financial_year.upper() != "ALL":
        iq = iq.filter(Invoice.financial_year == financial_year)

    rows = iq.order_by(Invoice.issue_date.desc(), Invoice.id.desc()).all()
    inv_ids = [x.id for x in rows]
    paid_map: dict[int, Decimal] = {}
    allocs_by_inv: dict[int, list[dict]] = {}
    if inv_ids:
        alloc_detail_rows = (
            db.query(PaymentAllocation, PaymentReceipt)
            .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
            .filter(
                PaymentAllocation.business_id == b.id,
                PaymentAllocation.invoice_id.in_(inv_ids),
                PaymentReceipt.status == PaymentStatus.RECORDED,
            )
            .order_by(PaymentReceipt.receipt_date.asc(), PaymentReceipt.id.asc())
            .all()
        )
        for alloc, rcpt in alloc_detail_rows:
            a_amt = money(Decimal(str(alloc.allocated_amount)))
            paid_map[alloc.invoice_id] = money(paid_map.get(alloc.invoice_id, Decimal("0.00")) + a_amt)
            allocs_by_inv.setdefault(alloc.invoice_id, []).append(
                {
                    "payment_receipt_id": rcpt.id,
                    "receipt_date": rcpt.receipt_date.isoformat(),
                    "voucher_type": rcpt.voucher_type,
                    "voucher_number": rcpt.voucher_number,
                    "payment_mode": rcpt.payment_mode.value if hasattr(rcpt.payment_mode, "value") else str(rcpt.payment_mode),
                    "transaction_reference": rcpt.transaction_reference,
                    "allocated_amount": str(a_amt),
                    "receipt_amount": str(money(rcpt.amount)),
                }
            )
    cust_names = {c.id: c.company_name for c in db.query(Customer).filter_by(business_id=b.id).all()}

    status_filter = (payment_status or "ALL").strip().upper()
    query_text = q.strip().lower()
    result = []
    for x in rows:
        total = money(x.grand_total)
        paid = paid_map.get(x.id, Decimal("0.00"))
        remaining = money(max(Decimal("0.00"), total - paid))
        if x.status == InvoiceStatus.CANCELLED:
            category = "CANCELLED"
        elif x.status == InvoiceStatus.DRAFT:
            category = "DRAFT"
        elif remaining <= Decimal("0.00"):
            category = "PAID"
        elif paid > Decimal("0.00"):
            category = "PARTIAL"
        else:
            category = "UNPAID"

        if status_filter == "PAID" and category != "PAID":
            continue
        if status_filter == "UNPAID" and category not in ("UNPAID", "PARTIAL"):
            continue
        if status_filter == "PARTIAL" and category != "PARTIAL":
            continue
        if status_filter == "CANCELLED" and category != "CANCELLED":
            continue
        if status_filter == "DRAFT" and category != "DRAFT":
            continue

        cust_name = cust_names.get(x.customer_id or 0, "-")
        if query_text:
            haystack = " ".join(
                [x.number or "", cust_name, x.voucher_type or "", x.financial_year or ""]
            ).lower()
            if query_text not in haystack:
                continue

        result.append(
            {
                "id": x.id,
                "customer_id": x.customer_id,
                "customer_name": cust_name,
                "number": x.number,
                "financial_year": x.financial_year,
                "voucher_type": x.voucher_type,
                "date": x.issue_date,
                "status": x.status,
                "payment_category": category,
                "is_paid": category == "PAID",
                "total": total,
                "paid_amount": paid,
                "remaining_balance": remaining,
                "allocated_payments": allocs_by_inv.get(x.id, []),
            }
        )
    return result


@app.get("/api/invoices/{invoice_id}")
def invoice_detail(
    invoice_id: int,
    ctx: TenantContext = Depends(RequirePermission("invoices.read")),
    db: Session = Depends(get_db),
):
    inv = db.query(Invoice).filter_by(id=invoice_id, business_id=ctx.business.id).first()
    if not inv:
        raise HTTPException(404, "Invoice not found")
    alloc_detail_rows = (
        db.query(PaymentAllocation, PaymentReceipt)
        .join(PaymentReceipt, PaymentAllocation.payment_receipt_id == PaymentReceipt.id)
        .filter(
            PaymentAllocation.business_id == ctx.business.id,
            PaymentAllocation.invoice_id == inv.id,
            PaymentReceipt.status == PaymentStatus.RECORDED,
        )
        .order_by(PaymentReceipt.receipt_date.asc(), PaymentReceipt.id.asc())
        .all()
    )
    allocated_payments = [
        {
            "payment_receipt_id": rcpt.id,
            "receipt_date": rcpt.receipt_date.isoformat(),
            "voucher_type": rcpt.voucher_type,
            "voucher_number": rcpt.voucher_number,
            "payment_mode": rcpt.payment_mode.value if hasattr(rcpt.payment_mode, "value") else str(rcpt.payment_mode),
            "transaction_reference": rcpt.transaction_reference,
            "allocated_amount": str(money(alloc.allocated_amount)),
            "receipt_amount": str(money(rcpt.amount)),
        }
        for alloc, rcpt in alloc_detail_rows
    ]
    paid_total = money(sum((money(a.allocated_amount) for a, _ in alloc_detail_rows), Decimal("0.00")))
    remaining_bal = money(max(Decimal("0.00"), money(inv.grand_total) - paid_total))
    return {
        "id": inv.id,
        "number": inv.number,
        "financial_year": inv.financial_year,
        "voucher_type": inv.voucher_type,
        "voucher_number": inv.voucher_number,
        "issue_date": inv.issue_date,
        "status": inv.status,
        "customer_id": inv.customer_id,
        "place_of_supply": inv.place_of_supply,
        "dc_number": inv.dc_number,
        "transport": inv.transport,
        "vehicle_number": inv.vehicle_number,
        "taxable_total": str(inv.taxable_total),
        "cgst_total": str(inv.cgst_total),
        "sgst_total": str(inv.sgst_total),
        "igst_total": str(inv.igst_total),
        "grand_total": str(inv.grand_total),
        "paid_amount": str(paid_total),
        "remaining_balance": str(remaining_bal),
        "allocated_payments": allocated_payments,
        "cancellation_reason": inv.cancellation_reason,
        "items": [
            {
                "position": it.position,
                "description": it.description,
                "hsn_code": it.hsn_code,
                "unit": it.unit,
                "product_snapshot": it.product_snapshot,
                "quantity": str(it.quantity),
                "rate": str(it.rate),
                "gst_rate": str(it.gst_rate),
                "taxable_value": str(it.taxable_value),
            }
            for it in inv.items
        ],
    }


@app.get("/api/invoices/{invoice_id}/pdf")
def invoice_pdf(
    invoice_id: int,
    ctx: TenantContext = Depends(RequirePermission("invoices.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    i = db.query(Invoice).filter_by(id=invoice_id, business_id=b.id).first()
    if not i:
        raise HTTPException(404, "Invoice not found")
    template = db.get(InvoiceTemplate, b.id)
    try:
        pdf = render_invoice(
            i,
            b,
            template.storage_path if template else None,
            template_bytes=template.template_bytes if template else None,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(422, str(exc))
    filename = f"{i.number or 'draft'}.pdf".replace("/", "-")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{filename}"'})


@app.post("/api/payments/preview")
def preview_payment(
    data: PaymentPreviewIn,
    ctx: TenantContext = Depends(RequirePermission("payments.read")),
    db: Session = Depends(get_db),
):
    return preview_payment_classification(
        db=db,
        business_id=ctx.business.id,
        customer_id=data.customer_id,
        amount=data.amount,
        payment_mode=data.payment_mode,
        receipt_date=data.receipt_date,
        primary_invoice_id=data.primary_invoice_id,
    )


@app.post("/api/payments", response_model=PaymentReceiptOut)
def create_payment(
    data: PaymentIn,
    ctx: TenantContext = Depends(RequirePermission("payments.record")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    user = ctx.user
    pmt = record_payment(db=db, business=b, data=data, user=user)
    log_audit(db, b.id, user, "PAYMENT_RECORDED", "PAYMENT", pmt.id, f"Recorded ₹{pmt.amount} ({pmt.voucher_type}/{pmt.voucher_number})", commit=True)
    return pmt


@app.put("/api/payments/{payment_id}", response_model=PaymentReceiptOut)
def edit_payment(
    payment_id: int,
    data: PaymentUpdateIn,
    ctx: TenantContext = Depends(RequirePermission("payments.reverse")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    user = ctx.user
    pmt = update_payment(db=db, business=b, payment_id=payment_id, data=data, user=user)
    log_audit(db, b.id, user, "PAYMENT_UPDATED", "PAYMENT", pmt.id, f"Updated payment ₹{pmt.amount} ({pmt.voucher_type}/{pmt.voucher_number})", commit=True)
    return pmt


@app.get("/api/payments")
def list_payments(
    customer_id: int | None = None,
    ctx: TenantContext = Depends(RequirePermission("payments.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    q = db.query(PaymentReceipt).filter_by(business_id=b.id)
    if customer_id is not None:
        q = q.filter_by(customer_id=customer_id)
    rows = q.order_by(PaymentReceipt.receipt_date.desc(), PaymentReceipt.id.desc()).all()
    cust_names = {c.id: c.company_name for c in db.query(Customer).filter_by(business_id=b.id).all()}
    return [
        {
            "id": p.id,
            "customer_id": p.customer_id,
            "customer_name": cust_names.get(p.customer_id, "-"),
            "receipt_date": p.receipt_date,
            "financial_year": p.financial_year,
            "amount": str(p.amount),
            "payment_mode": p.payment_mode.value,
            "account_name": p.account_name,
            "transaction_reference": p.transaction_reference,
            "narration": p.narration,
            "voucher_type": p.voucher_type,
            "voucher_number": p.voucher_number,
            "settlement_status": p.settlement_status.value,
            "allocated_amount": str(p.allocated_amount),
            "excess_advance_amount": str(p.excess_advance_amount),
            "status": p.status.value,
            "reversal_reason": p.reversal_reason,
        }
        for p in rows
    ]


@app.get("/api/payments/{payment_id}")
def get_payment_detail(
    payment_id: int,
    ctx: TenantContext = Depends(RequirePermission("payments.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    p = db.query(PaymentReceipt).filter_by(id=payment_id, business_id=b.id).first()
    if not p:
        raise HTTPException(404, "Payment receipt not found")
    c = db.query(Customer).filter_by(id=p.customer_id, business_id=b.id).first()
    return {
        "id": p.id,
        "customer_id": p.customer_id,
        "customer_name": c.company_name if c else "-",
        "receipt_date": p.receipt_date,
        "financial_year": p.financial_year,
        "amount": str(p.amount),
        "payment_mode": p.payment_mode.value,
        "account_name": p.account_name,
        "transaction_reference": p.transaction_reference,
        "narration": p.narration,
        "voucher_type": p.voucher_type,
        "voucher_number": p.voucher_number,
        "settlement_status": p.settlement_status.value,
        "allocated_amount": str(p.allocated_amount),
        "excess_advance_amount": str(p.excess_advance_amount),
        "status": p.status.value,
        "reversed_at": p.reversed_at,
        "reversal_reason": p.reversal_reason,
        "allocations": [
            {
                "invoice_id": a.invoice_id,
                "invoice_number": a.invoice.number if a.invoice else None,
                "allocated_amount": str(a.allocated_amount),
            }
            for a in p.allocations
        ],
    }


@app.post("/api/payments/{payment_id}/reverse", response_model=PaymentReceiptOut)
def reverse_payment_endpoint(
    payment_id: int,
    data: PaymentReverseIn,
    ctx: TenantContext = Depends(RequirePermission("payments.reverse")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    user = ctx.user
    pmt = reverse_payment(db=db, business=b, payment_id=payment_id, reason=data.reason, user=user)
    log_audit(db, b.id, user, "PAYMENT_REVERSED", "PAYMENT", pmt.id, f"Reversed payment {pmt.voucher_type}/{pmt.voucher_number}: {data.reason}", commit=True)
    return pmt


@app.get("/api/reports/outstanding")
def outstanding_report(
    area: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    financial_year: str | None = None,
    include_inactive: bool = True,
    ctx: TenantContext = Depends(RequirePermission("reports.read")),
    db: Session = Depends(get_db),
):
    return get_outstanding_balances_report(
        db=db,
        business_id=ctx.business.id,
        area=area,
        from_date=from_date,
        to_date=to_date,
        financial_year=financial_year,
        include_inactive=include_inactive,
    )


# --- COMPREHENSIVE SETTINGS MODULE ---

def _get_or_create_settings(db: Session, b: Business) -> BusinessSettings:
    s = b.settings
    if not s:
        s = BusinessSettings(business_id=b.id, active_financial_year=date_to_fy_short(date.today()))
        db.add(s)
        db.commit()
        db.refresh(s)
    return s


def _mask_acct(val: str | None, ctx: TenantContext) -> str | None:
    if not val:
        return None
    if ctx.is_support_mode or (ctx.membership and ctx.membership.role == MembershipRole.ADMIN):
        return val
    return f"{'*' * max(0, len(val) - 4)}{val[-4:]}" if len(val) > 4 else "****"


@app.get("/api/settings/all")
def get_all_settings(
    ctx: TenantContext = Depends(RequirePermission("settings.manage", allow_support_read=True)),
    db: Session = Depends(get_db),
):
    user = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    tmpl = db.get(InvoiceTemplate, b.id)
    user_count = db.query(BusinessMembership).filter_by(business_id=b.id).count() or db.query(User).filter(or_(User.business_id == b.id, User.id == b.owner_id)).count()
    audit_count = db.query(AuditLog).filter_by(business_id=b.id).count()
    role_out = ctx.membership.role.value if ctx.membership else ("DEVELOPER" if ctx.is_support_mode else user.role.value)
    return {
        "support_email": get_settings().support_email,
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": role_out,
            "auth_provider": user.auth_provider,
            "email_verified": user.email_verified,
        },
        "summary": {
            "user_count": user_count,
            "audit_count": audit_count,
            "template_mode": "custom" if tmpl else "jobills-default",
            "template_filename": tmpl.original_filename if tmpl else None,
            "has_logo": bool(b.logo_bytes),
            "has_signature": bool(b.signature_bytes),
        },
        "profile": {
            "name": b.name,
            "gstin": b.gstin or "",
            "registration_details": b.registration_details or "",
            "business_type": b.business_type or "Manufacturing",
            "address": b.address,
            "city": b.city or "",
            "state": b.state,
            "state_code": b.state_code,
            "pincode": b.pincode or "",
            "phone": b.phone or "",
            "email": b.email or "",
            "website": b.website or "",
            "bank_name": s.bank_name or "",
            "account_number": _mask_acct(s.account_number, ctx) or "",
            "account_holder_name": s.account_holder_name or "",
            "ifsc_code": s.ifsc_code or "",
            "branch": s.branch or "",
            "terms": s.terms or "",
            "has_logo": bool(b.logo_bytes),
            "has_signature": bool(b.signature_bytes),
        },
        "invoice": {
            "invoice_type": s.invoice_type,
            "invoice_prefix": s.invoice_prefix,
            "voucher_prefix": s.voucher_prefix,
            "next_invoice_number": s.next_invoice_number,
            "voucher_padding": s.voucher_padding,
            "manual_numbering": s.manual_numbering,
            "fy_numbering": s.fy_numbering,
            "default_notes": s.default_notes or "",
            "default_payment_terms": s.default_payment_terms or "",
            "default_due_days": s.default_due_days,
            "invoice_footer": s.invoice_footer or "",
            "terms": s.terms or "",
            "pdf_page_size": s.pdf_page_size,
            "pdf_filename_format": s.pdf_filename_format,
            "invoice_layout": s.invoice_layout,
            "show_dc_fields": s.show_dc_fields,
            "show_transport_fields": s.show_transport_fields,
            "show_bank_details": s.show_bank_details,
            "show_signature": s.show_signature,
        },
        "tax": {
            "gstin": b.gstin or "",
            "gst_registration_type": s.gst_registration_type,
            "default_gst_rate": float(s.default_gst_rate),
            "default_hsn_code": s.default_hsn_code or "",
            "default_place_of_supply": s.default_place_of_supply or "",
            "tax_inclusive_pricing": s.tax_inclusive_pricing,
            "reverse_charge_applicable": s.reverse_charge_applicable,
            "rounding_mode": s.rounding_mode,
            "gst_invoice_format": s.gst_invoice_format,
        },
        "payment": {
            "bank_name": s.bank_name or "",
            "account_number": _mask_acct(s.account_number, ctx) or "",
            "account_holder_name": s.account_holder_name or "",
            "ifsc_code": s.ifsc_code or "",
            "branch": s.branch or "",
            "cash_account_name": s.cash_account_name,
            "upi_id": s.upi_id or "",
            "upi_name": s.upi_name or "",
            "cheque_favouring": s.cheque_favouring or "",
            "supported_payment_modes": s.supported_payment_modes,
            "default_payment_mode": s.default_payment_mode,
            "payment_receipt_format": s.payment_receipt_format,
            "require_payment_reference": s.require_payment_reference,
            "payment_narration_template": s.payment_narration_template or "",
            "allow_customer_advance": s.allow_customer_advance,
            "auto_allocate_fifo": s.auto_allocate_fifo,
        },
        "financial_year": {
            "active_financial_year": s.active_financial_year,
            "fy_start_month": s.fy_start_month,
            "fy_start_day": s.fy_start_day,
            "currency": s.currency,
            "date_format": s.date_format,
            "number_format": s.number_format,
            "decimal_precision": s.decimal_precision,
            "locked_until_date": s.locked_until_date.isoformat() if s.locked_until_date else None,
            "closed_financial_years": parse_closed_fys(s.closed_financial_years),
        },
        "notifications": {
            "notify_invoice_created": s.notify_invoice_created,
            "notify_payment_received": s.notify_payment_received,
            "notify_overdue_invoices": s.notify_overdue_invoices,
            "overdue_alert_days": int(getattr(s, "overdue_alert_days", None) or 30),
            "notify_outstanding_balance": s.notify_outstanding_balance,
            "notify_payment_reminders": s.notify_payment_reminders,
            "notify_backup_completion": s.notify_backup_completion,
            "notify_security_alerts": s.notify_security_alerts,
            "email_provider": s.email_provider or "",
            "email_sender": s.email_sender or "",
            "email_enabled": s.email_enabled,
            "whatsapp_provider": s.whatsapp_provider or "",
            "whatsapp_number": s.whatsapp_number or "",
            "whatsapp_enabled": s.whatsapp_enabled,
        },
        "appearance": {
            "theme_mode": s.theme_mode,
            "accent_color": s.accent_color,
            "sidebar_collapsed": s.sidebar_collapsed,
            "language": s.language,
            "currency_display": s.currency_display,
            "date_format": s.date_format,
            "number_format": s.number_format,
            "default_dashboard_period": s.default_dashboard_period,
            "table_density": s.table_density,
            "default_landing_page": s.default_landing_page,
            "invoice_preview_zoom": s.invoice_preview_zoom,
        },
        "security": {
            "session_timeout_minutes": s.session_timeout_minutes,
            "two_factor_ready": s.two_factor_ready,
            "recovery_email": s.recovery_email or "",
        },
        "data": {
            "auto_backup_enabled": s.auto_backup_enabled,
            "last_backup_at": s.last_backup_at.isoformat() if s.last_backup_at else None,
            "backups": list_business_backups(db, b.id),
        },
    }


@app.put("/api/settings/profile")
def update_settings_profile(
    data: SettingsProfileIn,
    request: Request,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    prev = {"name": b.name, "gstin": b.gstin, "state_code": b.state_code}
    for attr in ("name", "gstin", "registration_details", "business_type", "address", "city", "state", "state_code", "pincode", "phone", "email", "website"):
        setattr(b, attr, getattr(data, attr))
    s.bank_name = data.bank_name
    if data.account_number is None or not data.account_number.startswith("****"):
        s.account_number = data.account_number
    s.account_holder_name = data.account_holder_name
    s.ifsc_code = data.ifsc_code
    s.branch = data.branch
    s.terms = data.terms
    log_audit(
        db, b.id, actor, "SETTINGS_PROFILE_UPDATED", "BUSINESS_SETTINGS", b.id,
        f"Updated business profile for {b.name}",
        previous_values=prev,
        new_values={"name": b.name, "gstin": b.gstin, "state_code": b.state_code},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    _sync_platform_business(platform_db, b, actor.email)
    return {"saved": True}


@app.post("/api/settings/logo")
async def upload_logo(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    allowed = {"image/png", "image/jpeg", "image/jpg", "image/webp"}
    if (file.content_type or "").lower() not in allowed:
        raise HTTPException(422, "Upload a PNG, JPEG, or WebP logo image")
    content = await file.read()
    if len(content) == 0 or len(content) > 2 * 1024 * 1024:
        raise HTTPException(422, "Logo must be smaller than 2 MB")
    prev_len = len(b.logo_bytes or b"")
    enforce_entitlement(db, platform_db, b, "storage", increment=0, extra_bytes=max(0, len(content) - prev_len))
    b.logo_bytes = content
    b.logo_mime = file.content_type
    b.logo_path = f"db://logo-{b.id}"
    log_audit(db, b.id, actor, "LOGO_UPLOADED", "BUSINESS", b.id, f"Uploaded business logo ({file.filename})")
    db.commit()
    return {"has_logo": True}


@app.delete("/api/settings/logo")
def remove_logo(
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    b.logo_bytes = None
    b.logo_mime = None
    b.logo_path = None
    log_audit(db, b.id, actor, "LOGO_REMOVED", "BUSINESS", b.id, "Removed business logo")
    db.commit()
    return {"has_logo": False}


@app.get("/api/settings/logo")
def get_logo(ctx: TenantContext = Depends(current_business_context)):
    b = ctx.business
    if not b.logo_bytes:
        raise HTTPException(404, "No logo uploaded")
    return Response(b.logo_bytes, media_type=b.logo_mime or "image/png")


@app.post("/api/settings/signature")
async def upload_signature(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    allowed = {"image/png", "image/jpeg", "image/jpg", "image/webp"}
    if (file.content_type or "").lower() not in allowed:
        raise HTTPException(422, "Upload a PNG, JPEG, or WebP signature image")
    content = await file.read()
    if len(content) == 0 or len(content) > 2 * 1024 * 1024:
        raise HTTPException(422, "Signature must be smaller than 2 MB")
    prev_len = len(b.signature_bytes or b"")
    enforce_entitlement(db, platform_db, b, "storage", increment=0, extra_bytes=max(0, len(content) - prev_len))
    b.signature_bytes = content
    b.signature_mime = file.content_type
    log_audit(db, b.id, actor, "SIGNATURE_UPLOADED", "BUSINESS", b.id, f"Uploaded authorized signature ({file.filename})")
    db.commit()
    return {"has_signature": True}


@app.delete("/api/settings/signature")
def remove_signature(
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    b.signature_bytes = None
    b.signature_mime = None
    log_audit(db, b.id, actor, "SIGNATURE_REMOVED", "BUSINESS", b.id, "Removed authorized signature")
    db.commit()
    return {"has_signature": False}


@app.get("/api/settings/signature")
def get_signature(ctx: TenantContext = Depends(current_business_context)):
    b = ctx.business
    if not b.signature_bytes:
        raise HTTPException(404, "No signature uploaded")
    return Response(b.signature_bytes, media_type=b.signature_mime or "image/png")


@app.put("/api/settings/invoice")
def update_settings_invoice(
    data: SettingsInvoiceIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        if field in ("invoice_prefix", "voucher_prefix") and isinstance(value, str):
            value = value.strip().upper()
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_INVOICE_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated invoice configuration", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.get("/api/settings/invoice/sample-pdf")
def preview_sample_invoice_pdf(
    ctx: TenantContext = Depends(RequirePermission("settings.manage", allow_support_read=True)),
    db: Session = Depends(get_db),
):
    b = ctx.business
    tmpl = db.get(InvoiceTemplate, b.id)
    pdf = render_sample_invoice(b, tmpl.storage_path if tmpl else None, tmpl.template_bytes if tmpl else None)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="sample-invoice-preview.pdf"'})


@app.put("/api/settings/tax")
def update_settings_tax(
    data: SettingsTaxIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_TAX_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated GST and tax defaults", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.put("/api/settings/payment")
def update_settings_payment(
    data: SettingsPaymentIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        if field == "account_number" and isinstance(value, str) and value.startswith("****"):
            continue
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_PAYMENT_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated payment and receipt configuration", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.put("/api/settings/financial-year")
def update_settings_fy(
    data: SettingsFinancialYearIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    prev = {"active_financial_year": s.active_financial_year, "locked_until_date": str(s.locked_until_date)}
    s.active_financial_year = data.active_financial_year.strip()
    s.fy_start_month = data.fy_start_month
    s.fy_start_day = data.fy_start_day
    s.currency = data.currency.strip().upper()
    s.date_format = data.date_format
    s.number_format = data.number_format
    s.decimal_precision = data.decimal_precision
    s.locked_until_date = data.locked_until_date
    s.closed_financial_years = json.dumps([x.strip() for x in data.closed_financial_years if x.strip()])
    log_audit(
        db, b.id, actor, "SETTINGS_FY_UPDATED", "BUSINESS_SETTINGS", b.id,
        f"Updated financial year & accounting lock settings (FY {s.active_financial_year})",
        previous_values=prev,
        new_values=data.model_dump(),
    )
    db.commit()
    return {"saved": True}


@app.put("/api/settings/notifications")
def update_settings_notifications(
    data: SettingsNotificationsIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    for field, value in data.model_dump().items():
        setattr(s, field, value)
    log_audit(db, b.id, actor, "SETTINGS_NOTIFICATIONS_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated notification and alert preferences")
    db.commit()
    return {"saved": True}


@app.put("/api/settings/appearance")
def update_settings_appearance(
    data: ThemePreferenceIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    s.theme_mode = data.theme_mode
    log_audit(db, b.id, actor, "SETTINGS_APPEARANCE_UPDATED", "BUSINESS_SETTINGS", b.id, f"Updated theme mode ({data.theme_mode})")
    db.commit()
    return {"saved": True, "theme_mode": s.theme_mode}


@app.get("/api/settings/security")
def get_security_overview(
    ctx: TenantContext = Depends(RequirePermission("settings.manage", allow_support_read=True)),
    db: Session = Depends(get_db),
):
    user = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    q = db.query(LoginEvent).filter(or_(LoginEvent.business_id == b.id, LoginEvent.user_id == user.id))
    events = q.order_by(LoginEvent.id.desc()).limit(30).all()
    return {
        "session_timeout_minutes": s.session_timeout_minutes,
        "two_factor_ready": s.two_factor_ready,
        "recovery_email": s.recovery_email or "",
        "token_version": user.token_version,
        "login_events": [
            {
                "id": ev.id,
                "email": ev.email,
                "success": ev.success,
                "ip_address": ev.ip_address,
                "failure_reason": ev.failure_reason,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in events
        ],
    }


@app.put("/api/settings/security")
def update_settings_security(
    data: SettingsSecurityIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    s = _get_or_create_settings(db, b)
    s.session_timeout_minutes = data.session_timeout_minutes
    s.two_factor_ready = data.two_factor_ready
    s.recovery_email = data.recovery_email
    log_audit(db, b.id, actor, "SETTINGS_SECURITY_UPDATED", "BUSINESS_SETTINGS", b.id, "Updated security & session configuration", new_values=data.model_dump())
    db.commit()
    return {"saved": True}


@app.post("/api/settings/data/backup")
def create_data_backup(
    data: BackupRequestIn,
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    enforce_entitlement(db, platform_db, b, "storage", increment=0, extra_bytes=0, feature_key="backups")
    filename, content, encrypted, checksum = export_business_backup(db, b, passphrase=data.passphrase, label="Manual Backup", user_id=actor.id)
    log_audit(db, b.id, actor, "DATA_BACKUP_CREATED", "BACKUP", b.id, f"Created & downloaded {'encrypted ' if encrypted else ''}backup ({checksum[:12]})", commit=True)
    return Response(
        content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/settings/data/backups")
def get_backups_list(
    ctx: TenantContext = Depends(RequirePermission("settings.manage", allow_support_read=True)),
    db: Session = Depends(get_db),
):
    return list_business_backups(db, ctx.business.id)


@app.get("/api/settings/data/backups/{backup_id}/download")
def download_saved_backup(
    backup_id: int,
    ctx: TenantContext = Depends(RequirePermission("settings.manage", allow_support_read=True)),
    db: Session = Depends(get_db),
):
    rec = db.query(BusinessBackup).filter_by(id=backup_id, business_id=ctx.business.id).first()
    if not rec:
        raise HTTPException(404, "Backup snapshot not found")
    ext = "enc.json" if rec.encrypted else "json"
    fname = f"jobills-backup-{rec.id}.{ext}"
    return Response(rec.snapshot_bytes, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.post("/api/settings/data/verify-integrity")
def verify_data_integrity_endpoint(
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    res = verify_invoice_and_data_integrity(db, b.id)
    log_audit(db, b.id, actor, "DATA_INTEGRITY_VERIFIED", "BACKUP", b.id, f"Verified {res['issued_invoices']} issued invoices ({len(res['issues'])} issues)", commit=True)
    return res


@app.post("/api/settings/data/restore")
async def restore_data_backup(
    file: UploadFile = File(...),
    confirm: bool = Form(False),
    passphrase: str = Form(""),
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    if not confirm:
        raise HTTPException(422, "Confirmation flag is required before restoring backup data")
    content = await file.read()
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(422, "Backup file exceeds 25 MB limit")
    result = restore_business_backup(db, b, content, passphrase=passphrase or None)
    log_audit(db, b.id, actor, "DATA_BACKUP_RESTORED", "BACKUP", b.id, f"Restored master data from backup ({file.filename})", new_values=result, commit=True)
    return result


@app.get("/api/settings/data/export/{kind}")
def export_data_csv(
    kind: str,
    ctx: TenantContext = Depends(RequirePermission("settings.manage", allow_support_read=True)),
    db: Session = Depends(get_db),
):
    actor = ctx.user
    b = ctx.business
    k = kind.lower().strip()
    if k == "invoices":
        csv_text = export_invoices_csv(db, b.id)
    elif k == "customers":
        csv_text = export_customers_csv(db, b.id)
    elif k == "payments":
        csv_text = export_payments_csv(db, b.id)
    else:
        raise HTTPException(422, "Export kind must be invoices, customers, or payments")
    if not ctx.is_support_mode:
        log_audit(db, b.id, actor, "DATA_EXPORTED", k.upper(), None, f"Exported {k} CSV", commit=True)
    return Response(csv_text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{k}-export.csv"'})


@app.post("/api/settings/data/import/customers")
async def import_customers_endpoint(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    enforce_entitlement(db, platform_db, b, "customers", increment=0)
    raw = await file.read()
    try:
        text_data = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV must be UTF-8 encoded")
    res = import_customers_csv(db, b.id, text_data, commit=False)
    if res["created"] > 0:
        try:
            enforce_entitlement(db, platform_db, b, "customers", increment=0)
        except HTTPException:
            db.rollback()
            raise
    db.commit()
    log_audit(db, b.id, actor, "DATA_IMPORTED", "CUSTOMER", None, f"Imported customers CSV: {res['created']} created, {res['skipped']} skipped", commit=True)
    return res


@app.post("/api/settings/data/import/products")
async def import_products_endpoint(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(RequirePermission("settings.manage")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    actor = ctx.user
    b = ctx.business
    enforce_entitlement(db, platform_db, b, "products", increment=0)
    raw = await file.read()
    try:
        text_data = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV must be UTF-8 encoded")
    res = import_products_csv(db, b.id, text_data, commit=False)
    if res["created"] > 0:
        try:
            enforce_entitlement(db, platform_db, b, "products", increment=0)
        except HTTPException:
            db.rollback()
            raise
    db.commit()
    log_audit(db, b.id, actor, "DATA_IMPORTED", "PRODUCT", None, f"Imported products CSV: {res['created']} created, {res['skipped']} skipped", commit=True)
    return res


@app.get("/api/settings/audit-logs")
def list_audit_logs(
    entity_type: str = "",
    action: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=5, le=100),
    ctx: TenantContext = Depends(RequirePermission("audit_logs.read")),
    db: Session = Depends(get_db),
):
    b = ctx.business
    aq = db.query(AuditLog).filter_by(business_id=b.id)
    if entity_type.strip():
        aq = aq.filter(AuditLog.entity_type == entity_type.strip().upper())
    if action.strip():
        aq = aq.filter(AuditLog.action.ilike(f"%{action.strip()}%"))
    total = aq.count()
    rows = aq.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "user_email": r.user_email,
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "details": r.details,
                "previous_values": r.previous_values,
                "new_values": r.new_values,
                "ip_address": r.ip_address,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@app.post("/api/settings/feedback")
def submit_feedback(
    data: FeedbackIn,
    ctx: TenantContext = Depends(RequirePermission("dashboard.read")),
    db: Session = Depends(get_db),
    platform_db: Session = Depends(get_platform_db),
):
    if ctx.is_support_mode:
        raise HTTPException(403, "Read-only Support Mode cannot submit tenant feedback")
    user = ctx.user
    b = ctx.business
    entry = FeedbackEntry(
        app_business_id=b.id,
        app_user_id=user.id,
        user_email=user.email,
        business_name=b.name,
        category=data.category.strip(),
        rating=data.rating,
        subject=data.subject.strip(),
        message=data.message.strip(),
    )
    platform_db.add(entry)
    platform_db.commit()
    platform_db.refresh(entry)
    log_audit(db, b.id, user, "FEEDBACK_SUBMITTED", "FEEDBACK", entry.id, f"[{data.category}] {data.subject}", commit=True)
    support_email = get_settings().support_email
    send_email_best_effort(
        support_email,
        f"[Jobills Feedback] {data.subject} ({data.rating}/5)",
        f"<p><strong>From:</strong> {user.full_name} ({user.email}) — {b.name}</p><p><strong>Category:</strong> {data.category} · <strong>Rating:</strong> {data.rating}/5</p><p>{data.message}</p>",
        f"From: {user.full_name} ({user.email}) - {b.name}\nCategory: {data.category} ({data.rating}/5)\n\n{data.message}",
    )
    return {"id": entry.id, "submitted": True}


@app.get("/api/settings/feedback")
def list_my_feedback(
    ctx: TenantContext = Depends(RequirePermission("dashboard.read")),
    platform_db: Session = Depends(get_platform_db),
):
    b = ctx.business
    rows = (
        platform_db.query(FeedbackEntry)
        .filter_by(app_business_id=b.id)
        .order_by(FeedbackEntry.id.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": r.id,
            "category": r.category,
            "rating": r.rating,
            "subject": r.subject,
            "message": r.message,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# AI Business Advisor (Exact SQL Product Analytics + Hindsight Cloud Memory)
# ---------------------------------------------------------------------------

from pydantic import BaseModel as _AdvisorBaseModel, Field as _AdvisorField
from app.services.insights import (
    build_product_insights as _build_product_insights,
    format_snapshot_for_hindsight as _format_snapshot_for_hindsight,
)
from app.services.hindsight_service import (
    ask_advisor as _ask_advisor,
    hindsight_bank_id as _hindsight_bank_id,
    is_hindsight_configured as _is_hindsight_configured,
    retain_memory as _retain_memory,
)


class _AdvisorAskIn(_AdvisorBaseModel):
    question: str = _AdvisorField(..., min_length=1, max_length=1000)
    financial_year: str | None = None
    from_date: date | None = None
    to_date: date | None = None
    history: list[dict[str, str]] | None = None


class _AdvisorNoteIn(_AdvisorBaseModel):
    note: str = _AdvisorField(..., min_length=3, max_length=1000)


@app.get("/api/insights/products")
def get_product_insights_endpoint(
    financial_year: str | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    ctx: TenantContext = Depends(RequirePermission("reports.read")),
    db: Session = Depends(get_db),
):
    data = _build_product_insights(
        db,
        ctx.business,
        financial_year=financial_year,
        from_date=from_date,
        to_date=to_date,
    )
    data["hindsight_configured"] = _is_hindsight_configured()
    data["bank_id"] = _hindsight_bank_id(ctx.business.id)
    return data


@app.post("/api/insights/ask")
def ask_advisor_endpoint(
    payload: _AdvisorAskIn,
    ctx: TenantContext = Depends(RequirePermission("reports.read")),
    db: Session = Depends(get_db),
):
    insights = _build_product_insights(
        db,
        ctx.business,
        financial_year=payload.financial_year,
        from_date=payload.from_date,
        to_date=payload.to_date,
    )
    return _ask_advisor(ctx.business, payload.question, insights, history=payload.history)


@app.post("/api/insights/sync")
def sync_insights_to_hindsight(
    financial_year: str | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    ctx: TenantContext = Depends(RequirePermission("reports.read")),
    db: Session = Depends(get_db),
):
    insights = _build_product_insights(
        db,
        ctx.business,
        financial_year=financial_year,
        from_date=from_date,
        to_date=to_date,
    )
    snapshot = _format_snapshot_for_hindsight(ctx.business.name, insights)
    result = _retain_memory(
        ctx.business,
        snapshot,
        metadata={
            "source": "jobills_snapshot",
            "period": insights["period_label"],
            "invoice_count": insights["invoice_count"],
        },
    )
    if not result["ok"]:
        raise HTTPException(
            503 if result.get("configured") else 400,
            result.get("error") or "Failed to sync snapshot to Hindsight.",
        )
    return {
        "synced": True,
        "period_label": insights["period_label"],
        "invoice_count": insights["invoice_count"],
        "bank_id": result["bank_id"],
    }


@app.post("/api/insights/remember")
def remember_business_note_endpoint(
    payload: _AdvisorNoteIn,
    ctx: TenantContext = Depends(RequirePermission("reports.read")),
):
    result = _retain_memory(
        ctx.business,
        payload.note.strip(),
        metadata={"source": "owner_note"},
    )
    if not result["ok"]:
        raise HTTPException(
            503 if result.get("configured") else 400,
            result.get("error") or "Failed to save note to Hindsight.",
        )
    return {"saved": True, "bank_id": result["bank_id"]}
