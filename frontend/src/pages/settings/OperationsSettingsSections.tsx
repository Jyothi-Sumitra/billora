import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, CheckCircle2, Database, Download, History, Info, KeyRound, LogOut, Mail, MessageSquare, Palette, Shield, ShieldAlert, Trash2, Upload } from 'lucide-react';
import { API, api, authHeaders, downloadPostBlob, openAuthBlob } from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { applyAppearancePreferences } from './theme';
import { BackupSnapshotMeta, SettingsBundle } from './types';

interface BaseProps {
  bundle: SettingsBundle;
  onSaved: () => Promise<void>;
  onDirtyChange: (dirty: boolean) => void;
}

/* 3. Notifications & Reminders */
export function NotificationsSettingsSection({ bundle, onSaved, onDirtyChange }: BaseProps) {
  const [form, setForm] = useState(bundle.notifications);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canEdit = bundle.user.role === 'DEVELOPER' || bundle.user.role === 'ADMIN';

  useEffect(() => {
    setForm(bundle.notifications);
    onDirtyChange(false);
  }, [bundle]);

  const setField = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => {
    setForm((prev) => ({ ...prev, [k]: v }));
    onDirtyChange(true);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/settings/notifications', {
        method: 'PUT',
        body: JSON.stringify({
          ...form,
          overdue_alert_days: Math.max(1, Math.min(365, Number(form.overdue_alert_days || 30))),
          email_sender: form.email_sender || null,
          email_provider: form.email_provider || null,
          whatsapp_provider: form.whatsapp_provider || null,
          whatsapp_number: form.whatsapp_number || null,
        }),
      });
      onDirtyChange(false);
      setMsg('Notification preferences saved.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <form className="card" onSubmit={save}>
      <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
        <Bell size={18} /> Notifications &amp; Reminder Preferences
      </h2>
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="grid">
        <div>
          <h3>In-App Alerts &amp; Financial Triggers</h3>
          {[
            ['notify_invoice_created', 'Notify on invoice creation & issuance'],
            ['notify_payment_received', 'Notify when payment receipt is recorded'],
            ['notify_overdue_invoices', 'Highlight overdue customer invoices on Dashboard'],
            ['notify_outstanding_balance', 'Surface high outstanding receivable alerts'],
            ['notify_payment_reminders', 'Prepare customer payment reminder schedules'],
            ['notify_backup_completion', 'Show verification notice on backup completion'],
            ['notify_security_alerts', 'Alert on failed logins or permission changes'],
          ].map(([k, label]) => (
            <div key={k} className="settings-check-row">
              <label htmlFor={`notif-${k}`}>{label}</label>
              <input
                id={`notif-${k}`}
                type="checkbox"
                disabled={!canEdit}
                checked={Boolean(form[k as keyof typeof form])}
                onChange={(e) => setField(k as keyof typeof form, e.target.checked as never)}
              />
            </div>
          ))}
          <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid #e2e8f0' }}>
            <label htmlFor="notif-overdue-days" style={{ marginBottom: 4 }}>
              Overdue Invoice Alert Threshold (Days)
              <input
                id="notif-overdue-days"
                type="number"
                min={1}
                max={365}
                disabled={!canEdit || !form.notify_overdue_invoices}
                value={form.overdue_alert_days ?? 30}
                onChange={(e) => setField('overdue_alert_days', Number(e.target.value || 30) as never)}
                style={{ maxWidth: 140, marginTop: 6 }}
              />
            </label>
            <small className="muted-note">
              Show a high-priority overdue notification whenever an issued invoice remains unpaid for more than this many days (default: 30 days).
            </small>
          </div>
        </div>

        <div>
          <h3>External Channel Readiness</h3>
          <div className="classification-preview preview-info" style={{ marginBottom: 12 }}>
            Email SMTP / Resend and WhatsApp Business API delivery require configuring API credentials in server environment variables.
          </div>
          <div className="settings-check-row">
            <label htmlFor="email-en">Enable Email Delivery Readiness</label>
            <input id="email-en" type="checkbox" disabled={!canEdit} checked={form.email_enabled} onChange={(e) => setField('email_enabled', e.target.checked)} />
          </div>
          <div className="item" style={{ marginTop: 8 }}>
            <label>Email Provider<input disabled={!canEdit} value={form.email_provider} onChange={(e) => setField('email_provider', e.target.value)} placeholder="SMTP / Resend / SES" /></label>
            <label>Sender Email<input type="email" disabled={!canEdit} value={form.email_sender} onChange={(e) => setField('email_sender', e.target.value)} placeholder="billing@company.com" /></label>
          </div>
          <div className="settings-check-row">
            <label htmlFor="wa-en">Enable WhatsApp Reminder Readiness</label>
            <input id="wa-en" type="checkbox" disabled={!canEdit} checked={form.whatsapp_enabled} onChange={(e) => setField('whatsapp_enabled', e.target.checked)} />
          </div>
          <div className="item" style={{ marginTop: 8 }}>
            <label>WhatsApp Provider<input disabled={!canEdit} value={form.whatsapp_provider} onChange={(e) => setField('whatsapp_provider', e.target.value)} placeholder="Meta Cloud API / Twilio" /></label>
            <label>Business Phone<input disabled={!canEdit} value={form.whatsapp_number} onChange={(e) => setField('whatsapp_number', e.target.value)} placeholder="+91 ..." /></label>
          </div>
        </div>
      </div>

      {canEdit && (
        <div className="actions row-gap">
          <button type="submit" className="primary">Save Notification Settings</button>
          <button type="button" className="secondary" onClick={() => { setForm(bundle.notifications); onDirtyChange(false); }}>Cancel</button>
        </div>
      )}
    </form>
  );
}

