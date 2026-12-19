import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Activity,
  Building2,
  Clock,
  CreditCard,
  Database,
  History,
  Mail,
  Search,
  Settings,
  Shield,
  Users,
} from 'lucide-react';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';

type DevTab = 'businesses' | 'users' | 'subscriptions' | 'jobs' | 'monitoring' | 'backups' | 'settings';

interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

interface OverviewPayload {
  businesses: { total: number; active: number; suspended: number; archived: number };
  users: { total: number; active: number; developers: number };
  subscriptions: Record<string, number>;
  active_support_sessions: number;
  stored_backups: number;
  emails_24h: { sent: number; failed: number };
  errors_24h: number;
}

interface BusinessRow {
  id: number;
  name: string;
  gstin: string | null;
  state: string;
  status: 'ACTIVE' | 'SUSPENDED' | 'ARCHIVED';
  suspended_reason: string | null;
  owner_email: string;
  member_count: number;
  invoice_count: number;
  customer_count: number;
  product_count: number;
  subscription_status: string;
  plan_code: string | null;
  last_backup_at: string | null;
}

interface BusinessDetail {
  id: number;
  name: string;
  gstin: string | null;
  address: string;
  city: string | null;
  state: string;
  state_code: string;
  phone: string | null;
  email: string | null;
  business_type: string | null;
  status: string;
  suspended_reason: string | null;
  owner_email: string;
  created_at: string | null;
  counts: { invoices: number; customers: number; products: number; backups: number };
  settings_summary: { active_financial_year: string | null; invoice_prefix: string | null; auto_backup_enabled: boolean; last_backup_at: string | null };
  latest_backup: { label: string; checksum_sha256: string; encrypted: boolean; size_bytes: number; created_at: string | null } | null;
  subscription: { plan_code: string; plan_name: string; status: string; trial_ends_at: string | null; current_period_end: string | null } | null;
  members: { membership_id: number; user_id: number; email: string; full_name: string; role: string; status: string }[];
}

interface UserRow {
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_developer: boolean;
  auth_provider: string;
  email_verified: boolean;
  active: boolean;
  memberships: { business_id: number; business_name: string; role: string; status: string }[];
  last_login_at: string | null;
}

interface PlanRow {
  id: number;
  code: string;
  name: string;
  description?: string | null;
  price_inr_monthly: string;
  price_inr_yearly: string;
  trial_days: number;
  grace_period_days: number;
  max_users: number | null;
  max_invoices_per_month: number | null;
  max_customers: number | null;
  max_products: number | null;
  max_storage_mb: number | null;
  features_json: string;
  active: boolean;
}

interface SubscriptionRow {
  id: number;
  business_id: number;
  business_name: string;
  business_status: string;
  plan_code: string;
  plan_name: string;
  status: string;
  billing_cycle?: 'MONTHLY' | 'ANNUAL' | string;
  effective_price_inr?: string;
  price_inr_monthly?: string;
  price_inr_yearly?: string;
  trial_ends_at: string | null;
  current_period_end: string | null;
  grace_ends_at?: string | null;
  usage?: {
    invoices_this_month: number;
    users_effective: number;
    customers: number;
    products: number;
    storage_mb: number;
  };
  limits?: {
    max_users?: number | null;
    max_invoices_per_month?: number | null;
    max_customers?: number | null;
    max_products?: number | null;
    max_storage_mb?: number | null;
  };
}

interface SystemHealthPayload {
  api_status: string;
  app_db: { connected: boolean; latency_ms: number | null; dialect: string };
  platform_db: { connected: boolean; latency_ms: number | null; separate: boolean };
  email_service: { configured: boolean; provider: string };
  google_oauth_enabled: boolean;
  recent_errors: { id: number; source: string; path: string | null; status_code: number; error_type: string; summary: string; created_at: string | null }[];
  recent_failed_logins: { id: number; email: string; ip_address: string | null; failure_reason: string | null; created_at: string | null }[];
}

interface EmailLogRow {
  id: number;
  business_id: number | null;
  event_type: string;
  recipient_email: string;
  provider: string;
  status: string;
  error_summary: string | null;
  created_at: string | null;
}

interface AuditLogRow {
  id: number;
  actor_email: string;
  actor_role: string | null;
  target_business_id: number | null;
  action: string;
  entity_type: string;
  details: string;
  ip_address: string | null;
  created_at: string | null;
}

interface SupportSessionRow {
  id: number;
  business_id: number;
  business_name: string;
  developer_email: string;
  reason: string;
  expires_at: string;
  revoked_at: string | null;
  active: boolean;
}

interface BackupRow {
  business_id: number;
  business_name: string;
  business_status: string;
  auto_backup_enabled: boolean;
  last_backup_at: string | null;
  stored_snapshots: number;
  latest_label: string | null;
  latest_checksum_sha256: string | null;
  latest_encrypted: boolean | null;
  latest_size_bytes: number | null;
}

interface PlatformSettingsPayload {
  registration_enabled: boolean;
  google_signin_enabled: boolean;
  default_invite_expiry_hours: number;
  default_support_session_minutes: number;
  maintenance_banner: string;
  payment_upi_id?: string;
  payment_upi_name?: string;
  env_status: Record<string, boolean>;
}

const fmtDate = (iso: string | null | undefined) => {
  if (!iso) return '-';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('en-IN');
};

