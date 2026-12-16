import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Shield } from 'lucide-react';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';

interface DevAccountsPayload {
  businesses: {
    id: number;
    name: string;
    gstin: string | null;
    state: string;
    status: 'ACTIVE' | 'SUSPENDED' | 'ARCHIVED';
    suspended_reason: string | null;
    active: boolean;
    owner_email: string;
    invoice_count: number;
    customer_count: number;
    product_count: number;
  }[];
  users: {
    id: number;
    email: string;
    full_name: string;
    role: string;
    is_developer: boolean;
    business_id: number | null;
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
  platform_audit_logs: {
    id: number;
    actor_user_id: number | null;
    target_business_id: number | null;
    action: string;
    details: string;
    created_at: string | null;
  }[];
}

export function DeveloperConsolePage({ Shell }: { Shell: React.ComponentType<{ children: React.ReactNode }> }) {
  const nav = useNavigate();
  const { refreshAuth } = useAuth();
  const [data, setData] = useState<DevAccountsPayload | null>(null);
  const [health, setHealth] = useState<{ status: string } | null>(null);
  const [providers, setProviders] = useState<{ email_configured: boolean; google_enabled: boolean } | null>(null);
  const [supportModalBiz, setSupportModalBiz] = useState<{ id: number; name: string } | null>(null);
  const [supportReason, setSupportReason] = useState('');
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const load = async () => {
    try {
      const [accountsRes, healthRes, provRes] = await Promise.all([
        api<DevAccountsPayload>('/api/developer/accounts'),
        api<{ status: string }>('/api/health'),
        api<{ email_configured: boolean; google_enabled: boolean }>('/api/auth/providers'),
      ]);
      setData(accountsRes);
      setHealth(healthRes);
      setProviders(provRes);
      setErr('');
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const toggleBusinessStatus = async (b: DevAccountsPayload['businesses'][number]) => {
    setMsg('');
    setErr('');
    const nextStatus = b.status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE';
    const reason =
      nextStatus === 'SUSPENDED'
        ? window.prompt(`Reason for suspending ${b.name}:`, 'Administrative suspension') || ''
        : '';
    if (nextStatus === 'SUSPENDED' && !reason.trim()) return;
    try {
      await api(`/api/developer/businesses/${b.id}/status`, {
        method: 'POST',
        body: JSON.stringify({ status: nextStatus, reason: reason || null }),
      });
      setMsg(`${b.name} is now ${nextStatus}.`);
      await load();
    } catch (e) {
      setErr((e as Error).message);
    }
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

  const startSupportSession = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supportModalBiz) return;
    setErr('');
    try {
      const res = await api<{ id: number; business_id: number }>('/api/developer/support-sessions', {
        method: 'POST',
        body: JSON.stringify({ business_id: supportModalBiz.id, reason: supportReason, duration_minutes: 30 }),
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

  const activeBizCount = (data?.businesses || []).filter((b) => b.status === 'ACTIVE').length;
  const suspendedBizCount = (data?.businesses || []).filter((b) => b.status === 'SUSPENDED').length;

  return (
    <Shell>
      <header>
        <div>
          <h1 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Shield size={22} /> Developer Console
          </h1>
          <p>Platform administration, business status control, and audited read-only troubleshooting.</p>
        </div>
      </header>

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}
      {loading && <div className="card" style={{ marginBottom: 18 }}><p style={{ margin: 0 }}>Loading Developer Console...</p></div>}

      <div className="summary-strip" style={{ marginBottom: 18 }}>
        <div className="summary-box">
          <span>Businesses</span>
          <strong>{data?.businesses.length ?? 0} ({activeBizCount} active · {suspendedBizCount} suspended)</strong>
        </div>
        <div className="summary-box">
          <span>Platform Users</span>
          <strong>{data?.users.length ?? 0}</strong>
        </div>
        <div className="summary-box">
          <span>API / DB Status</span>
          <strong style={{ color: health?.status === 'ok' ? '#15803d' : '#b42318' }}>
            {health?.status === 'ok' ? 'Healthy' : 'Checking'}
          </strong>
        </div>
        <div className="summary-box">
          <span>Email &amp; Google Auth</span>
          <strong>
            {providers?.email_configured ? 'Email Ready' : 'Email Off'} · {providers?.google_enabled ? 'Google On' : 'Google Off'}
          </strong>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 18 }}>
        <h2 style={{ marginTop: 0 }}>Registered Businesses ({data?.businesses.length ?? 0})</h2>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Business</th>
                <th>Owner</th>
                <th>GSTIN / State</th>
                <th>Usage</th>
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
                  <td>{b.invoice_count} inv · {b.customer_count} cust · {b.product_count} prod</td>
                  <td>
                    <span className={`badge ${b.status === 'ACTIVE' ? 'badge-paid' : 'badge-muted'}`}>
                      {b.status}
                    </span>
                  </td>
                  <td>
                    <div className="row-gap">
                      <button
                        type="button"
                        className="secondary"
                        style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                        onClick={() => {
                          setSupportModalBiz({ id: b.id, name: b.name });
                          setSupportReason('');
                        }}
                      >
                        Inspect (Read-Only)
                      </button>
                      {b.status !== 'ARCHIVED' && (
                        <button
                          type="button"
                          className="plain"
                          style={{ width: 'auto', margin: 0, padding: '5px 10px' }}
                          onClick={() => void toggleBusinessStatus(b)}
                        >
                          {b.status === 'ACTIVE' ? 'Suspend' : 'Activate'}
                        </button>
                      )}
                    </div>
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

      <div className="card" style={{ marginBottom: 18 }}>
        <h2 style={{ marginTop: 0 }}>Platform Users ({data?.users.length ?? 0})</h2>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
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
                  <td>
                    <span className={`badge ${u.active ? 'badge-paid' : 'badge-muted'}`}>
                      {u.active ? 'Active' : 'Disabled'}
                    </span>
                  </td>
                  <td>{u.last_login_at ? new Date(u.last_login_at).toLocaleString('en-IN') : 'Never'}</td>
                  <td>
                    {!u.is_developer && (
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

      <div className="grid">
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Platform Audit Trail</h2>
          {!data?.platform_audit_logs.length ? (
            <p className="muted-note">No platform audit events recorded yet.</p>
          ) : (
            <ul className="clean-list" style={{ marginTop: 0 }}>
              {data.platform_audit_logs.slice(0, 20).map((a) => (
                <li key={a.id} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%' }}>
                    <strong>{a.action}</strong>
                    <small className="muted-note">{a.created_at ? new Date(a.created_at).toLocaleString('en-IN') : ''}</small>
                  </div>
                  <small className="muted-note">{a.details}</small>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>User Feedback ({data?.feedback.length ?? 0})</h2>
          {!data?.feedback.length ? (
            <p className="muted-note">No feedback submitted yet.</p>
          ) : (
            <ul className="clean-list" style={{ marginTop: 0 }}>
              {data.feedback.slice(0, 20).map((f) => (
                <li key={f.id} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%' }}>
                    <strong>{f.subject} — {f.business_name}</strong>
                    <span className="badge badge-invoice">{f.category} · {f.rating}/5</span>
                  </div>
                  <small className="muted-note">{f.message}</small>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {supportModalBiz && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={startSupportSession}>
            <h2>Start Read-Only Support Session</h2>
            <p className="muted-note">
              You are opening <strong>{supportModalBiz.name}</strong> in 30-minute read-only support mode. All viewed routes are logged to Platform Audit Logs and financial edits are disabled.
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
            <div className="row-gap" style={{ marginTop: 14 }}>
              <button type="submit" className="primary">Start Read-Only Inspection</button>
              <button type="button" className="secondary" onClick={() => setSupportModalBiz(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}
    </Shell>
  );
}