/* 4. Appearance & Preferences (Theme Mode Only) */
export function AppearanceSettingsSection({ bundle, onSaved, onDirtyChange }: BaseProps) {
  const [themeMode, setThemeMode] = useState<'light' | 'dark'>(bundle.appearance?.theme_mode === 'dark' ? 'dark' : 'light');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canEdit = bundle.user.role === 'DEVELOPER' || bundle.user.role === 'ADMIN';

  useEffect(() => {
    const mode = bundle.appearance?.theme_mode === 'dark' ? 'dark' : 'light';
    setThemeMode(mode);
    onDirtyChange(false);
  }, [bundle]);

  const changeTheme = (next: 'light' | 'dark') => {
    setThemeMode(next);
    applyAppearancePreferences({ theme_mode: next });
    onDirtyChange(true);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/settings/appearance', {
        method: 'PUT',
        body: JSON.stringify({ theme_mode: themeMode }),
      });
      onDirtyChange(false);
      applyAppearancePreferences({ theme_mode: themeMode });
      setMsg('Theme mode saved.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <form className="card" onSubmit={save} style={{ maxWidth: 520 }}>
      <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
        <Palette size={18} /> Appearance &amp; Theme Mode
      </h2>
      <p className="muted-note">Choose your preferred display theme for Jobills.</p>
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <label>
        Theme Mode
        <select
          disabled={!canEdit}
          value={themeMode}
          onChange={(e) => changeTheme(e.target.value as 'light' | 'dark')}
        >
          <option value="light">Light Theme (Default)</option>
          <option value="dark">Dark Theme</option>
        </select>
      </label>

      {canEdit && (
        <div className="actions row-gap">
          <button type="submit" className="primary">Save Theme Mode</button>
          <button
            type="button"
            className="secondary"
            onClick={() => {
              const orig = bundle.appearance?.theme_mode === 'dark' ? 'dark' : 'light';
              setThemeMode(orig);
              applyAppearancePreferences({ theme_mode: orig });
              onDirtyChange(false);
            }}
          >
            Cancel
          </button>
        </div>
      )}
    </form>
  );
}