export function DeveloperConsolePage({ Shell }: { Shell: React.ComponentType<{ children: React.ReactNode }> }) {
  const nav = useNavigate();
  const { user, refreshAuth } = useAuth();
  const [tab, setTab] = useState<DevTab>('businesses');
  const [overview, setOverview] = useState<OverviewPayload | null>(null);
  const [health, setHealth] = useState<SystemHealthPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  // Businesses state
  const [bizSearch, setBizSearch] = useState('');
  const [bizStatus, setBizStatus] = useState('');
  const [bizPage, setBizPage] = useState(1);
  const [businesses, setBusinesses] = useState<Paged<BusinessRow>>({ items: [], total: 0, page: 1, page_size: 20 });
  const [bizDetail, setBizDetail] = useState<BusinessDetail | null>(null);

  // Support Mode Modal
  const [supportModalBiz, setSupportModalBiz] = useState<{ id: number; name: string } | null>(null);
  const [supportReason, setSupportReason] = useState('');
  const [supportMinutes, setSupportMinutes] = useState(30);
  const [suspendModalBiz, setSuspendModalBiz] = useState<BusinessRow | null>(null);
  const [suspendReason, setSuspendReason] = useState('');
  const [devGrantModalUser, setDevGrantModalUser] = useState<UserRow | null>(null);
  const [devGrantNotes, setDevGrantNotes] = useState('');

  // Users state
  const [userSearch, setUserSearch] = useState('');
  const [userRole, setUserRole] = useState('');
  const [userPage, setUserPage] = useState(1);
  const [users, setUsers] = useState<Paged<UserRow>>({ items: [], total: 0, page: 1, page_size: 20 });

  // Subscriptions state
  const [subSearch, setSubSearch] = useState('');
  const [subStatus, setSubStatus] = useState('');
  const [subPage, setSubPage] = useState(1);
  const [subs, setSubs] = useState<Paged<SubscriptionRow> & { plans: PlanRow[]; history: any[]; payment_requests?: any[] }>({ items: [], plans: [], history: [], payment_requests: [], total: 0, page: 1, page_size: 20 });
  const [editSubRow, setEditSubRow] = useState<SubscriptionRow | null>(null);
  const [subForm, setSubForm] = useState({ plan_code: 'FREE_LEGACY', status: 'LEGACY_EXEMPT', billing_cycle: 'MONTHLY', trial_ends_at: '', current_period_end: '', grace_ends_at: '', notes: '' });
  const [transitionSubRow, setTransitionSubRow] = useState<SubscriptionRow | null>(null);
  const [transitionForm, setTransitionForm] = useState({
    action: 'start_trial',
    plan_code: 'FREE_LEGACY',
    billing_cycle: 'MONTHLY',
    trial_days: '14',
    period_days: '30',
    grace_days: '7',
    payment_reference: '',
    notes: '',
  });
  const [planModalOpen, setPlanModalOpen] = useState(false);
  const [planForm, setPlanForm] = useState({
    code: '',
    name: '',
    description: '',
    price_inr_monthly: '0',
    price_inr_yearly: '0',
    trial_days: '14',
    grace_period_days: '7',
    max_users: '',
    max_invoices_per_month: '',
    max_customers: '',
    max_products: '',
    max_storage_mb: '',
    feature_backups: true,
    feature_reports: true,
    active: true,
  });

  // Monitoring & Email Logs
  const [emailSearch, setEmailSearch] = useState('');
  const [emailEvent, setEmailEvent] = useState('');
  const [emailStatus, setEmailStatus] = useState('');
  const [emailPage, setEmailPage] = useState(1);
  const [emailLogs, setEmailLogs] = useState<Paged<EmailLogRow>>({ items: [], total: 0, page: 1, page_size: 25 });

  // Backups & Support Sessions
  const [bkpSearch, setBkpSearch] = useState('');
  const [bkpPage, setBkpPage] = useState(1);
  const [backups, setBackups] = useState<Paged<BackupRow>>({ items: [], total: 0, page: 1, page_size: 20 });
  const [supportPage, setSupportPage] = useState(1);
  const [supportSessions, setSupportSessions] = useState<Paged<SupportSessionRow>>({ items: [], total: 0, page: 1, page_size: 20 });

  // Background Jobs & Notification Outbox
  const [jobFilterKey, setJobFilterKey] = useState('');
  const [jobsPage, setJobsPage] = useState(1);
  const [jobsData, setJobsData] = useState<{
    jobs: {
      job_key: string;
      name: string;
      job_type: string;
      description: string;
      cron_expression: string;
      interval_minutes: number;
      timezone: string;
      is_paused: boolean;
      max_retries: number;
      last_run_at: string | null;
      next_run_at: string | null;
      last_status: string;
      last_duration_ms: number | null;
      last_error: string | null;
      retry_count: number;
      is_locked: boolean;
    }[];
    history: Paged<{
      id: number;
      job_key: string;
      trigger_source: string;
      status: string;
      attempt: number;
      max_retries: number;
      started_at: string | null;
      finished_at: string | null;
      duration_ms: number | null;
      summary: Record<string, any> | null;
      error_message: string | null;
      next_retry_at: string | null;
    }>;
    outbox_summary: { pending_or_retrying: number; sent: number; failed_permanent: number };
    outbox: {
      id: number;
      business_id: number | null;
      notification_type: string;
      recipient_email: string;
      subject: string;
      status: string;
      attempt_count: number;
      max_attempts: number;
      next_retry_at: string | null;
      last_error: string | null;
      created_at: string | null;
      sent_at: string | null;
    }[];
  }>({ jobs: [], history: { items: [], total: 0, page: 1, page_size: 25 }, outbox_summary: { pending_or_retrying: 0, sent: 0, failed_permanent: 0 }, outbox: [] });

  // Audit, Feedback & Platform Settings
  const [auditSearch, setAuditSearch] = useState('');
  const [auditPage, setAuditPage] = useState(1);
  const [auditLogs, setAuditLogs] = useState<Paged<AuditLogRow>>({ items: [], total: 0, page: 1, page_size: 25 });
  const [feedback, setFeedback] = useState<{ id: number; business_name: string; user_email: string; category: string; rating: number; subject: string; message: string; created_at: string | null }[]>([]);
  const [platSettings, setPlatSettings] = useState<PlatformSettingsPayload | null>(null);

  const loadHeader = async () => {
    const [ov, hl, cfg] = await Promise.all([
      api<OverviewPayload>('/api/developer/overview'),
      api<SystemHealthPayload>('/api/developer/system-health'),
      api<PlatformSettingsPayload>('/api/developer/settings'),
    ]);
    setOverview(ov);
    setHealth(hl);
    setPlatSettings(cfg);
    setSupportMinutes(cfg.default_support_session_minutes || 30);
  };

  const loadBusinesses = async (p = bizPage) => {
    const q = new URLSearchParams({ page: String(p), page_size: '20' });
    if (bizSearch.trim()) q.set('search', bizSearch.trim());
    if (bizStatus) q.set('status', bizStatus);
    setBusinesses(await api<Paged<BusinessRow>>(`/api/developer/businesses?${q}`));
  };

  const loadUsers = async (p = userPage) => {
    const q = new URLSearchParams({ page: String(p), page_size: '20' });
    if (userSearch.trim()) q.set('search', userSearch.trim());
    if (userRole) q.set('role', userRole);
    setUsers(await api<Paged<UserRow>>(`/api/developer/users?${q}`));
  };

  const loadSubscriptions = async (p = subPage) => {
    const q = new URLSearchParams({ page: String(p), page_size: '20' });
    if (subSearch.trim()) q.set('search', subSearch.trim());
    if (subStatus) q.set('status', subStatus);
    setSubs(await api(`/api/developer/subscriptions?${q}`));
  };

  const loadEmailLogs = async (p = emailPage) => {
    const q = new URLSearchParams({ page: String(p), page_size: '25' });
    if (emailSearch.trim()) q.set('search', emailSearch.trim());
    if (emailEvent) q.set('event_type', emailEvent);
    if (emailStatus) q.set('status', emailStatus);
    setEmailLogs(await api<Paged<EmailLogRow>>(`/api/developer/email-logs?${q}`));
  };

  const loadBackupsAndSupport = async (bp = bkpPage, sp = supportPage) => {
    const qB = new URLSearchParams({ page: String(bp), page_size: '20' });
    if (bkpSearch.trim()) qB.set('search', bkpSearch.trim());
    const [bRes, sRes] = await Promise.all([
      api<Paged<BackupRow>>(`/api/developer/backups?${qB}`),
      api<Paged<SupportSessionRow>>(`/api/developer/support-sessions?page=${sp}&page_size=20`),
    ]);
    setBackups(bRes);
    setSupportSessions(sRes);
  };

  const loadJobs = async (jp = jobsPage, jKey = jobFilterKey) => {
    const q = new URLSearchParams({ page: String(jp), page_size: '25' });
    if (jKey) q.set('job_key', jKey);
    setJobsData(await api(`/api/developer/jobs?${q}`));
  };

  const loadAuditAndFeedback = async (ap = auditPage) => {
    const qA = new URLSearchParams({ page: String(ap), page_size: '25' });
    if (auditSearch.trim()) qA.set('search', auditSearch.trim());
    const [aRes, legacyRes] = await Promise.all([
      api<Paged<AuditLogRow>>(`/api/developer/audit-logs?${qA}`),
      api<{ feedback: typeof feedback }>('/api/developer/accounts'),
    ]);
    setAuditLogs(aRes);
    setFeedback(legacyRes.feedback || []);
  };

  useEffect(() => {
    setLoading(true);
    Promise.all([loadHeader(), loadBusinesses(1)])
      .catch((e) => setErr((e as Error).message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    setErr('');
    if (tab === 'businesses') void loadBusinesses(bizPage).catch((e) => setErr((e as Error).message));
    else if (tab === 'users') void loadUsers(userPage).catch((e) => setErr((e as Error).message));
    else if (tab === 'subscriptions') void loadSubscriptions(subPage).catch((e) => setErr((e as Error).message));
    else if (tab === 'jobs') void loadJobs(jobsPage, jobFilterKey).catch((e) => setErr((e as Error).message));
    else if (tab === 'monitoring') {
      void Promise.all([loadHeader(), loadEmailLogs(emailPage)]).catch((e) => setErr((e as Error).message));
    } else if (tab === 'backups') void loadBackupsAndSupport(bkpPage, supportPage).catch((e) => setErr((e as Error).message));
    else if (tab === 'settings') {
      void Promise.all([loadHeader(), loadAuditAndFeedback(auditPage)]).catch((e) => setErr((e as Error).message));
    }
  }, [tab]);

  const toggleBusinessStatus = async (b: BusinessRow) => {
    if (b.status === 'ACTIVE') {
      setSuspendModalBiz(b);
      setSuspendReason('Administrative suspension');
      return;
    }
    setMsg('');
    setErr('');
    try {
      await api(`/api/developer/businesses/${b.id}/status`, {
        method: 'POST',
        body: JSON.stringify({ status: 'ACTIVE', reason: null }),
      });
      setMsg(`${b.name} is now ACTIVE.`);
      await Promise.all([loadHeader(), loadBusinesses(bizPage)]);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const confirmSuspendBusiness = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!suspendModalBiz || !suspendReason.trim()) return;
    setMsg('');
    setErr('');
    try {
      await api(`/api/developer/businesses/${suspendModalBiz.id}/status`, {
        method: 'POST',
        body: JSON.stringify({ status: 'SUSPENDED', reason: suspendReason.trim() }),
      });
      setMsg(`${suspendModalBiz.name} is now SUSPENDED.`);
      setSuspendModalBiz(null);
      setSuspendReason('');
      await Promise.all([loadHeader(), loadBusinesses(bizPage)]);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const openBizDetails = async (businessId: number) => {
    setErr('');
    try {
      setBizDetail(await api<BusinessDetail>(`/api/developer/businesses/${businessId}`));
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const startSupportSession = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supportModalBiz) return;
    setErr('');
    try {
      const res = await api<{ id: number; business_id: number }>('/api/developer/support-sessions', {
        method: 'POST',
        body: JSON.stringify({ business_id: supportModalBiz.id, reason: supportReason, duration_minutes: supportMinutes }),
      });
      localStorage.setItem('dev_support_session_id', String(res.id));
      localStorage.setItem('dev_business_id', String(res.business_id));
      localStorage.setItem('dev_business_name', supportModalBiz.name);
      await refreshAuth();
      setSupportModalBiz(null);
      setSupportReason('');
      nav('/dashboard');
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const toggleUserActive = async (u: UserRow) => {
    if (!window.confirm(`${u.active ? 'Disable' : 'Enable'} user account ${u.email}?`)) return;
    setMsg('');
    setErr('');
    try {
      const res = await api<{ id: number; active: boolean }>(`/api/developer/users/${u.id}/toggle-active`, { method: 'POST' });
      setMsg(`${u.email} is now ${res.active ? 'Active' : 'Disabled'}.`);
      await Promise.all([loadHeader(), loadUsers(userPage)]);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const toggleDeveloperGrant = (u: UserRow) => {
    setDevGrantModalUser(u);
    setDevGrantNotes(u.is_developer ? 'Access review' : 'Authorized platform administrator');
  };

  const confirmDeveloperGrant = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!devGrantModalUser) return;
    const grant = !devGrantModalUser.is_developer;
    setMsg('');
    setErr('');
    try {
      await api(`/api/developer/users/${devGrantModalUser.id}/platform-admin`, {
        method: 'POST',
        body: JSON.stringify({ grant, notes: devGrantNotes.trim() || null }),
      });
      setMsg(`${grant ? 'Granted' : 'Revoked'} Developer access for ${devGrantModalUser.email}.`);
      setDevGrantModalUser(null);
      setDevGrantNotes('');
      await Promise.all([loadHeader(), loadUsers(userPage)]);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const saveSubscription = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editSubRow) return;
    setMsg('');
    setErr('');
    try {
      await api(`/api/developer/businesses/${editSubRow.business_id}/subscription`, {
        method: 'PUT',
        body: JSON.stringify({
          plan_code: subForm.plan_code,
          status: subForm.status,
          billing_cycle: subForm.billing_cycle,
          trial_ends_at: subForm.trial_ends_at || null,
          current_period_end: subForm.current_period_end || null,
          grace_ends_at: subForm.grace_ends_at || null,
          notes: subForm.notes || null,
        }),
      });
      setMsg(`Updated subscription for ${editSubRow.business_name}.`);
      setEditSubRow(null);
      await Promise.all([loadHeader(), loadSubscriptions(subPage)]);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const runLifecycleTransition = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!transitionSubRow) return;
    setMsg('');
    setErr('');
    try {
      const res = await api<{ business_id: number; status: string; plan?: { code?: string }; plan_code?: string }>(
        `/api/developer/businesses/${transitionSubRow.business_id}/subscription/transition`,
        {
          method: 'POST',
          body: JSON.stringify({
            action: transitionForm.action,
            plan_code: transitionForm.plan_code || null,
            billing_cycle: transitionForm.billing_cycle || null,
            trial_days: transitionForm.trial_days ? Number(transitionForm.trial_days) : null,
            period_days: transitionForm.period_days ? Number(transitionForm.period_days) : null,
            grace_days: transitionForm.grace_days ? Number(transitionForm.grace_days) : null,
            payment_reference: transitionForm.payment_reference || null,
            notes: transitionForm.notes || null,
          }),
        },
      );
      setMsg(`${transitionSubRow.business_name} transitioned to ${res.status} (${res.plan?.code ?? res.plan_code ?? transitionForm.plan_code}).`);
      setTransitionSubRow(null);
      await Promise.all([loadHeader(), loadSubscriptions(subPage)]);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const runLifecycleSweep = async () => {
    setMsg('');
    setErr('');
    try {
      const res = await api<{ evaluated?: number; processed?: number; transitioned: number }>('/api/developer/subscriptions/process-lifecycle', {
        method: 'POST',
      });
      setMsg(`Lifecycle sweep complete: checked ${res.evaluated ?? res.processed ?? 0} businesses, transitioned ${res.transitioned}.`);
      await Promise.all([loadHeader(), loadSubscriptions(subPage)]);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const reviewPaymentRequest = async (reqId: number, decision: 'APPROVE' | 'REJECT') => {
    setMsg('');
    setErr('');
    try {
      const res = await api<{ status: string; plan_code: string; billing_cycle: string }>(
        `/api/developer/subscription-requests/${reqId}/review`,
        {
          method: 'POST',
          body: JSON.stringify({
            decision,
            review_notes: decision === 'APPROVE' ? 'Payment verified and plan activated.' : 'Payment reference could not be verified.',
          }),
        },
      );
      setMsg(`Payment request #${reqId} ${res.status} (${res.plan_code} · ${res.billing_cycle}).`);
      await Promise.all([loadHeader(), loadSubscriptions(subPage)]);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const savePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/developer/subscription-plans', {
        method: 'POST',
        body: JSON.stringify({
          code: planForm.code,
          name: planForm.name,
          description: planForm.description || null,
          price_inr_monthly: Number(planForm.price_inr_monthly || 0),
          price_inr_yearly: Number(planForm.price_inr_yearly || 0),
          trial_days: Number(planForm.trial_days || 14),
          grace_period_days: Number(planForm.grace_period_days || 7),
          max_users: planForm.max_users ? Number(planForm.max_users) : null,
          max_invoices_per_month: planForm.max_invoices_per_month ? Number(planForm.max_invoices_per_month) : null,
          max_customers: planForm.max_customers ? Number(planForm.max_customers) : null,
          max_products: planForm.max_products ? Number(planForm.max_products) : null,
          max_storage_mb: planForm.max_storage_mb ? Number(planForm.max_storage_mb) : null,
          features_json: JSON.stringify({ backups: planForm.feature_backups, reports: planForm.feature_reports }),
          active: planForm.active,
        }),
      });
      setMsg(`Saved subscription plan ${planForm.code.toUpperCase()}.`);
      setPlanModalOpen(false);
      await loadSubscriptions(subPage);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const revokeSupport = async (id: number) => {
    setMsg('');
    setErr('');
    try {
      await api(`/api/developer/support-sessions/${id}/revoke`, { method: 'POST' });
      setMsg(`Support session #${id} revoked.`);
      await Promise.all([loadHeader(), loadBackupsAndSupport(bkpPage, supportPage)]);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const runJobNow = async (jobKey: string, action: 'run' | 'retry' | 'pause' | 'resume') => {
    setMsg('');
    setErr('');
    try {
      const res = await api<any>(`/api/developer/jobs/${jobKey}/${action}`, { method: 'POST' });
      setMsg(
        action === 'pause'
          ? `Job '${jobKey}' paused.`
          : action === 'resume'
            ? `Job '${jobKey}' resumed.`
            : `Job '${jobKey}' (${action}) -> ${res.status || 'DONE'}.`,
      );
      await loadJobs(jobsPage, jobFilterKey);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const retryOutbox = async (id: number) => {
    setMsg('');
    setErr('');
    try {
      const res = await api<{ status: string }>(`/api/developer/notifications/outbox/${id}/retry`, { method: 'POST' });
      setMsg(`Outbox notification #${id} -> ${res.status}.`);
      await loadJobs(jobsPage, jobFilterKey);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const savePlatformSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!platSettings) return;
    setMsg('');
    setErr('');
    try {
      const updated = await api<PlatformSettingsPayload>('/api/developer/settings', {
        method: 'PUT',
        body: JSON.stringify({
          registration_enabled: platSettings.registration_enabled,
          google_signin_enabled: platSettings.google_signin_enabled,
          default_invite_expiry_hours: Number(platSettings.default_invite_expiry_hours),
          default_support_session_minutes: Number(platSettings.default_support_session_minutes),
          maintenance_banner: platSettings.maintenance_banner,
          payment_upi_id: platSettings.payment_upi_id ?? '',
          payment_upi_name: platSettings.payment_upi_name ?? 'Jobills',
        }),
      });
      setPlatSettings(updated);
      setMsg('Platform settings saved and audited.');
      await loadAuditAndFeedback(auditPage);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  return (
    <Shell>
      <header>
        <div>
          <h1 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Shield size={22} /> Developer Console
          </h1>
          <p>Platform administration, subscriptions, health monitoring, audit logs, and read-only support access.</p>
        </div>
      </header>

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}
      {loading && <div className="card" style={{ marginBottom: 18 }}><p style={{ margin: 0 }}>Loading Developer Console...</p></div>}

      <div className="summary-strip" style={{ marginBottom: 18 }}>
        <div className="summary-box">
          <span>Businesses</span>
          <strong>
            {overview?.businesses.total ?? 0} ({overview?.businesses.active ?? 0} active · {overview?.businesses.suspended ?? 0} suspended)
          </strong>
        </div>
        <div className="summary-box">
          <span>Platform Users</span>
          <strong>{overview?.users.total ?? 0} ({overview?.users.developers ?? 0} Dev)</strong>
        </div>
        <div className="summary-box">
          <span>API / DB Health</span>
          <strong style={{ color: health?.app_db.connected && health?.platform_db.connected ? '#15803d' : '#b42318' }}>
            {health?.app_db.connected ? `Healthy (${health.app_db.latency_ms ?? 0}ms)` : 'Checking'}
          </strong>
        </div>
        <div className="summary-box">
          <span>Emails (24h)</span>
          <strong>{overview?.emails_24h.sent ?? 0} sent · {overview?.emails_24h.failed ?? 0} failed</strong>
        </div>
        <div className="summary-box">
          <span>Errors (24h) / Support</span>
          <strong>{overview?.errors_24h ?? 0} err · {overview?.active_support_sessions ?? 0} support</strong>
        </div>
      </div>

      <div className="period-pills" style={{ marginBottom: 18, flexWrap: 'wrap' }}>
        {([
          ['businesses', 'Businesses', Building2],
          ['users', 'Users & Access', Users],
          ['subscriptions', 'Subscriptions', CreditCard],
          ['jobs', 'Background Jobs', Clock],
          ['monitoring', 'Monitoring & Email Logs', Activity],
          ['backups', 'Backups & Support', Database],
          ['settings', 'Audit & Settings', Settings],
        ] as const).map(([key, label, Icon]) => (
          <button
            key={key}
            type="button"
            className={`period-pill ${tab === key ? 'active' : ''}`}
            onClick={() => setTab(key)}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <Icon size={14} /> {label}
          </button>
        ))}
      </div>

      {/* TAB 1: BUSINESSES */}
      {tab === 'businesses' && (
        <div className="card">
          <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
            <h2 style={{ margin: 0 }}>Registered Businesses ({businesses.total})</h2>
            <div className="row-gap">
              <div className="settings-search-wrap" style={{ width: 220 }}>
                <Search size={14} />
                <input
                  value={bizSearch}
                  onChange={(e) => setBizSearch(e.target.value)}
                  placeholder="Search name, GSTIN, state"
                />
              </div>
              <select
                value={bizStatus}
                onChange={(e) => setBizStatus(e.target.value)}
                style={{ width: 140, margin: 0 }}
              >
                <option value="">All Statuses</option>
                <option value="ACTIVE">ACTIVE</option>
                <option value="SUSPENDED">SUSPENDED</option>
                <option value="ARCHIVED">ARCHIVED</option>
              </select>
              <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => { setBizPage(1); void loadBusinesses(1); }}>
                Apply
              </button>
            </div>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Business</th>
                  <th>Owner</th>
                  <th>Usage</th>
                  <th>Plan / Status</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {businesses.items.map((b) => (
                  <tr key={b.id}>
                    <td>#{b.id}</td>
                    <td>
                      <strong>{b.name}</strong>
                      <br /><small className="muted-note">{b.gstin || 'Unregistered'} · {b.state}</small>
                    </td>
                    <td>{b.owner_email}</td>
                    <td>{b.invoice_count} inv · {b.customer_count} cust · {b.member_count} team</td>
                    <td>{b.plan_code || 'NONE'} · {b.subscription_status}</td>
                    <td><span className={`badge ${b.status === 'ACTIVE' ? 'badge-paid' : 'badge-muted'}`}>{b.status}</span></td>
                    <td>
                      <div className="row-gap">
                        <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void openBizDetails(b.id)}>
                          Metadata
                        </button>
                        <button
                          type="button"
                          className="secondary"
                          style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                          onClick={() => { setSupportModalBiz({ id: b.id, name: b.name }); setSupportReason(''); }}
                        >
                          Inspect (Read-Only)
                        </button>
                        {b.status !== 'ARCHIVED' && (
                          <button type="button" className="plain" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void toggleBusinessStatus(b)}>
                            {b.status === 'ACTIVE' ? 'Suspend' : 'Activate'}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {businesses.items.length === 0 && (
                  <tr><td colSpan={7} className="muted-note">No businesses matched the filter.</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="row-gap" style={{ marginTop: 12 }}>
            <button type="button" className="secondary" disabled={bizPage <= 1} onClick={() => { const p = bizPage - 1; setBizPage(p); void loadBusinesses(p); }}>Previous</button>
            <span className="muted-note">Page {businesses.page} of {Math.max(1, Math.ceil(businesses.total / businesses.page_size))}</span>
            <button type="button" className="secondary" disabled={bizPage * businesses.page_size >= businesses.total} onClick={() => { const p = bizPage + 1; setBizPage(p); void loadBusinesses(p); }}>Next</button>
          </div>
        </div>
      )}

      {/* TAB 2: USERS */}
      {tab === 'users' && (
        <div className="card">
          <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
            <h2 style={{ margin: 0 }}>Platform Users ({users.total})</h2>
            <div className="row-gap">
              <div className="settings-search-wrap" style={{ width: 220 }}>
                <Search size={14} />
                <input value={userSearch} onChange={(e) => setUserSearch(e.target.value)} placeholder="Search email or name" />
              </div>
              <select value={userRole} onChange={(e) => setUserRole(e.target.value)} style={{ width: 150, margin: 0 }}>
                <option value="">All Roles</option>
                <option value="DEVELOPER">DEVELOPER</option>
                <option value="ADMIN">ADMIN</option>
                <option value="ACCOUNTANT">ACCOUNTANT</option>
              </select>
              <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => { setUserPage(1); void loadUsers(1); }}>Apply</button>
            </div>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead>
                <tr>
                  <th>Name / Email</th>
                  <th>Role</th>
                  <th>Memberships</th>
                  <th>Provider</th>
                  <th>Last Login</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {users.items.map((u) => (
                  <tr key={u.id}>
                    <td><strong>{u.full_name}</strong><br /><small className="muted-note">{u.email}</small></td>
                    <td><span className={`badge ${u.is_developer ? 'badge-invoice' : 'badge-muted'}`}>{u.role}</span></td>
                    <td>{u.memberships.length ? u.memberships.map((m) => `${m.business_name} (${m.role})`).join(', ') : '-'}</td>
                    <td>{u.auth_provider} {u.email_verified ? '· Verified' : ''}</td>
                    <td>{fmtDate(u.last_login_at)}</td>
                    <td><span className={`badge ${u.active ? 'badge-paid' : 'badge-muted'}`}>{u.active ? 'Active' : 'Disabled'}</span></td>
                    <td>
                      <div className="row-gap">
                        {u.id !== user?.id && (
                          <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void toggleDeveloperGrant(u)}>
                            {u.is_developer ? 'Revoke Dev' : 'Grant Dev'}
                          </button>
                        )}
                        {!u.is_developer && u.id !== user?.id && (
                          <button type="button" className="plain" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void toggleUserActive(u)}>
                            {u.active ? 'Disable' : 'Enable'}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {users.items.length === 0 && (
                  <tr><td colSpan={7} className="muted-note">No users found.</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="row-gap" style={{ marginTop: 12 }}>
            <button type="button" className="secondary" disabled={userPage <= 1} onClick={() => { const p = userPage - 1; setUserPage(p); void loadUsers(p); }}>Previous</button>
            <span className="muted-note">Page {users.page} of {Math.max(1, Math.ceil(users.total / users.page_size))}</span>
            <button type="button" className="secondary" disabled={userPage * users.page_size >= users.total} onClick={() => { const p = userPage + 1; setUserPage(p); void loadUsers(p); }}>Next</button>
          </div>
        </div>
      )}

      {/* TAB 3: SUBSCRIPTIONS */}
      {tab === 'subscriptions' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div className="card">
            <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
              <div>
                <h2 style={{ margin: 0 }}>Subscription Plans ({subs.plans.length})</h2>
                <small className="muted-note">Manage plans, trial status, expiry, and legacy-exempt accounts (no payment gateway active).</small>
              </div>
              <button
                type="button"
                className="primary"
                style={{ width: 'auto', margin: 0 }}
                onClick={() => {
                  setPlanForm({
                    code: '',
                    name: '',
                    description: '',
                    price_inr_monthly: '0',
                    price_inr_yearly: '0',
                    trial_days: '14',
                    grace_period_days: '7',
                    max_users: '',
                    max_invoices_per_month: '',
                    max_customers: '',
                    max_products: '',
                    max_storage_mb: '',
                    feature_backups: true,
                    feature_reports: true,
                    active: true,
                  });
                  setPlanModalOpen(true);
                }}
              >
                + Add / Update Plan
              </button>
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>Code</th><th>Name & Trial/Grace</th><th>Monthly / Yearly</th><th>Quotas</th><th>Features</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {subs.plans.map((pl) => {
                    let featObj: Record<string, boolean> = { backups: true, reports: true };
                    try { featObj = { ...featObj, ...(JSON.parse(pl.features_json || '{}') || {}) }; } catch {}
                    return (
                      <tr key={pl.id}>
                        <td><strong>{pl.code}</strong></td>
                        <td>
                          {pl.name}
                          <br /><small className="muted-note">Trial {pl.trial_days ?? 14}d · Grace {pl.grace_period_days ?? 7}d</small>
                        </td>
                        <td>
                          ₹{Number(pl.price_inr_monthly || 0).toLocaleString('en-IN')}/mo
                          <br />
                          <small className="muted-note">₹{Number(pl.price_inr_yearly || 0).toLocaleString('en-IN')}/yr</small>
                        </td>
                        <td>
                          <small>
                            {pl.max_users ?? '∞'} users · {pl.max_invoices_per_month ?? '∞'} inv/mo<br />
                            {pl.max_customers ?? '∞'} cust · {pl.max_products ?? '∞'} prod · {pl.max_storage_mb ? `${pl.max_storage_mb}MB` : '∞'}
                          </small>
                        </td>
                        <td><small>{Object.entries(featObj).filter(([, v]) => v).map(([k]) => k).join(', ') || 'core'}</small></td>
                        <td><span className={`badge ${pl.active ? 'badge-paid' : 'badge-muted'}`}>{pl.active ? 'Active' : 'Inactive'}</span></td>
                        <td>
                          <button
                            type="button"
                            className="secondary"
                            style={{ width: 'auto', margin: 0, padding: '4px 10px' }}
                            onClick={() => {
                              setPlanForm({
                                code: pl.code,
                                name: pl.name,
                                description: pl.description || '',
                                price_inr_monthly: String(pl.price_inr_monthly || '0'),
                                price_inr_yearly: String(pl.price_inr_yearly || '0'),
                                trial_days: String(pl.trial_days ?? 14),
                                grace_period_days: String(pl.grace_period_days ?? 7),
                                max_users: pl.max_users != null ? String(pl.max_users) : '',
                                max_invoices_per_month: pl.max_invoices_per_month != null ? String(pl.max_invoices_per_month) : '',
                                max_customers: pl.max_customers != null ? String(pl.max_customers) : '',
                                max_products: pl.max_products != null ? String(pl.max_products) : '',
                                max_storage_mb: pl.max_storage_mb != null ? String(pl.max_storage_mb) : '',
                                feature_backups: Boolean(featObj.backups),
                                feature_reports: Boolean(featObj.reports),
                                active: pl.active,
                              });
                              setPlanModalOpen(true);
                            }}
                          >
                            Edit
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {(subs.payment_requests?.length ?? 0) > 0 && (
            <div className="card">
              <h2 style={{ marginTop: 0 }}>Plan Payment Requests ({subs.payment_requests!.filter((r) => r.status === 'PENDING').length} Pending)</h2>
              <div style={{ overflowX: 'auto' }}>
                <table>
                  <thead><tr><th>Business</th><th>Requested Plan</th><th>Amount &amp; Mode</th><th>Reference / UTR</th><th>Status</th><th /></tr></thead>
                  <tbody>
                    {subs.payment_requests!.map((pr: any) => (
                      <tr key={pr.id}>
                        <td><strong>{pr.business_name}</strong><br /><small className="muted-note">{pr.requested_by_email}</small></td>
                        <td><strong>{pr.plan_name}</strong> ({pr.plan_code})<br /><small className="muted-note">{pr.billing_cycle === 'ANNUAL' ? 'Annually (365d)' : 'Monthly (30d)'}</small></td>
                        <td>₹{Number(pr.amount_inr || 0).toLocaleString('en-IN')}<br /><small className="muted-note">{pr.payment_mode}</small></td>
                        <td><code>{pr.payment_reference}</code>{pr.notes ? <><br /><small className="muted-note">{pr.notes}</small></> : null}</td>
                        <td><span className={`badge ${pr.status === 'APPROVED' ? 'badge-paid' : pr.status === 'PENDING' ? 'badge-invoice' : 'badge-muted'}`}>{pr.status}</span></td>
                        <td>
                          {pr.status === 'PENDING' && (
                            <div className="row-gap">
                              <button
                                type="button"
                                className="primary"
                                style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                                onClick={() => void reviewPaymentRequest(pr.id, 'APPROVE')}
                              >
                                Approve &amp; Activate
                              </button>
                              <button
                                type="button"
                                className="plain"
                                style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                                onClick={() => void reviewPaymentRequest(pr.id, 'REJECT')}
                              >
                                Reject
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="card">
            <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
              <h2 style={{ margin: 0 }}>Business Subscriptions ({subs.total})</h2>
              <div className="row-gap" style={{ flexWrap: 'wrap' }}>
                <div className="settings-search-wrap" style={{ width: 200 }}>
                  <Search size={14} />
                  <input value={subSearch} onChange={(e) => setSubSearch(e.target.value)} placeholder="Search business or plan" />
                </div>
                <select value={subStatus} onChange={(e) => setSubStatus(e.target.value)} style={{ width: 160, margin: 0 }}>
                  <option value="">All Statuses</option>
                  <option value="LEGACY_EXEMPT">LEGACY_EXEMPT</option>
                  <option value="TRIALING">TRIALING</option>
                  <option value="ACTIVE">ACTIVE</option>
                  <option value="PAST_DUE">PAST_DUE</option>
                  <option value="SUSPENDED">SUSPENDED</option>
                  <option value="CANCELLED">CANCELLED</option>
                </select>
                <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => { setSubPage(1); void loadSubscriptions(1); }}>Apply</button>
                <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => void runLifecycleSweep()}>Run Lifecycle Sweep</button>
              </div>
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>Business</th><th>Plan</th><th>Status</th><th>Usage vs Quotas</th><th>Dates (Trial / Period / Grace)</th><th /></tr></thead>
                <tbody>
                  {subs.items.map((s) => (
                    <tr key={s.id}>
                      <td><strong>{s.business_name}</strong><br /><small className="muted-note">{s.business_status}</small></td>
                      <td>
                        <strong>{s.plan_code}</strong> · {s.plan_name}
                        <br />
                        <small className="muted-note">
                          {s.billing_cycle === 'ANNUAL' ? 'Annually' : 'Monthly'}
                          {' · '}
                          ₹{Number(s.effective_price_inr || 0).toLocaleString('en-IN')}/{s.billing_cycle === 'ANNUAL' ? 'yr' : 'mo'}
                        </small>
                      </td>
                      <td><span className="badge badge-invoice">{s.status}</span></td>
                      <td>
                        {s.usage ? (
                          <small>
                            {s.usage.invoices_this_month}/{s.limits?.max_invoices_per_month ?? '∞'} inv · {s.usage.users_effective}/{s.limits?.max_users ?? '∞'} users<br />
                            {s.usage.customers}/{s.limits?.max_customers ?? '∞'} cust · {s.usage.products}/{s.limits?.max_products ?? '∞'} prod · {s.usage.storage_mb}/{s.limits?.max_storage_mb ?? '∞'}MB
                          </small>
                        ) : '-'}
                      </td>
                      <td>
                        <small>
                          T: {s.trial_ends_at ? s.trial_ends_at.slice(0, 10) : '-'} · P: {s.current_period_end ? s.current_period_end.slice(0, 10) : '-'}
                          {s.grace_ends_at ? ` · G: ${s.grace_ends_at.slice(0, 10)}` : ''}
                        </small>
                      </td>
                      <td>
                        <div className="row-gap">
                          <button
                            type="button"
                            className="primary"
                            style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                            onClick={() => {
                              const cyc = s.billing_cycle === 'ANNUAL' ? 'ANNUAL' : 'MONTHLY';
                              setTransitionSubRow(s);
                              setTransitionForm({
                                action: s.status === 'TRIALING' ? 'extend_trial' : 'activate',
                                plan_code: s.plan_code,
                                billing_cycle: cyc,
                                trial_days: '14',
                                period_days: cyc === 'ANNUAL' ? '365' : '30',
                                grace_days: '7',
                                payment_reference: '',
                                notes: '',
                              });
                            }}
                          >
                            Lifecycle
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                            onClick={() => {
                              setEditSubRow(s);
                              setSubForm({
                                plan_code: s.plan_code,
                                status: s.status,
                                billing_cycle: s.billing_cycle === 'ANNUAL' ? 'ANNUAL' : 'MONTHLY',
                                trial_ends_at: s.trial_ends_at ? s.trial_ends_at.slice(0, 10) : '',
                                current_period_end: s.current_period_end ? s.current_period_end.slice(0, 10) : '',
                                grace_ends_at: s.grace_ends_at ? s.grace_ends_at.slice(0, 10) : '',
                                notes: '',
                              });
                            }}
                          >
                            Edit
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                  {subs.items.length === 0 && <tr><td colSpan={6} className="muted-note">No subscriptions matched.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h2 style={{ marginTop: 0 }}>Recent Subscription History ({subs.history?.length ?? 0})</h2>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>When</th><th>Business ID</th><th>Event</th><th>Period End</th><th>Payment Ref</th><th>Notes</th></tr></thead>
                <tbody>
                  {(subs.history || []).map((h: any) => (
                    <tr key={h.id}>
                      <td><small>{fmtDate(h.created_at)}</small></td>
                      <td>#{h.business_id}</td>
                      <td><strong>{h.event_type}</strong>{h.billing_cycle ? <><br /><small className="muted-note">{h.billing_cycle}</small></> : null}</td>
                      <td><small>{h.effective_to ? String(h.effective_to).slice(0, 10) : '-'}</small></td>
                      <td><small>{h.payment_reference || '-'}</small></td>
                      <td><small>{h.notes || '-'}</small></td>
                    </tr>
                  ))}
                  {(!subs.history || subs.history.length === 0) && <tr><td colSpan={6} className="muted-note">No subscription lifecycle events recorded yet.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 3B: BACKGROUND JOBS */}
      {tab === 'jobs' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div className="summary-strip">
            <div className="summary-box"><span>Scheduled Jobs</span><strong>{jobsData.jobs.length}</strong></div>
            <div className="summary-box"><span>Outbox Pending / Retrying</span><strong>{jobsData.outbox_summary.pending_or_retrying}</strong></div>
            <div className="summary-box"><span>Outbox Sent</span><strong>{jobsData.outbox_summary.sent}</strong></div>
            <div className="summary-box"><span>Outbox Failed Permanent</span><strong>{jobsData.outbox_summary.failed_permanent}</strong></div>
          </div>

          <div className="card">
            <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
              <div>
                <h2 style={{ margin: 0 }}>Scheduled Background Jobs ({jobsData.jobs.length})</h2>
                <small className="muted-note">Serverless-safe PostgreSQL leased jobs (cron & manual triggers; retries + stale-lock recovery enabled).</small>
              </div>
              <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => void loadJobs(jobsPage, jobFilterKey)}>
                Refresh
              </button>
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead>
                  <tr>
                    <th>Job & Type</th>
                    <th>Schedule (Cron / TZ)</th>
                    <th>Last Run / Next Run</th>
                    <th>Status & Duration</th>
                    <th>Retries / Last Error</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {jobsData.jobs.map((j) => (
                    <tr key={j.job_key}>
                      <td>
                        <strong>{j.name}</strong><br />
                        <small className="muted-note"><code>{j.job_key}</code> · {j.job_type}</small>
                      </td>
                      <td>
                        <code>{j.cron_expression}</code> ({j.interval_minutes}m)<br />
                        <small className="muted-note">{j.timezone}</small>
                      </td>
                      <td>
                        <small>Last: {fmtDate(j.last_run_at)}</small><br />
                        <small className="muted-note">Next: {fmtDate(j.next_run_at)}</small>
                      </td>
                      <td>
                        <span className={`badge ${j.last_status === 'SUCCEEDED' ? 'badge-paid' : j.last_status === 'PAUSED' ? 'badge-muted' : 'badge-invoice'}`}>
                          {j.last_status}
                        </span>
                        <br /><small className="muted-note">{j.last_duration_ms !== null ? `${j.last_duration_ms} ms` : '-'}</small>
                      </td>
                      <td>
                        <small>Retries: {j.retry_count} / {j.max_retries}</small>
                        {j.last_error && <><br /><small style={{ color: '#b42318' }}>{j.last_error}</small></>}
                      </td>
                      <td>
                        <div className="row-gap" style={{ flexWrap: 'wrap' }}>
                          <button type="button" className="primary" style={{ width: 'auto', margin: 0, padding: '4px 10px' }} onClick={() => void runJobNow(j.job_key, 'run')}>
                            Run Now
                          </button>
                          {(j.last_status === 'FAILED' || j.last_status === 'RETRYING') && (
                            <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '4px 10px' }} onClick={() => void runJobNow(j.job_key, 'retry')}>
                              Retry
                            </button>
                          )}
                          <button
                            type="button"
                            className="secondary"
                            style={{ width: 'auto', margin: 0, padding: '4px 10px' }}
                            onClick={() => void runJobNow(j.job_key, j.is_paused ? 'resume' : 'pause')}
                          >
                            {j.is_paused ? 'Resume' : 'Pause'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
              <h2 style={{ margin: 0 }}>Job Execution History ({jobsData.history.total})</h2>
              <select
                value={jobFilterKey}
                onChange={(e) => {
                  const val = e.target.value;
                  setJobFilterKey(val);
                  setJobsPage(1);
                  void loadJobs(1, val);
                }}
                style={{ width: 240, margin: 0 }}
              >
                <option value="">All Jobs</option>
                {jobsData.jobs.map((j) => (
                  <option key={j.job_key} value={j.job_key}>{j.name}</option>
                ))}
              </select>
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>When</th><th>Job</th><th>Trigger</th><th>Attempt</th><th>Status</th><th>Duration</th><th>Summary / Error</th></tr></thead>
                <tbody>
                  {jobsData.history.items.map((h) => (
                    <tr key={h.id}>
                      <td><small>{fmtDate(h.started_at)}</small></td>
                      <td><code>{h.job_key}</code></td>
                      <td>{h.trigger_source}</td>
                      <td>{h.attempt}/{h.max_retries + 1}</td>
                      <td><span className={`badge ${h.status === 'SUCCEEDED' ? 'badge-paid' : 'badge-muted'}`}>{h.status}</span></td>
                      <td>{h.duration_ms !== null ? `${h.duration_ms} ms` : '-'}</td>
                      <td>
                        <small>
                          {h.error_message || (h.summary ? JSON.stringify(h.summary) : '-')}
                          {h.next_retry_at ? ` · Next retry: ${fmtDate(h.next_retry_at)}` : ''}
                        </small>
                      </td>
                    </tr>
                  ))}
                  {jobsData.history.items.length === 0 && <tr><td colSpan={7} className="muted-note">No job executions recorded yet.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="row-gap" style={{ marginTop: 12 }}>
              <button type="button" className="secondary" disabled={jobsPage <= 1} onClick={() => { const p = jobsPage - 1; setJobsPage(p); void loadJobs(p, jobFilterKey); }}>Previous</button>
              <span className="muted-note">Page {jobsData.history.page} of {Math.max(1, Math.ceil(jobsData.history.total / jobsData.history.page_size))}</span>
              <button type="button" className="secondary" disabled={jobsPage * jobsData.history.page_size >= jobsData.history.total} onClick={() => { const p = jobsPage + 1; setJobsPage(p); void loadJobs(p, jobFilterKey); }}>Next</button>
            </div>
          </div>

          <div className="card">
            <h2 style={{ marginTop: 0 }}>Notification Outbox & Retries ({jobsData.outbox.length})</h2>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>Type</th><th>Recipient</th><th>Subject</th><th>Status</th><th>Attempts</th><th>Last Error</th><th /></tr></thead>
                <tbody>
                  {jobsData.outbox.map((o) => (
                    <tr key={o.id}>
                      <td><strong>{o.notification_type}</strong></td>
                      <td>{o.recipient_email}</td>
                      <td><small>{o.subject}</small></td>
                      <td><span className={`badge ${o.status === 'SENT' ? 'badge-paid' : 'badge-muted'}`}>{o.status}</span></td>
                      <td>{o.attempt_count}/{o.max_attempts}</td>
                      <td><small>{o.last_error || '-'}</small></td>
                      <td>
                        {o.status !== 'SENT' && (
                          <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '4px 10px' }} onClick={() => void retryOutbox(o.id)}>
                            Retry Send
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {jobsData.outbox.length === 0 && <tr><td colSpan={7} className="muted-note">No queued outbox notifications yet.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: MONITORING & EMAIL LOGS */}
      {tab === 'monitoring' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div className="grid">
            <div className="card">
              <h2 style={{ marginTop: 0 }}>System Connectivity &amp; Services</h2>
              <ul className="clean-list" style={{ marginTop: 0 }}>
                <li><strong>API Status</strong><span>{health?.api_status || '-'}</span></li>
                <li><strong>App Database ({health?.app_db.dialect})</strong><span>{health?.app_db.connected ? `Connected (${health.app_db.latency_ms}ms)` : 'Disconnected'}</span></li>
                <li><strong>Platform Registry DB</strong><span>{health?.platform_db.connected ? `Connected (${health.platform_db.latency_ms}ms)` : 'Disconnected'}</span></li>
                <li><strong>Email Provider</strong><span>{health?.email_service.configured ? `Ready (${health.email_service.provider})` : 'Not configured'}</span></li>
                <li><strong>Google OAuth</strong><span>{health?.google_oauth_enabled ? 'Enabled' : 'Disabled'}</span></li>
              </ul>
            </div>

            <div className="card">
              <h2 style={{ marginTop: 0 }}>Recent Operational Errors ({health?.recent_errors.length ?? 0})</h2>
              {!health?.recent_errors.length ? (
                <p className="muted-note">No recent 500/operational errors recorded.</p>
              ) : (
                <ul className="clean-list" style={{ marginTop: 0, maxHeight: 220, overflowY: 'auto' }}>
                  {health.recent_errors.map((e) => (
                    <li key={e.id} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
                      <strong>{e.error_type} · {e.path || e.source} ({e.status_code})</strong>
                      <small className="muted-note">{e.summary} · {fmtDate(e.created_at)}</small>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          <div className="card">
            <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
              <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
                <Mail size={18} /> Email Delivery Logs ({emailLogs.total})
              </h2>
              <div className="row-gap">
                <div className="settings-search-wrap" style={{ width: 200 }}>
                  <Search size={14} />
                  <input value={emailSearch} onChange={(e) => setEmailSearch(e.target.value)} placeholder="Search recipient" />
                </div>
                <select value={emailEvent} onChange={(e) => setEmailEvent(e.target.value)} style={{ width: 150, margin: 0 }}>
                  <option value="">All Types</option>
                  <option value="OTP">OTP</option>
                  <option value="PASSWORD_RESET">PASSWORD_RESET</option>
                  <option value="INVITE">INVITE</option>
                  <option value="SECURITY_ALERT">SECURITY_ALERT</option>
                </select>
                <select value={emailStatus} onChange={(e) => setEmailStatus(e.target.value)} style={{ width: 120, margin: 0 }}>
                  <option value="">All Status</option>
                  <option value="SENT">SENT</option>
                  <option value="FAILED">FAILED</option>
                </select>
                <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => { setEmailPage(1); void loadEmailLogs(1); }}>Apply</button>
              </div>
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>Time</th><th>Type</th><th>Recipient</th><th>Provider</th><th>Status</th><th>Details</th></tr></thead>
                <tbody>
                  {emailLogs.items.map((r) => (
                    <tr key={r.id}>
                      <td>{fmtDate(r.created_at)}</td>
                      <td>{r.event_type}</td>
                      <td>{r.recipient_email}</td>
                      <td>{r.provider}</td>
                      <td><span className={`badge ${r.status === 'SENT' ? 'badge-paid' : 'badge-muted'}`}>{r.status}</span></td>
                      <td>{r.error_summary || '-'}</td>
                    </tr>
                  ))}
                  {emailLogs.items.length === 0 && <tr><td colSpan={6} className="muted-note">No email delivery logs found.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="row-gap" style={{ marginTop: 12 }}>
              <button type="button" className="secondary" disabled={emailPage <= 1} onClick={() => { const p = emailPage - 1; setEmailPage(p); void loadEmailLogs(p); }}>Previous</button>
              <span className="muted-note">Page {emailLogs.page} of {Math.max(1, Math.ceil(emailLogs.total / emailLogs.page_size))}</span>
              <button type="button" className="secondary" disabled={emailPage * emailLogs.page_size >= emailLogs.total} onClick={() => { const p = emailPage + 1; setEmailPage(p); void loadEmailLogs(p); }}>Next</button>
            </div>
          </div>
        </div>
      )}

      {/* TAB 5: BACKUPS & SUPPORT SESSIONS */}
      {tab === 'backups' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div className="card">
            <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
              <div>
                <h2 style={{ margin: 0 }}>Business Backup Status ({backups.total})</h2>
                <small className="muted-note">Read-only verification summary across businesses (destructive backup/restore actions are disabled).</small>
              </div>
              <div className="row-gap">
                <div className="settings-search-wrap" style={{ width: 200 }}>
                  <Search size={14} />
                  <input value={bkpSearch} onChange={(e) => setBkpSearch(e.target.value)} placeholder="Search business" />
                </div>
                <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => { setBkpPage(1); void loadBackupsAndSupport(1, supportPage); }}>Apply</button>
              </div>
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>Business</th><th>Snapshots</th><th>Auto Backup</th><th>Last Verified Backup</th><th>Latest Checksum (SHA-256)</th></tr></thead>
                <tbody>
                  {backups.items.map((b) => (
                    <tr key={b.business_id}>
                      <td><strong>{b.business_name}</strong></td>
                      <td>{b.stored_snapshots}</td>
                      <td>{b.auto_backup_enabled ? 'Enabled' : 'Manual'}</td>
                      <td>{fmtDate(b.last_backup_at)}</td>
                      <td><code>{b.latest_checksum_sha256 ? `${b.latest_checksum_sha256.slice(0, 16)}...` : 'None'}</code>{b.latest_encrypted ? ' (Encrypted)' : ''}</td>
                    </tr>
                  ))}
                  {backups.items.length === 0 && <tr><td colSpan={5} className="muted-note">No business backup records yet.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h2 style={{ marginTop: 0 }}>Support Access Sessions ({supportSessions.total})</h2>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>ID</th><th>Business</th><th>Developer</th><th>Reason</th><th>Expires</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {supportSessions.items.map((s) => (
                    <tr key={s.id}>
                      <td>#{s.id}</td>
                      <td>{s.business_name}</td>
                      <td>{s.developer_email}</td>
                      <td>{s.reason}</td>
                      <td>{fmtDate(s.expires_at)}</td>
                      <td><span className={`badge ${s.active ? 'badge-paid' : 'badge-muted'}`}>{s.active ? 'ACTIVE' : 'ENDED'}</span></td>
                      <td>
                        {s.active && (
                          <button type="button" className="plain" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void revokeSupport(s.id)}>
                            Revoke
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {supportSessions.items.length === 0 && <tr><td colSpan={7} className="muted-note">No support sessions recorded.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 6: AUDIT LOGS, FEEDBACK & PLATFORM SETTINGS */}
      {tab === 'settings' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div className="grid">
            <form className="card" onSubmit={savePlatformSettings}>
              <h2 style={{ marginTop: 0 }}>Safe Platform Configuration</h2>
              {platSettings && (
                <>
                  <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <input
                      type="checkbox"
                      style={{ width: 'auto', margin: 0 }}
                      checked={platSettings.registration_enabled}
                      onChange={(e) => setPlatSettings({ ...platSettings, registration_enabled: e.target.checked })}
                    />
                    Allow new public business registrations
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <input
                      type="checkbox"
                      style={{ width: 'auto', margin: 0 }}
                      checked={platSettings.google_signin_enabled}
                      onChange={(e) => setPlatSettings({ ...platSettings, google_signin_enabled: e.target.checked })}
                    />
                    Enable Google Sign-In globally
                  </label>
                  <div className="item">
                    <label>
                      Default Invite Expiry (hours)
                      <input
                        type="number"
                        min={1}
                        max={168}
                        value={platSettings.default_invite_expiry_hours}
                        onChange={(e) => setPlatSettings({ ...platSettings, default_invite_expiry_hours: Number(e.target.value) })}
                      />
                    </label>
                    <label>
                      Support Session Default (minutes)
                      <input
                        type="number"
                        min={5}
                        max={120}
                        value={platSettings.default_support_session_minutes}
                        onChange={(e) => setPlatSettings({ ...platSettings, default_support_session_minutes: Number(e.target.value) })}
                      />
                    </label>
                  </div>
                  <label>
                    Maintenance / Status Banner (optional)
                    <input
                      value={platSettings.maintenance_banner}
                      onChange={(e) => setPlatSettings({ ...platSettings, maintenance_banner: e.target.value })}
                      placeholder="Optional notice banner (no secrets)"
                    />
                  </label>
                  <div className="item">
                    <label>
                      Direct UPI ID (for GPay / PhonePe / Paytm)
                      <input
                        value={platSettings.payment_upi_id || ''}
                        onChange={(e) => setPlatSettings({ ...platSettings, payment_upi_id: e.target.value })}
                        placeholder="e.g. yourname@okicici"
                      />
                    </label>
                    <label>
                      UPI Payee Name
                      <input
                        value={platSettings.payment_upi_name || ''}
                        onChange={(e) => setPlatSettings({ ...platSettings, payment_upi_name: e.target.value })}
                        placeholder="e.g. Jobills"
                      />
                    </label>
                  </div>
                  <button type="submit" className="primary">Save Platform Settings</button>
                </>
              )}
            </form>

            <div className="card">
              <h2 style={{ marginTop: 0 }}>Environment Secret Status (Read-Only)</h2>
              <ul className="clean-list" style={{ marginTop: 0 }}>
                {platSettings && Object.entries(platSettings.env_status).map(([k, ok]) => (
                  <li key={k}>
                    <strong>{k}</strong>
                    <span className={`badge ${ok ? 'badge-paid' : 'badge-muted'}`}>{ok ? 'Configured' : 'Unset'}</span>
                  </li>
                ))}
              </ul>
              <h3>User Feedback ({feedback.length})</h3>
              {feedback.length === 0 ? (
                <p className="muted-note">No feedback submitted yet.</p>
              ) : (
                <ul className="clean-list" style={{ maxHeight: 180, overflowY: 'auto' }}>
                  {feedback.map((f) => (
                    <li key={f.id} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
                      <strong>{f.subject} — {f.business_name} ({f.rating}/5)</strong>
                      <small className="muted-note">{f.message}</small>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          <div className="card">
            <div className="card-head-row" style={{ flexWrap: 'wrap', gap: 10 }}>
              <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
                <History size={18} /> Platform Audit Logs ({auditLogs.total})
              </h2>
              <div className="row-gap">
                <div className="settings-search-wrap" style={{ width: 220 }}>
                  <Search size={14} />
                  <input value={auditSearch} onChange={(e) => setAuditSearch(e.target.value)} placeholder="Search action or details" />
                </div>
                <button type="button" className="secondary" style={{ margin: 0 }} onClick={() => { setAuditPage(1); void loadAuditAndFeedback(1); }}>Search</button>
              </div>
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th><th>IP</th></tr></thead>
                <tbody>
                  {auditLogs.items.map((a) => (
                    <tr key={a.id}>
                      <td>{fmtDate(a.created_at)}</td>
                      <td>{a.actor_email}</td>
                      <td><strong>{a.action}</strong></td>
                      <td>{a.entity_type}{a.target_business_id ? ` · Biz #${a.target_business_id}` : ''}</td>
                      <td>{a.details}</td>
                      <td>{a.ip_address || '-'}</td>
                    </tr>
                  ))}
                  {auditLogs.items.length === 0 && <tr><td colSpan={6} className="muted-note">No platform audit entries matched.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="row-gap" style={{ marginTop: 12 }}>
              <button type="button" className="secondary" disabled={auditPage <= 1} onClick={() => { const p = auditPage - 1; setAuditPage(p); void loadAuditAndFeedback(p); }}>Previous</button>
              <span className="muted-note">Page {auditLogs.page} of {Math.max(1, Math.ceil(auditLogs.total / auditLogs.page_size))}</span>
              <button type="button" className="secondary" disabled={auditPage * auditLogs.page_size >= auditLogs.total} onClick={() => { const p = auditPage + 1; setAuditPage(p); void loadAuditAndFeedback(p); }}>Next</button>
            </div>
          </div>
        </div>
      )}

      {/* BUSINESS METADATA MODAL */}
      {bizDetail && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: 640 }}>
            <h2>{bizDetail.name} (#{bizDetail.id})</h2>
            <p className="muted-note">Owner: {bizDetail.owner_email} · {bizDetail.gstin || 'No GSTIN'} · {bizDetail.state} ({bizDetail.state_code})</p>
            <ul className="clean-list">
              <li><strong>Status</strong><span>{bizDetail.status}{bizDetail.suspended_reason ? ` (${bizDetail.suspended_reason})` : ''}</span></li>
              <li><strong>Records</strong><span>{bizDetail.counts.invoices} invoices · {bizDetail.counts.customers} customers · {bizDetail.counts.products} products</span></li>
              <li><strong>Subscription</strong><span>{bizDetail.subscription ? `${bizDetail.subscription.plan_code} (${bizDetail.subscription.status})` : 'None'}</span></li>
              <li><strong>Latest Backup</strong><span>{bizDetail.latest_backup ? `${bizDetail.latest_backup.label} · ${fmtDate(bizDetail.latest_backup.created_at)}` : 'None'}</span></li>
            </ul>
            <h3>Members ({bizDetail.members.length})</h3>
            <ul className="clean-list" style={{ maxHeight: 150, overflowY: 'auto' }}>
              {bizDetail.members.map((m) => (
                <li key={m.membership_id}><strong>{m.full_name} ({m.email})</strong><span>{m.role} · {m.status}</span></li>
              ))}
            </ul>
            <button type="button" className="secondary" style={{ marginTop: 12 }} onClick={() => setBizDetail(null)}>Close</button>
          </div>
        </div>
      )}

      {/* READ-ONLY SUPPORT SESSION MODAL */}
      {supportModalBiz && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={startSupportSession}>
            <h2>Start Read-Only Support Session</h2>
            <p className="muted-note">
              You are opening <strong>{supportModalBiz.name}</strong> in time-limited read-only support mode. All viewed routes are logged to Platform Audit Logs and financial edits are disabled.
            </p>
            <label>
              Support Reason *
              <input
                required
                minLength={5}
                value={supportReason}
                onChange={(e) => setSupportReason(e.target.value)}
                placeholder="e.g. Investigating invoice numbering or GST question"
              />
            </label>
            <label>
              Duration (minutes, 5–120)
              <input
                type="number"
                min={5}
                max={120}
                value={supportMinutes}
                onChange={(e) => setSupportMinutes(Number(e.target.value))}
              />
            </label>
            <div className="row-gap" style={{ marginTop: 14 }}>
              <button type="submit" className="primary">Start Read-Only Inspection</button>
              <button type="button" className="secondary" onClick={() => setSupportModalBiz(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* SUBSCRIPTION UPDATE MODAL */}
      {suspendModalBiz && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={confirmSuspendBusiness}>
            <h2>Suspend Business — {suspendModalBiz.name}</h2>
            <p className="muted-note">
              Suspending blocks active member logins and mutations for this business while keeping all financial records and historical data intact.
            </p>
            <label>
              Suspension Reason *
              <input
                required
                minLength={3}
                value={suspendReason}
                onChange={(e) => setSuspendReason(e.target.value)}
                placeholder="Reason for administrative suspension"
              />
            </label>
            <div className="row-gap" style={{ marginTop: 12 }}>
              <button type="submit" className="primary">Confirm Suspension</button>
              <button type="button" className="secondary" onClick={() => setSuspendModalBiz(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {devGrantModalUser && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={confirmDeveloperGrant}>
            <h2>{devGrantModalUser.is_developer ? 'Revoke' : 'Grant'} Developer Privileges</h2>
            <p className="muted-note">
              Target account: <strong>{devGrantModalUser.email}</strong>. This privileged change is permanently recorded in Platform Audit Logs.
            </p>
            <label>
              Authorization Notes *
              <input
                required
                minLength={3}
                value={devGrantNotes}
                onChange={(e) => setDevGrantNotes(e.target.value)}
                placeholder="Authorization justification"
              />
            </label>
            <div className="row-gap" style={{ marginTop: 12 }}>
              <button type="submit" className="primary">Confirm</button>
              <button type="button" className="secondary" onClick={() => setDevGrantModalUser(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {editSubRow && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={saveSubscription}>
            <h2>Update Subscription — {editSubRow.business_name}</h2>
            <label>
              Plan
              <select value={subForm.plan_code} onChange={(e) => setSubForm({ ...subForm, plan_code: e.target.value })}>
                {subs.plans.map((pl) => <option key={pl.id} value={pl.code}>{pl.code} — {pl.name}</option>)}
              </select>
            </label>
            <div className="item">
              <label>
                Status
                <select value={subForm.status} onChange={(e) => setSubForm({ ...subForm, status: e.target.value })}>
                  <option value="LEGACY_EXEMPT">LEGACY_EXEMPT</option>
                  <option value="TRIALING">TRIALING</option>
                  <option value="ACTIVE">ACTIVE</option>
                  <option value="PAST_DUE">PAST_DUE</option>
                  <option value="SUSPENDED">SUSPENDED</option>
                  <option value="CANCELLED">CANCELLED</option>
                </select>
              </label>
              <label>
                Billing Cycle
                <select value={subForm.billing_cycle} onChange={(e) => setSubForm({ ...subForm, billing_cycle: e.target.value })}>
                  <option value="MONTHLY">Monthly</option>
                  <option value="ANNUAL">Annually</option>
                </select>
              </label>
            </div>
            <div className="item">
              <label>Trial Ends<input type="date" value={subForm.trial_ends_at} onChange={(e) => setSubForm({ ...subForm, trial_ends_at: e.target.value })} /></label>
              <label>Period Ends<input type="date" value={subForm.current_period_end} onChange={(e) => setSubForm({ ...subForm, current_period_end: e.target.value })} /></label>
            </div>
            <label>Grace Ends<input type="date" value={subForm.grace_ends_at} onChange={(e) => setSubForm({ ...subForm, grace_ends_at: e.target.value })} /></label>
            <label>Audit Notes<input value={subForm.notes} onChange={(e) => setSubForm({ ...subForm, notes: e.target.value })} placeholder="Reason for subscription update" /></label>
            <div className="row-gap">
              <button type="submit" className="primary">Save Subscription</button>
              <button type="button" className="secondary" onClick={() => setEditSubRow(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* SUBSCRIPTION LIFECYCLE TRANSITION MODAL */}
      {transitionSubRow && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={runLifecycleTransition}>
            <h2>Lifecycle Action — {transitionSubRow.business_name}</h2>
            <p className="muted-note">Current: {transitionSubRow.plan_code} · <strong>{transitionSubRow.status}</strong></p>
            <label>
              Lifecycle Action
              <select value={transitionForm.action} onChange={(e) => setTransitionForm({ ...transitionForm, action: e.target.value })}>
                <option value="start_trial">Start Trial</option>
                <option value="extend_trial">Extend Trial</option>
                <option value="activate">Activate Subscription</option>
                <option value="renew">Renew Billing Period</option>
                <option value="mark_past_due">Mark Past Due (+ Grace Period)</option>
                <option value="suspend">Suspend Subscription</option>
                <option value="reactivate">Reactivate Subscription</option>
                <option value="cancel">Cancel Subscription</option>
                <option value="set_legacy_exempt">Mark Legacy Exempt</option>
              </select>
            </label>
            <div className="item">
              <label>
                Target Plan
                <select value={transitionForm.plan_code} onChange={(e) => setTransitionForm({ ...transitionForm, plan_code: e.target.value })}>
                  {subs.plans.map((pl) => <option key={pl.id} value={pl.code}>{pl.code} — {pl.name}</option>)}
                </select>
              </label>
              <label>
                Billing Cycle
                <select
                  value={transitionForm.billing_cycle}
                  onChange={(e) => {
                    const cyc = e.target.value === 'ANNUAL' ? 'ANNUAL' : 'MONTHLY';
                    setTransitionForm({
                      ...transitionForm,
                      billing_cycle: cyc,
                      period_days: cyc === 'ANNUAL' ? '365' : '30',
                    });
                  }}
                >
                  <option value="MONTHLY">Monthly (30 days)</option>
                  <option value="ANNUAL">Annually (365 days)</option>
                </select>
              </label>
            </div>
            {(() => {
              const selPlan = subs.plans.find((p) => p.code === transitionForm.plan_code);
              if (!selPlan) return null;
              const rate = transitionForm.billing_cycle === 'ANNUAL' ? selPlan.price_inr_yearly : selPlan.price_inr_monthly;
              return (
                <div className="muted-note" style={{ fontSize: 12, marginBottom: 8 }}>
                  Selected Rate: <strong>₹{Number(rate || 0).toLocaleString('en-IN')}</strong>{' '}
                  / {transitionForm.billing_cycle === 'ANNUAL' ? 'year' : 'month'}
                </div>
              );
            })()}
            <div className="item">
              <label>Trial Days<input type="number" min={1} max={365} value={transitionForm.trial_days} onChange={(e) => setTransitionForm({ ...transitionForm, trial_days: e.target.value })} /></label>
              <label>Period Days<input type="number" min={1} max={1095} value={transitionForm.period_days} onChange={(e) => setTransitionForm({ ...transitionForm, period_days: e.target.value })} /></label>
              <label>Grace Days<input type="number" min={1} max={90} value={transitionForm.grace_days} onChange={(e) => setTransitionForm({ ...transitionForm, grace_days: e.target.value })} /></label>
            </div>
            <label>Manual Payment / Reference (Optional)<input value={transitionForm.payment_reference} onChange={(e) => setTransitionForm({ ...transitionForm, payment_reference: e.target.value })} placeholder="e.g. NEFT-2026-001 (manual verification only)" /></label>
            <label>Audit Notes<input value={transitionForm.notes} onChange={(e) => setTransitionForm({ ...transitionForm, notes: e.target.value })} placeholder="Reason for lifecycle transition" /></label>
            <div className="row-gap">
              <button type="submit" className="primary">Apply Transition</button>
              <button type="button" className="secondary" onClick={() => setTransitionSubRow(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {/* SUBSCRIPTION PLAN MODAL */}
      {planModalOpen && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={savePlan}>
            <h2>Add / Update Subscription Plan</h2>
            <div className="item">
              <label>Plan Code *<input required pattern="[A-Za-z0-9_-]+" value={planForm.code} onChange={(e) => setPlanForm({ ...planForm, code: e.target.value.toUpperCase() })} placeholder="e.g. PRO_ANNUAL" /></label>
              <label>Plan Name *<input required value={planForm.name} onChange={(e) => setPlanForm({ ...planForm, name: e.target.value })} placeholder="e.g. Pro Business" /></label>
            </div>
            <label>Description<input value={planForm.description} onChange={(e) => setPlanForm({ ...planForm, description: e.target.value })} placeholder="Short plan description" /></label>
            <div className="item">
              <label>Monthly (INR)<input type="number" min={0} value={planForm.price_inr_monthly} onChange={(e) => setPlanForm({ ...planForm, price_inr_monthly: e.target.value })} /></label>
              <label>Yearly (INR)<input type="number" min={0} value={planForm.price_inr_yearly} onChange={(e) => setPlanForm({ ...planForm, price_inr_yearly: e.target.value })} /></label>
            </div>
            <div className="item">
              <label>Trial Days<input type="number" min={0} max={365} value={planForm.trial_days} onChange={(e) => setPlanForm({ ...planForm, trial_days: e.target.value })} /></label>
              <label>Grace Days<input type="number" min={0} max={90} value={planForm.grace_period_days} onChange={(e) => setPlanForm({ ...planForm, grace_period_days: e.target.value })} /></label>
            </div>
            <div className="item">
              <label>Max Users<input type="number" min={1} value={planForm.max_users} onChange={(e) => setPlanForm({ ...planForm, max_users: e.target.value })} placeholder="Unlimited" /></label>
              <label>Max Invoices/Mo<input type="number" min={1} value={planForm.max_invoices_per_month} onChange={(e) => setPlanForm({ ...planForm, max_invoices_per_month: e.target.value })} placeholder="Unlimited" /></label>
            </div>
            <div className="item">
              <label>Max Customers<input type="number" min={1} value={planForm.max_customers} onChange={(e) => setPlanForm({ ...planForm, max_customers: e.target.value })} placeholder="Unlimited" /></label>
              <label>Max Products<input type="number" min={1} value={planForm.max_products} onChange={(e) => setPlanForm({ ...planForm, max_products: e.target.value })} placeholder="Unlimited" /></label>
              <label>Max Storage (MB)<input type="number" min={1} value={planForm.max_storage_mb} onChange={(e) => setPlanForm({ ...planForm, max_storage_mb: e.target.value })} placeholder="Unlimited" /></label>
            </div>
            <div className="row-gap" style={{ margin: '6px 0 12px' }}>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0 }}>
                <input type="checkbox" style={{ width: 'auto', margin: 0 }} checked={planForm.feature_backups} onChange={(e) => setPlanForm({ ...planForm, feature_backups: e.target.checked })} />
                <span>Backups</span>
              </label>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0 }}>
                <input type="checkbox" style={{ width: 'auto', margin: 0 }} checked={planForm.feature_reports} onChange={(e) => setPlanForm({ ...planForm, feature_reports: e.target.checked })} />
                <span>Reports</span>
              </label>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0 }}>
                <input type="checkbox" style={{ width: 'auto', margin: 0 }} checked={planForm.active} onChange={(e) => setPlanForm({ ...planForm, active: e.target.checked })} />
                <span>Active Plan</span>
              </label>
            </div>
            <div className="row-gap">
              <button type="submit" className="primary">Save Plan</button>
              <button type="button" className="secondary" onClick={() => setPlanModalOpen(false)}>Cancel</button>
            </div>
          </form>
        </div>
      )}
    </Shell>
  );
}
