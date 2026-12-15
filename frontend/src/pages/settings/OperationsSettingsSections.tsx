import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, Database, Download, History, Info, KeyRound, LogOut, Palette, Shield, Upload } from 'lucide-react';
import { API, api, authHeaders, downloadPostBlob, openAuthBlob } from '../../services/api';
import { applyAppearancePreferences } from './theme';
import { SettingsBundle } from './types';

interface BaseProps {
  bundle: SettingsBundle;
  onSaved: () => Promise<void>;
  onDirtyChange: (dirty: boolean) => void;
}

/* 7. Notifications & Reminders */
export function NotificationsSettingsSection({ bundle, onSaved, onDirtyChange }: BaseProps) {
  const [form, setForm] = useState(bundle.notifications);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canEdit = bundle.user.role === 'OWNER' || bundle.user.role === 'ADMIN';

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
        </div>

        <div>
          <h3>External Channel Readiness (Future Credentials Required)</h3>
          <div className="classification-preview preview-info" style={{ marginBottom: 12 }}>
            Email SMTP / Resend and WhatsApp Business API delivery require configuring external API credentials on your server environment; saving here prepares sender metadata only and will not claim live delivery until credentials are configured.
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

/* 8. Appearance & Preferences */
const ACCENTS = ['#175ea8', '#0891b2', '#0f766e', '#4f46e5', '#1d4ed8'];

export function AppearanceSettingsSection({ bundle, onSaved, onDirtyChange }: BaseProps) {
  const [form, setForm] = useState(bundle.appearance);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canEdit = bundle.user.role !== 'VIEWER';

  useEffect(() => {
    setForm(bundle.appearance);
    onDirtyChange(false);
  }, [bundle]);

  const setField = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => {
    const next = { ...form, [k]: v };
    setForm(next);
    applyAppearancePreferences(next);
    onDirtyChange(true);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/settings/appearance', {
        method: 'PUT',
        body: JSON.stringify({ ...form, invoice_preview_zoom: Number(form.invoice_preview_zoom) }),
      });
      onDirtyChange(false);
      applyAppearancePreferences(form);
      setMsg('Appearance and display preferences saved.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <form className="card" onSubmit={save}>
      <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
        <Palette size={18} /> Appearance &amp; Preferences
      </h2>
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="grid">
        <div>
          <div className="item">
            <label>
              Theme Mode
              <select disabled={!canEdit} value={form.theme_mode} onChange={(e) => setField('theme_mode', e.target.value as 'light' | 'dark')}>
                <option value="light">Light Theme (Default)</option>
                <option value="dark">Dark Theme</option>
              </select>
            </label>
            <label>
              Table Density
              <select disabled={!canEdit} value={form.table_density} onChange={(e) => setField('table_density', e.target.value as 'comfortable' | 'compact')}>
                <option value="comfortable">Comfortable</option>
                <option value="compact">Compact Rows</option>
              </select>
            </label>
          </div>
          <label>
            Brand Accent Colour (Blue / Cyan Presets)
            <div className="accent-swatches">
              {ACCENTS.map((hex) => (
                <button
                  key={hex}
                  type="button"
                  className={`accent-swatch ${form.accent_color.toLowerCase() === hex ? 'selected' : ''}`}
                  style={{ background: hex }}
                  onClick={() => canEdit && setField('accent_color', hex)}
                  aria-label={`Select accent ${hex}`}
                />
              ))}
              <input
                type="color"
                style={{ width: 44, height: 32, padding: 2, marginTop: 0 }}
                disabled={!canEdit}
                value={form.accent_color}
                onChange={(e) => setField('accent_color', e.target.value)}
              />
            </div>
          </label>
          <div className="settings-check-row">
            <label htmlFor="side-col">Compact Sidebar Mode by Default</label>
            <input id="side-col" type="checkbox" disabled={!canEdit} checked={form.sidebar_collapsed} onChange={(e) => setField('sidebar_collapsed', e.target.checked)} />
          </div>
        </div>

        <div>
          <div className="item">
            <label>
              Language
              <select disabled={!canEdit} value={form.language} onChange={(e) => setField('language', e.target.value)}>
                <option value="en">English (India)</option>
                <option value="hi">Hindi (Labels Coming Soon)</option>
              </select>
            </label>
            <label>
              Currency Symbol
              <select disabled={!canEdit} value={form.currency_display} onChange={(e) => setField('currency_display', e.target.value)}>
                <option value="₹">₹ (INR Rupee)</option>
                <option value="INR">INR</option>
              </select>
            </label>
          </div>
          <div className="item">
            <label>
              Default Landing Page
              <select disabled={!canEdit} value={form.default_landing_page} onChange={(e) => setField('default_landing_page', e.target.value)}>
                <option value="/dashboard">Business Dashboard</option>
                <option value="/invoices/new">Create Invoice</option>
                <option value="/invoices">Invoice History</option>
                <option value="/party-ledger">Customer Accounts</option>
              </select>
            </label>
            <label>
              Default Dashboard Period
              <select disabled={!canEdit} value={form.default_dashboard_period} onChange={(e) => setField('default_dashboard_period', e.target.value)}>
                <option value="fy">Current Financial Year</option>
                <option value="month">This Month</option>
                <option value="week">This Week</option>
                <option value="today">Today</option>
              </select>
            </label>
          </div>
          <label>
            Invoice Preview Zoom (%)
            <input type="number" min={50} max={200} step={10} disabled={!canEdit} value={form.invoice_preview_zoom} onChange={(e) => setField('invoice_preview_zoom', Number(e.target.value))} />
          </label>
        </div>
      </div>

      {canEdit && (
        <div className="actions row-gap">
          <button type="submit" className="primary">Save Appearance Preferences</button>
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setForm(bundle.appearance);
              applyAppearancePreferences(bundle.appearance);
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

/* 9. Security */
export function SecuritySettingsSection({ bundle, onSaved, onDirtyChange }: BaseProps) {
  const nav = useNavigate();
  const [sec, setSec] = useState<{
    session_timeout_minutes: number;
    two_factor_ready: boolean;
    recovery_email: string;
    token_version: number;
    login_events: { id: number; email: string; success: boolean; ip_address: string | null; failure_reason: string | null; created_at: string | null }[];
  } | null>(null);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canAdminSec = bundle.user.role === 'OWNER' || bundle.user.role === 'ADMIN';

  const loadSec = () => {
    api<typeof sec>('/api/settings/security').then(setSec).catch((e) => setErr(e.message));
  };
  useEffect(() => { loadSec(); }, []);

  const changePw = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      const res = await api<{ access_token: string }>('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      localStorage.setItem('token', res.access_token);
      setCurrentPassword('');
      setNewPassword('');
      setMsg('Password changed and session rotated securely.');
      loadSec();
    } catch (e) {
      setErr((e as Error).message);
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
    localStorage.clear();
    nav('/login');
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="grid">
        <form className="card" onSubmit={changePw}>
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <KeyRound size={18} /> Change Password &amp; Active Sessions
          </h2>
          <p className="muted-note">
            Current Session Version: <strong>v{sec?.token_version ?? 1}</strong> · Brute-force login protection is active (10 failed attempts lock for 5 min).
          </p>
          <label>Current Password<input type="password" required value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} /></label>
          <label>New Strong Password<input type="password" required value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="Min 8 chars (A-Z, a-z, 0-9)" /></label>
          <div className="row-gap">
            <button type="submit" className="primary">Update Password</button>
            <button type="button" className="plain" onClick={() => void logoutAll()}>Logout From All Devices</button>
          </div>
        </form>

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
            <label htmlFor="tfa-ready">Two-Factor Authentication Readiness (TOTP Ready Flag)</label>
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

/* 10. Data Management */
export function DataManagementSection({ bundle, onSaved }: BaseProps) {
  const [passphrase, setPassphrase] = useState('');
  const [restorePass, setRestorePass] = useState('');
  const [confirmRestore, setConfirmRestore] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const isOwner = bundle.user.role === 'OWNER';
  const canBackup = isOwner || bundle.user.role === 'ADMIN';

  const downloadBackup = async () => {
    setMsg('');
    setErr('');
    try {
      await downloadPostBlob('/api/settings/data/backup', { passphrase: passphrase || null }, 'solution-ultimate-backup.json');
      setMsg(passphrase ? 'Encrypted backup verified and downloaded.' : 'Backup verified with SHA-256 checksum and downloaded.');
      await onSaved();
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
      setMsg(`Restore complete: ${d.restored.customers} customers, ${d.restored.products} products, ${d.restored.voucher_series} series added.`);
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
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="grid">
        <div className="card">
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Database size={18} /> Verified Backup &amp; Encryption
          </h2>
          <p className="muted-note">
            Last verified manual backup:{' '}
            <strong>{bundle.data.last_backup_at ? new Date(bundle.data.last_backup_at).toLocaleString('en-IN') : 'Never taken'}</strong>
          </p>
          <label>
            Optional Encryption Passphrase (PBKDF2 + Fernet AES)
            <input type="password" value={passphrase} onChange={(e) => setPassphrase(e.target.value)} placeholder="Leave blank for SHA-256 verified JSON" />
          </label>
          <button type="button" className="primary" disabled={!canBackup} onClick={() => void downloadBackup()}>
            <Download size={14} /> Download Business Backup
          </button>

          {isOwner && (
            <form onSubmit={restoreBackup} style={{ marginTop: 18, paddingTop: 14, borderTop: '1px solid #e2e8f0' }}>
              <h3>Restore Master Data from Backup</h3>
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
          <p className="muted-note">Export business records cleanly or import master CSVs with automatic duplicate protection.</p>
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
    </div>
  );
}

/* 11. Audit Logs */
export function AuditLogsSection({ bundle }: { bundle: SettingsBundle }) {
  const [logs, setLogs] = useState<{ total: number; page: number; items: any[] }>({ total: 0, page: 1, items: [] });
  const [entity, setEntity] = useState('');
  const [action, setAction] = useState('');
  const [page, setPage] = useState(1);
  const [err, setErr] = useState('');

  const canView = ['OWNER', 'ADMIN', 'ACCOUNTANT'].includes(bundle.user.role);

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
        <p className="muted-note">Audit logs are restricted to Owner, Admin, and Accountant roles.</p>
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

/* 12. About & Support */
export function AboutSupportSection({ bundle }: { bundle: SettingsBundle }) {
  const nav = useNavigate();
  return (
    <div className="grid">
      <div className="card">
        <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <Info size={18} /> Solution Ultimate
        </h2>
        <p><strong>Invoice &amp; Billing System</strong> · Release v0.2.0</p>
        <p className="muted-note">Built for Indian GST invoicing, voucher series, party ledger accounting, manual BR/CR settlement classification, and multi-tenant isolation.</p>
        <h3>Release Notes (v0.2.0)</h3>
        <ul style={{ paddingLeft: 18, fontSize: 13.5, lineHeight: 1.6 }}>
          <li>12-category Settings &amp; Business Configuration suite persisted in PostgreSQL.</li>
          <li>Categorized Invoice History (light green paid / light blue unpaid) + party/day filters.</li>
          <li>Multi-user database storage, strong passwords, rate limiting, and role-based permissions.</li>
          <li>Period locking, FY closing, encrypted backup &amp; restore, and append-only audit logs.</li>
        </ul>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Support, Compliance &amp; Session</h2>
        <ul className="clean-list" style={{ marginTop: 0 }}>
          <li><strong>Business Licence</strong><span>Single/Multi-Tenant Commercial Edition ({bundle.profile.name})</span></li>
          <li><strong>Signed In Account</strong><span>{bundle.user.email} ({bundle.user.role})</span></li>
          <li><strong>Help &amp; Documentation</strong><a href="mailto:support@solutionultimate.app?subject=Solution%20Ultimate%20Help">Contact Support</a></li>
          <li><strong>Report a Bug</strong><a href="mailto:bugs@solutionultimate.app?subject=Bug%20Report">Submit Issue</a></li>
          <li><strong>Privacy &amp; Terms</strong><span>All business &amp; financial records are isolated per tenant in PostgreSQL.</span></li>
        </ul>
        <div className="actions row-gap">
          <button type="button" className="plain" onClick={() => { localStorage.clear(); nav('/login'); }}>
            <LogOut size={14} /> Sign Out of Session
          </button>
        </div>
      </div>
    </div>
  );
}