/* 5. Security */
export function SecuritySettingsSection({ bundle, onSaved, onDirtyChange }: BaseProps) {
  const nav = useNavigate();
  const { signOut } = useAuth();
  const [sec, setSec] = useState<{
    session_timeout_minutes: number;
    two_factor_ready: boolean;
    recovery_email: string;
    token_version: number;
    login_events: { id: number; email: string; success: boolean; ip_address: string | null; failure_reason: string | null; created_at: string | null }[];
  } | null>(null);
  const [sendingLink, setSendingLink] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canAdminSec = bundle.user.role === 'DEVELOPER' || bundle.user.role === 'ADMIN';

  const loadSec = () => {
    api<typeof sec>('/api/settings/security').then(setSec).catch((e) => setErr(e.message));
  };
  useEffect(() => { loadSec(); }, []);

  const sendResetLink = async () => {
    setMsg('');
    setErr('');
    setSendingLink(true);
    try {
      const res = await api<{ email: string; expires_minutes: number }>('/api/settings/security/request-password-reset', {
        method: 'POST',
      });
      setMsg(`A unique password reset link (valid for ${res.expires_minutes} minutes) has been sent to ${res.email}.`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSendingLink(false);
    }
  };

  const savePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sec) return;
    setMsg('');
    setErr('');
    try {
      await api('/api/settings/security', {
        method: 'PUT',
        body: JSON.stringify({
          session_timeout_minutes: Number(sec.session_timeout_minutes),
          two_factor_ready: sec.two_factor_ready,
          recovery_email: sec.recovery_email || null,
        }),
      });
      onDirtyChange(false);
      setMsg('Security policy updated.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const logoutAll = async () => {
    if (!window.confirm('Sign out from all active devices and browsers immediately?')) return;
    await api('/api/auth/logout-all', { method: 'POST' });
    signOut();
    nav('/login');
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="grid">
        <div className="card">
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <KeyRound size={18} /> Email-Verified Password Reset &amp; Sessions
          </h2>
          <p className="muted-note">
            For stronger protection, password changes send a unique, single-use link to your registered email (<strong>{bundle.user.email}</strong>) that expires after <strong>30 minutes</strong>.
          </p>
          <div className="classification-preview preview-info" style={{ marginBottom: 14 }}>
            Account protection rules active: <strong>5</strong> wrong password attempts trigger an email security warning; <strong>&gt;10</strong> wrong attempts block sign-in for <strong>1 hour</strong> and alert your email.
          </div>
          <p className="muted-note">Current Session Version: <strong>v{sec?.token_version ?? 1}</strong></p>
          <div className="row-gap">
            <button type="button" className="primary" disabled={sendingLink} onClick={() => void sendResetLink()}>
              <Mail size={14} /> {sendingLink ? 'Sending Link...' : 'Email Me Password Reset Link'}
            </button>
            <button type="button" className="plain" onClick={() => void logoutAll()}>Logout From All Devices</button>
          </div>
        </div>

        <form className="card" onSubmit={savePolicy}>
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Shield size={18} /> Session Policy &amp; Account Recovery
          </h2>
          <label>
            Session Timeout (minutes)
            <input
              type="number"
              min={15}
              max={10080}
              disabled={!canAdminSec}
              value={sec?.session_timeout_minutes ?? 480}
              onChange={(e) => {
                setSec((s) => s && { ...s, session_timeout_minutes: Number(e.target.value) });
                onDirtyChange(true);
              }}
            />
          </label>
          <label>
            Account Recovery Email
            <input
              type="email"
              disabled={!canAdminSec}
              value={sec?.recovery_email ?? ''}
              onChange={(e) => {
                setSec((s) => s && { ...s, recovery_email: e.target.value });
                onDirtyChange(true);
              }}
              placeholder="owner-recovery@company.com"
            />
          </label>
          <div className="settings-check-row">
            <label htmlFor="tfa-ready">Two-Factor Authentication Readiness</label>
            <input
              id="tfa-ready"
              type="checkbox"
              disabled={!canAdminSec}
              checked={Boolean(sec?.two_factor_ready)}
              onChange={(e) => {
                setSec((s) => s && { ...s, two_factor_ready: e.target.checked });
                onDirtyChange(true);
              }}
            />
          </div>
          {canAdminSec && (
            <div style={{ marginTop: 12 }}>
              <button type="submit" className="primary">Save Security Policy</button>
            </div>
          )}
        </form>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Recent Login History &amp; Failed Attempts</h2>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>Timestamp</th><th>Email</th><th>Status</th><th>IP Address</th><th>Detail</th></tr></thead>
            <tbody>
              {(sec?.login_events || []).length === 0 && <tr><td colSpan={5}>No login events recorded yet.</td></tr>}
              {(sec?.login_events || []).map((ev) => (
                <tr key={ev.id}>
                  <td>{ev.created_at ? new Date(ev.created_at).toLocaleString('en-IN') : '-'}</td>
                  <td>{ev.email}</td>
                  <td><span className={`badge ${ev.success ? 'badge-paid' : 'badge-partial'}`}>{ev.success ? 'Success' : 'Failed'}</span></td>
                  <td>{ev.ip_address || '-'}</td>
                  <td>{ev.failure_reason || 'Authenticated'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/* 6. Data Management (Durable Backups + Invoice Integrity Check) */
export function DataManagementSection({ bundle, onSaved }: BaseProps) {
  const [passphrase, setPassphrase] = useState('');
  const [restorePass, setRestorePass] = useState('');
  const [confirmRestore, setConfirmRestore] = useState(false);
  const [backups, setBackups] = useState<BackupSnapshotMeta[]>(bundle.data.backups || []);
  const [integrity, setIntegrity] = useState<any>(null);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const isOwner = bundle.user.role === 'DEVELOPER' || bundle.user.role === 'ADMIN';
  const canBackup = isOwner;

  useEffect(() => {
    setBackups(bundle.data.backups || []);
  }, [bundle]);

  const downloadBackup = async () => {
    setMsg('');
    setErr('');
    try {
      await downloadPostBlob('/api/settings/data/backup', { passphrase: passphrase || null }, 'jobills-backup.json');
      setMsg(passphrase ? 'Encrypted snapshot saved to PostgreSQL and downloaded.' : 'SHA-256 verified snapshot saved to PostgreSQL and downloaded.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const verifyIntegrity = async () => {
    setMsg('');
    setErr('');
    try {
      const res = await api('/api/settings/data/verify-integrity', { method: 'POST' });
      setIntegrity(res);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const restoreBackup = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    const file = (e.currentTarget.elements.namedItem('backupFile') as HTMLInputElement).files?.[0];
    if (!file) return;
    if (!confirmRestore) {
      setErr('Please tick the restore confirmation checkbox.');
      return;
    }
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('confirm', 'true');
      fd.append('passphrase', restorePass);
      const r = await fetch(`${API}/api/settings/data/restore`, { method: 'POST', headers: authHeaders(), body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Restore failed');
      setMsg(`Pre-restore snapshot saved. Restore complete: ${d.restored.customers} customers, ${d.restored.products} products, ${d.restored.voucher_series} series added.`);
      setConfirmRestore(false);
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const uploadCsv = async (kind: 'customers' | 'products', file: File) => {
    setMsg('');
    setErr('');
    try {
      const fd = new FormData();
      fd.append('file', file);
      const r = await fetch(`${API}/api/settings/data/import/${kind}`, { method: 'POST', headers: authHeaders(), body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Import failed');
      setMsg(`Imported ${kind}: ${d.created} created, ${d.skipped} duplicates skipped.${d.errors?.length ? ` (${d.errors.length} row errors)` : ''}`);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="classification-preview preview-settled">
        <strong>Long-Term Invoice Durability:</strong> Every issued invoice stores immutable business, customer, and line-item snapshots directly in PostgreSQL, backed by SHA-256 verified server backup snapshots and pre-restore safety copies.
      </div>

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="grid">
        <div className="card">
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Database size={18} /> Durable Snapshots &amp; Integrity Check
          </h2>
          <p className="muted-note">
            Last verified backup:{' '}
            <strong>{bundle.data.last_backup_at ? new Date(bundle.data.last_backup_at).toLocaleString('en-IN') : 'Never taken'}</strong>
          </p>
          <label>
            Optional Encryption Passphrase (PBKDF2 + AES/Fernet)
            <input type="password" value={passphrase} onChange={(e) => setPassphrase(e.target.value)} placeholder="Leave blank for SHA-256 verified JSON" />
          </label>
          <div className="row-gap">
            <button type="button" className="primary" disabled={!canBackup} onClick={() => void downloadBackup()}>
              <Download size={14} /> Create &amp; Download Snapshot
            </button>
            <button type="button" className="secondary" disabled={!canBackup} onClick={() => void verifyIntegrity()}>
              <CheckCircle2 size={14} /> Verify All Invoices &amp; Backups
            </button>
          </div>

          {integrity && (
            <div className={`classification-preview ${integrity.healthy ? 'preview-settled' : 'preview-info'}`} style={{ marginTop: 12 }}>
              <strong>{integrity.healthy ? 'All Records Healthy' : 'Issues Detected'}:</strong>{' '}
              {integrity.verified_snapshots}/{integrity.issued_invoices} issued invoices have intact immutable snapshots;{' '}
              {integrity.verified_ledger_links}/{integrity.issued_invoices} ledger debits reconcile;{' '}
              {integrity.stored_backups} stored snapshots ({integrity.corrupted_backups} corrupted).
            </div>
          )}

          {isOwner && (
            <form onSubmit={restoreBackup} style={{ marginTop: 18, paddingTop: 14, borderTop: '1px solid #e2e8f0' }}>
              <h3>Safe Restore (Auto-snapshots current data first)</h3>
              <label>Backup JSON / .enc.json<input name="backupFile" required type="file" accept=".json" /></label>
              <label>Passphrase (if encrypted)<input type="password" value={restorePass} onChange={(e) => setRestorePass(e.target.value)} /></label>
              <div className="settings-check-row">
                <label htmlFor="conf-restore">I confirm restoring non-duplicate master records</label>
                <input id="conf-restore" type="checkbox" checked={confirmRestore} onChange={(e) => setConfirmRestore(e.target.checked)} />
              </div>
              <button type="submit" className="secondary" style={{ marginTop: 10 }}><Upload size={14} /> Restore Backup</button>
            </form>
          )}
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>CSV Exports &amp; Bulk Catalogue Imports</h2>
          <div className="row-gap" style={{ marginBottom: 18 }}>
            <button type="button" className="secondary" onClick={() => openAuthBlob('/api/settings/data/export/invoices', 'invoices-export.csv')}>
              <Download size={14} /> Export Invoices CSV
            </button>
            <button type="button" className="secondary" onClick={() => openAuthBlob('/api/settings/data/export/customers', 'customers-export.csv')}>
              <Download size={14} /> Export Customers CSV
            </button>
            <button type="button" className="secondary" onClick={() => openAuthBlob('/api/settings/data/export/payments', 'payments-export.csv')}>
              <Download size={14} /> Export Payments CSV
            </button>
          </div>

          <h3>Import Customers CSV</h3>
          <p className="muted-note" style={{ fontSize: 12 }}>Headers: <code>Company Name, Billing Address, State, State Code, GSTIN, Area, Phone, Email</code></p>
          <input type="file" accept=".csv,text/csv" onChange={(e) => e.target.files?.[0] && void uploadCsv('customers', e.target.files[0])} />

          <h3 style={{ marginTop: 16 }}>Import Products CSV</h3>
          <p className="muted-note" style={{ fontSize: 12 }}>Headers: <code>Name, Description, HSN, Unit, Default Rate, GST Rate</code></p>
          <input type="file" accept=".csv,text/csv" onChange={(e) => e.target.files?.[0] && void uploadCsv('products', e.target.files[0])} />
        </div>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>PostgreSQL Backup Snapshot History ({backups.length})</h2>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>Created</th><th>Label</th><th>Records</th><th>Size</th><th>SHA-256</th><th>Encryption</th><th /></tr></thead>
            <tbody>
              {backups.length === 0 && <tr><td colSpan={7}>No snapshots stored yet. Click "Create &amp; Download Snapshot" above to archive your business state in PostgreSQL.</td></tr>}
              {backups.map((b) => (
                <tr key={b.id}>
                  <td>{b.created_at ? new Date(b.created_at).toLocaleString('en-IN') : '-'}</td>
                  <td><strong>{b.label}</strong></td>
                  <td>{b.record_counts.invoices ?? 0} inv · {b.record_counts.customers ?? 0} cust · {b.record_counts.payments ?? 0} pmt</td>
                  <td>{(b.size_bytes / 1024).toFixed(1)} KB</td>
                  <td><code>{b.checksum_sha256.slice(0, 12)}...</code></td>
                  <td>{b.encrypted ? 'AES/Fernet' : 'Verified JSON'}</td>
                  <td>
                    <button type="button" className="secondary" onClick={() => openAuthBlob(`/api/settings/data/backups/${b.id}/download`, `solution-ultimate-backup-${b.id}.${b.encrypted ? 'enc.json' : 'json'}`)}>
                      Download
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/* 7. Audit Logs */
export function AuditLogsSection({ bundle }: { bundle: SettingsBundle }) {
  const [logs, setLogs] = useState<{ total: number; page: number; items: any[] }>({ total: 0, page: 1, items: [] });
  const [entity, setEntity] = useState('');
  const [action, setAction] = useState('');
  const [page, setPage] = useState(1);
  const [err, setErr] = useState('');

  const canView = ['DEVELOPER', 'ADMIN'].includes(bundle.user.role);

  useEffect(() => {
    if (!canView) return;
    const params = new URLSearchParams({ page: String(page), page_size: '25' });
    if (entity) params.set('entity_type', entity);
    if (action) params.set('action', action);
    api<typeof logs>(`/api/settings/audit-logs?${params.toString()}`)
      .then(setLogs)
      .catch((e) => setErr(e.message));
  }, [canView, page, entity, action]);

  if (!canView) {
    return (
      <div className="card">
        <p className="muted-note">Audit logs are restricted to Developer and Admin accounts.</p>
      </div>
    );
  }

  return (
    <div className="card">
      <div className="card-head-row">
        <div>
          <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <History size={18} /> Immutable Audit Trail ({logs.total})
          </h2>
          <p className="muted-note" style={{ marginTop: 4 }}>Append-only audit history of configuration, billing, payment, and access changes.</p>
        </div>
        <div className="row-gap">
          <select style={{ width: 170, margin: 0 }} value={entity} onChange={(e) => { setEntity(e.target.value); setPage(1); }}>
            <option value="">All Entities</option>
            <option value="BUSINESS_SETTINGS">Settings</option>
            <option value="INVOICE">Invoices</option>
            <option value="PAYMENT">Payments</option>
            <option value="USER">Users</option>
            <option value="BACKUP">Backups</option>
            <option value="FEEDBACK">Feedback</option>
          </select>
          <input style={{ width: 190, margin: 0 }} value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }} placeholder="Search action..." />
        </div>
      </div>

      {err && <p className="error">{err}</p>}

      <div style={{ overflowX: 'auto' }}>
        <table>
          <thead><tr><th>Timestamp</th><th>User</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
          <tbody>
            {logs.items.length === 0 && <tr><td colSpan={5}>No audit log entries found.</td></tr>}
            {logs.items.map((r) => (
              <tr key={r.id}>
                <td>{r.created_at ? new Date(r.created_at).toLocaleString('en-IN') : '-'}</td>
                <td>{r.user_email || `User #${r.user_id || '-'}`}</td>
                <td><span className="badge badge-invoice">{r.action}</span></td>
                <td>{r.entity_type}{r.entity_id ? ` #${r.entity_id}` : ''}</td>
                <td>{r.details}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="row-gap" style={{ marginTop: 12 }}>
        <button type="button" className="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
        <span className="muted-note">Page {page}</span>
        <button type="button" className="secondary" disabled={page * 25 >= logs.total} onClick={() => setPage((p) => p + 1)}>Next</button>
      </div>
    </div>
  );
}

/* 8. About & Support (Mailto redirect + Sign Out + Calm Secure Multi-Step Delete Account) */
export function AboutSupportSection({ bundle }: { bundle: SettingsBundle }) {
  const nav = useNavigate();
  const { signOut } = useAuth();
  const supportEmail = bundle.support_email || 'jyothisumitravaddi@gmail.com';
  const [deleteStep, setDeleteStep] = useState<0 | 1 | 2>(0);
  const [confirmAck, setConfirmAck] = useState(false);
  const [confirmPhrase, setConfirmPhrase] = useState('');
  const [password, setPassword] = useState('');
  const [confirmEmail, setConfirmEmail] = useState('');
  const [delErr, setDelErr] = useState('');
  const [deleting, setDeleting] = useState(false);

  const isGoogle = bundle.user.auth_provider === 'google';

  const helpMailto = `mailto:${supportEmail}?subject=${encodeURIComponent(`[Jobills Help] ${bundle.profile.name}`)}&body=${encodeURIComponent(`Business: ${bundle.profile.name}\nUser: ${bundle.user.email}\n\nHow can we help?\n`)}`;
  const bugMailto = `mailto:${supportEmail}?subject=${encodeURIComponent(`[Jobills Bug Report] ${bundle.profile.name}`)}&body=${encodeURIComponent(`Business: ${bundle.profile.name}\nUser: ${bundle.user.email}\nApp Version: v0.2.0\n\nDescribe the issue:\n`)}`;

  const executeDelete = async (e: React.FormEvent) => {
    e.preventDefault();
    setDelErr('');
    setDeleting(true);
    try {
      await api('/api/auth/delete-account', {
        method: 'POST',
        body: JSON.stringify({
          confirmation_text: confirmPhrase,
          password: isGoogle ? null : password,
          confirm_email: isGoogle ? confirmEmail : null,
        }),
      });
      signOut();
      nav('/login');
    } catch (err) {
      setDelErr((err as Error).message);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <>
      <div className="grid">
        <div className="card">
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Info size={18} /> Jobills
          </h2>
          <p><strong>Invoice &amp; Billing System</strong> · Release v0.2.0</p>
          <p className="muted-note">Built with dual-database separation (Developer Registry DB + isolated Customer/Invoice/Product DB), verified OTP &amp; Google sign-in, and immutable GST ledger records.</p>
          <h3>Release Notes (v0.2.0)</h3>
          <ul style={{ paddingLeft: 18, fontSize: 13.5, lineHeight: 1.6 }}>
            <li>Email OTP registration, Google Sign-In, and post-auth business onboarding.</li>
            <li>30-minute single-use password reset links + 5-attempt alerts &amp; 1-hour lockouts.</li>
            <li>PostgreSQL snapshot backups &amp; invoice integrity verification.</li>
            <li>Categorized Invoice History and Developer Feedback channel.</li>
          </ul>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>Support, Session &amp; Account Closure</h2>
          <ul className="clean-list" style={{ marginTop: 0 }}>
            <li><strong>Developer / Support Mail</strong><span>{supportEmail}</span></li>
            <li><strong>Business</strong><span>{bundle.profile.name}</span></li>
            <li><strong>Signed In As</strong><span>{bundle.user.email} ({bundle.user.role})</span></li>
            <li>
              <strong>Need Help?</strong>
              <a className="link-btn" href={helpMailto}><Mail size={14} /> Email Support</a>
            </li>
            <li>
              <strong>Found an Issue?</strong>
              <a className="link-btn" href={bugMailto}><Mail size={14} /> Report a Bug via Email</a>
            </li>
          </ul>
          <div className="actions row-gap">
            <button type="button" className="secondary" onClick={() => { signOut(); nav('/login'); }}>
              <LogOut size={14} /> Sign Out
            </button>
            <button
              type="button"
              className="plain"
              onClick={() => {
                setDeleteStep(1);
                setConfirmAck(false);
                setConfirmPhrase('');
                setPassword('');
                setConfirmEmail('');
                setDelErr('');
              }}
            >
              <Trash2 size={14} /> Delete Account
            </button>
          </div>
        </div>
      </div>

      {deleteStep > 0 && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <ShieldAlert size={20} style={{ color: '#b42318' }} />
              {deleteStep === 1 ? 'Before You Close Your Account' : 'Final Account Deletion Verification'}
            </h2>

            {deleteStep === 1 ? (
              <>
                <p className="muted-note">
                  Closing your account will deactivate access to <strong>{bundle.profile.name}</strong> and sign out all sessions. Before proceeding, we strongly recommend downloading a copy of your invoices and records.
                </p>
                <div className="row-gap" style={{ marginBottom: 14 }}>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => void downloadPostBlob('/api/settings/data/backup', { passphrase: null }, 'final-account-backup.json')}
                  >
                    <Download size={14} /> Download Final Backup First
                  </button>
                </div>
                <div className="settings-check-row">
                  <label htmlFor="del-ack">I understand this will permanently disable my login and close this account.</label>
                  <input id="del-ack" type="checkbox" checked={confirmAck} onChange={(e) => setConfirmAck(e.target.checked)} />
                </div>
                <div className="row-gap" style={{ marginTop: 16 }}>
                  <button
                    type="button"
                    className="plain"
                    disabled={!confirmAck}
                    onClick={() => setDeleteStep(2)}
                  >
                    Continue to Final Verification
                  </button>
                  <button type="button" className="secondary" onClick={() => setDeleteStep(0)}>Keep My Account</button>
                </div>
              </>
            ) : (
              <form onSubmit={executeDelete}>
                <p className="muted-note">
                  To confirm permanently closing <strong>{bundle.user.email}</strong>, please enter your verification below.
                </p>
                {delErr && <div className="error">{delErr}</div>}
                <label>
                  Type <code>DELETE MY ACCOUNT</code>
                  <input
                    required
                    value={confirmPhrase}
                    onChange={(e) => setConfirmPhrase(e.target.value)}
                    placeholder="DELETE MY ACCOUNT"
                  />
                </label>
                {isGoogle ? (
                  <label>
                    Confirm Registered Google Email
                    <input
                      type="email"
                      required
                      value={confirmEmail}
                      onChange={(e) => setConfirmEmail(e.target.value)}
                      placeholder={bundle.user.email}
                    />
                  </label>
                ) : (
                  <label>
                    Confirm Current Password
                    <input
                      type="password"
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                  </label>
                )}
                <div className="row-gap" style={{ marginTop: 14 }}>
                  <button type="submit" className="plain" disabled={deleting}>
                    {deleting ? 'Closing Account...' : 'Permanently Delete Account'}
                  </button>
                  <button type="button" className="secondary" onClick={() => setDeleteStep(0)}>Cancel</button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </>
  );
}

/* 9. Feedback Session */
export function FeedbackSettingsSection({ bundle }: { bundle: SettingsBundle }) {
  const [category, setCategory] = useState('General');
  const [rating, setRating] = useState(5);
  const [subject, setSubject] = useState('');
  const [message, setMessage] = useState('');
  const [history, setHistory] = useState<any[]>([]);
  const [notice, setNotice] = useState('');
  const [err, setErr] = useState('');

  const loadHistory = () => {
    api<any[]>('/api/settings/feedback').then(setHistory).catch(() => {});
  };
  useEffect(() => { loadHistory(); }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice('');
    setErr('');
    try {
      await api('/api/settings/feedback', {
        method: 'POST',
        body: JSON.stringify({ category, rating: Number(rating), subject, message }),
      });
      setSubject('');
      setMessage('');
      setNotice('Thank you! Your feedback has been recorded in our developer database.');
      loadHistory();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div className="grid">
      <form className="card" onSubmit={submit}>
        <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <MessageSquare size={18} /> Share Feedback with the Developer
        </h2>
        <p className="muted-note">Tell us how Jobills works for {bundle.profile.name} or suggest improvements.</p>
        {notice && <p className="notice">{notice}</p>}
        {err && <p className="error">{err}</p>}
        <div className="item">
          <label>
            Topic
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="General">General Feedback</option>
              <option value="Feature Request">Feature Request</option>
              <option value="UI / UX">UI &amp; Workflow</option>
              <option value="Invoice / PDF">Invoice &amp; PDF Layout</option>
              <option value="Performance / Bug">Bug / Performance</option>
            </select>
          </label>
          <label>
            Satisfaction Rating (1-5)
            <select value={String(rating)} onChange={(e) => setRating(Number(e.target.value))}>
              <option value="5">5 — Excellent</option>
              <option value="4">4 — Good</option>
              <option value="3">3 — Okay</option>
              <option value="2">2 — Needs Work</option>
              <option value="1">1 — Poor</option>
            </select>
          </label>
        </div>
        <label>Subject<input required value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="Short summary" /></label>
        <label>Your Feedback<textarea required rows={4} value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Share details, workflow ideas, or issues..." /></label>
        <button type="submit" className="primary">Submit Feedback</button>
      </form>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Your Submitted Feedback ({history.length})</h2>
        <ul className="clean-list" style={{ marginTop: 0 }}>
          {history.length === 0 && <li><span className="muted-note">No feedback submitted yet.</span></li>}
          {history.map((f) => (
            <li key={f.id} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%' }}>
                <strong>{f.subject}</strong>
                <span className="badge badge-invoice">{f.category} · {f.rating}/5</span>
              </div>
              <small className="muted-note">{f.message}</small>
              <small className="muted-note">{f.created_at ? new Date(f.created_at).toLocaleString('en-IN') : ''}</small>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/* 10. Developer Portal (All Businesses & Users) */
export function DeveloperPortalSection() {
  const nav = useNavigate();
  const [data, setData] = useState<{
    businesses: {
      id: number;
      name: string;
      gstin: string | null;
      state: string;
      active: boolean;
      owner_email: string;
      invoice_count: number;
      customer_count: number;
      product_count: number;
      created_at: string | null;
    }[];
    users: {
      id: number;
      email: string;
      full_name: string;
      role: string;
      business_id: number | null;
      auth_provider: string;
      active: boolean;
      last_login_at: string | null;
    }[];
    feedback: {
      id: number;
      business_name: string;
      user_email: string;
      category: string;
      rating: number;
      subject: string;
      message: string;
      created_at: string | null;
    }[];
  } | null>(null);
  const [err, setErr] = useState('');
  const [msg, setMsg] = useState('');

  const load = async () => {
    try {
      const res = await api<typeof data>('/api/developer/accounts');
      setData(res);
      setErr('');
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const openBusiness = (b: { id: number; name: string }) => {
    localStorage.setItem('dev_business_id', String(b.id));
    localStorage.setItem('dev_business_name', b.name);
    nav('/dashboard');
    window.location.reload();
  };

  const toggleUserActive = async (userId: number) => {
    setMsg('');
    setErr('');
    try {
      const res = await api<{ id: number; active: boolean }>(`/api/developer/users/${userId}/toggle-active`, { method: 'POST' });
      setMsg(`User #${res.id} is now ${res.active ? 'Active' : 'Disabled'}.`);
      await load();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="card">
        <div className="card-head-row">
          <div>
            <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
              <Shield size={18} /> Developer Control Center — Registered Businesses ({data?.businesses.length ?? 0})
            </h2>
            <p className="muted-note" style={{ marginTop: 4 }}>
              As Developer, you can inspect and open any registered business account across Jobills.
            </p>
          </div>
          {localStorage.getItem('dev_business_id') && (
            <button
              type="button"
              className="secondary"
              style={{ width: 'auto', margin: 0 }}
              onClick={() => {
                localStorage.removeItem('dev_business_id');
                localStorage.removeItem('dev_business_name');
                window.location.reload();
              }}
            >
              Clear Active Selection
            </button>
          )}
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Business Name</th>
                <th>Owner Email</th>
                <th>GSTIN / State</th>
                <th>Invoices / Customers / Products</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(data?.businesses || []).map((b) => (
                <tr key={b.id}>
                  <td>#{b.id}</td>
                  <td><strong>{b.name}</strong></td>
                  <td>{b.owner_email}</td>
                  <td>{b.gstin || 'Unregistered'} · {b.state}</td>
                  <td>{b.invoice_count} inv / {b.customer_count} cust / {b.product_count} prod</td>
                  <td>
                    <span className={`badge ${b.active ? 'badge-paid' : 'badge-muted'}`}>
                      {b.active ? 'Active' : 'Disabled'}
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="primary"
                      style={{ width: 'auto', margin: 0, padding: '6px 12px' }}
                      onClick={() => openBusiness(b)}
                    >
                      Open Account
                    </button>
                  </td>
                </tr>
              ))}
              {data && data.businesses.length === 0 && (
                <tr>
                  <td colSpan={7} className="muted-note">No businesses registered yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>All Platform Users ({data?.users.length ?? 0})</h2>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Business ID</th>
                <th>Status</th>
                <th>Last Login</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(data?.users || []).map((u) => (
                <tr key={u.id}>
                  <td>#{u.id}</td>
                  <td><strong>{u.full_name}</strong></td>
                  <td>{u.email}</td>
                  <td><span className="badge badge-invoice">{u.role}</span></td>
                  <td>{u.business_id ? `#${u.business_id}` : '-'}</td>
                  <td>
                    <span className={`badge ${u.active ? 'badge-paid' : 'badge-muted'}`}>
                      {u.active ? 'Active' : 'Disabled'}
                    </span>
                  </td>
                  <td>{u.last_login_at ? new Date(u.last_login_at).toLocaleString('en-IN') : 'Never'}</td>
                  <td>
                    {u.role !== 'DEVELOPER' && (
                      <button
                        type="button"
                        className="secondary"
                        style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                        onClick={() => void toggleUserActive(u.id)}
                      >
                        {u.active ? 'Disable' : 'Enable'}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {data && data.feedback.length > 0 && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>User Feedback ({data.feedback.length})</h2>
          <ul className="clean-list" style={{ marginTop: 0 }}>
            {data.feedback.map((f) => (
              <li key={f.id} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%' }}>
                  <strong>{f.subject} — {f.business_name} ({f.user_email})</strong>
                  <span className="badge badge-invoice">{f.category} · {f.rating}/5</span>
                </div>
                <small className="muted-note">{f.message}</small>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
