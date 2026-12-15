import React, { useEffect, useState } from 'react';
import { KeyRound, ShieldCheck, UserPlus, Users as UsersIcon } from 'lucide-react';
import { api } from '../services/api';

type UserRoleType = 'OWNER' | 'ADMIN' | 'ACCOUNTANT' | 'STAFF' | 'VIEWER';

interface UserRecord {
  id: number;
  email: string;
  full_name: string;
  role: UserRoleType;
  active: boolean;
  business_id: number | null;
  created_at: string;
  last_login_at: string | null;
}

const ROLE_LABELS: Record<UserRoleType, string> = {
  OWNER: 'Owner (Full Control & Users)',
  ADMIN: 'Admin (Users, Settings & Finance)',
  ACCOUNTANT: 'Accountant (Ledger, Payments & Reports)',
  STAFF: 'Staff (Invoices, Customers & Products)',
  VIEWER: 'Viewer (Read-Only Access)',
};

export function UsersPage({
  Shell,
  embedded = false,
}: {
  Shell: React.ComponentType<{ children: React.ReactNode }>;
  embedded?: boolean;
}) {
  const [me, setMe] = useState<UserRecord | null>(null);
  const [users, setUsers] = useState<UserRecord[]>([]);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  // Create user form
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<UserRoleType>('STAFF');

  // Password reset modal state
  const [resetTarget, setResetTarget] = useState<UserRecord | null>(null);
  const [resetPassword, setResetPassword] = useState('');

  // Change my password
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');

  const canManageUsers = me?.role === 'OWNER' || me?.role === 'ADMIN';

  const load = async () => {
    try {
      const profile = await api<UserRecord>('/api/auth/me');
      setMe(profile);
      if (profile.role === 'OWNER' || profile.role === 'ADMIN') {
        const list = await api<UserRecord[]>('/api/users');
        setUsers(list);
      }
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const createUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/users', {
        method: 'POST',
        body: JSON.stringify({
          full_name: fullName,
          email,
          password,
          role,
        }),
      });
      setFullName('');
      setEmail('');
      setPassword('');
      setRole('STAFF');
      setMsg('User created and stored in PostgreSQL database.');
      await load();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const changeRole = async (u: UserRecord, nextRole: UserRoleType) => {
    setMsg('');
    setErr('');
    try {
      await api(`/api/users/${u.id}`, {
        method: 'PUT',
        body: JSON.stringify({ role: nextRole }),
      });
      setMsg(`Updated role for ${u.full_name} to ${nextRole}. Existing sessions were invalidated.`);
      await load();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const toggleActive = async (u: UserRecord) => {
    setMsg('');
    setErr('');
    try {
      await api(`/api/users/${u.id}`, {
        method: 'PUT',
        body: JSON.stringify({ active: !u.active }),
      });
      setMsg(`${u.full_name} is now ${!u.active ? 'Active' : 'Inactive'}.`);
      await load();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const submitResetPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resetTarget) return;
    setMsg('');
    setErr('');
    try {
      await api(`/api/users/${resetTarget.id}/reset-password`, {
        method: 'POST',
        body: JSON.stringify({ new_password: resetPassword }),
      });
      setMsg(`Password reset for ${resetTarget.email}. User must sign in again.`);
      setResetTarget(null);
      setResetPassword('');
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const changeOwnPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      const res = await api<{ access_token: string }>('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      if (res.access_token) {
        localStorage.setItem('token', res.access_token);
      }
      setCurrentPassword('');
      setNewPassword('');
      setMsg('Your password has been updated and your session token refreshed.');
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const fmtDate = (iso: string | null) => {
    if (!iso) return 'Never';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('en-IN');
  };

  const body = (
    <>
      {!embedded && (
        <header>
          <div>
            <h1>Users &amp; Access Control</h1>
            <p>Manage team accounts in PostgreSQL with role-based permissions and session security.</p>
          </div>
          {me && (
            <div className="dash-meta-pill">
              <span>Signed In As</span>
              <strong>{me.full_name} ({me.role})</strong>
            </div>
          )}
        </header>
      )}

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      {canManageUsers ? (
        <>
          <div className="dash-two-col" style={{ marginBottom: 18 }}>
            <div className="card">
              <div className="card-head-row">
                <div>
                  <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
                    <UserPlus size={18} /> Add New User
                  </h2>
                  <p className="muted-note" style={{ marginTop: 4 }}>
                    New users are persisted directly in the PostgreSQL <code>users</code> table under your business.
                  </p>
                </div>
              </div>
              <form className="grid" onSubmit={createUser}>
                <label>
                  Full Name
                  <input
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="e.g. Ramesh Kumar"
                  />
                </label>
                <label>
                  Email Address
                  <input
                    required
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="user@company.com"
                  />
                </label>
                <label>
                  Temporary Password
                  <input
                    required
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Min 8 chars (A-Z, a-z, 0-9)"
                  />
                </label>
                <label>
                  Assigned Role
                  <select value={role} onChange={(e) => setRole(e.target.value as UserRoleType)}>
                    {me?.role === 'OWNER' && <option value="ADMIN">{ROLE_LABELS.ADMIN}</option>}
                    <option value="ACCOUNTANT">{ROLE_LABELS.ACCOUNTANT}</option>
                    <option value="STAFF">{ROLE_LABELS.STAFF}</option>
                    <option value="VIEWER">{ROLE_LABELS.VIEWER}</option>
                  </select>
                </label>
                <div style={{ gridColumn: '1 / -1' }}>
                  <button className="primary" type="submit">Create User Account</button>
                </div>
              </form>
            </div>

            <div className="card">
              <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
                <ShieldCheck size={18} /> Authorization Roles
              </h2>
              <ul className="clean-list" style={{ marginTop: 0 }}>
                <li><strong>OWNER</strong><span>Full business control, templates, voucher series, finance &amp; users</span></li>
                <li><strong>ADMIN</strong><span>Manage staff/accountant users, templates, settings &amp; all billing</span></li>
                <li><strong>ACCOUNTANT</strong><span>Record/edit/reverse payments, opening balances, adjustments, cancel invoices</span></li>
                <li><strong>STAFF</strong><span>Create/issue invoices, manage customers &amp; products</span></li>
                <li><strong>VIEWER</strong><span>Read-only access to dashboard, invoices, ledger &amp; exports</span></li>
              </ul>
            </div>
          </div>

          <div className="card" style={{ marginBottom: 18 }}>
            <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
              <UsersIcon size={18} /> Registered Users ({users.length})
            </h2>
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th>Created</th>
                    <th>Last Login</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => {
                    const isOwner = u.role === 'OWNER';
                    const isSelf = me?.id === u.id;
                    const lockedForAdmin = me?.role === 'ADMIN' && (u.role === 'OWNER' || u.role === 'ADMIN') && !isSelf;
                    return (
                      <tr key={u.id}>
                        <td>#{u.id}</td>
                        <td><strong>{u.full_name}</strong>{isSelf ? ' (You)' : ''}</td>
                        <td>{u.email}</td>
                        <td>
                          {isOwner || lockedForAdmin ? (
                            <span className="badge badge-invoice">{u.role}</span>
                          ) : (
                            <select
                              value={u.role}
                              onChange={(e) => void changeRole(u, e.target.value as UserRoleType)}
                              style={{ minWidth: 130 }}
                            >
                              {me?.role === 'OWNER' && <option value="ADMIN">ADMIN</option>}
                              <option value="ACCOUNTANT">ACCOUNTANT</option>
                              <option value="STAFF">STAFF</option>
                              <option value="VIEWER">VIEWER</option>
                            </select>
                          )}
                        </td>
                        <td>
                          <span className={`badge ${u.active ? 'badge-paid' : 'badge-muted'}`}>
                            {u.active ? 'Active' : 'Disabled'}
                          </span>
                        </td>
                        <td>{fmtDate(u.created_at)}</td>
                        <td>{fmtDate(u.last_login_at)}</td>
                        <td>
                          <div className="row-gap">
                            {!lockedForAdmin && (
                              <button
                                type="button"
                                className="secondary"
                                onClick={() => {
                                  setResetTarget(u);
                                  setResetPassword('');
                                }}
                              >
                                Reset Password
                              </button>
                            )}
                            {!isOwner && !isSelf && !lockedForAdmin && (
                              <button type="button" className="plain" onClick={() => void toggleActive(u)}>
                                {u.active ? 'Disable' : 'Enable'}
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : (
        <div className="card" style={{ marginBottom: 18 }}>
          <p className="muted-note" style={{ margin: 0 }}>
            User directory and role management are restricted to <strong>OWNER</strong> and <strong>ADMIN</strong> accounts.
          </p>
        </div>
      )}

      <div className="card">
        <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <KeyRound size={18} /> Change My Password
        </h2>
        <form className="grid" onSubmit={changeOwnPassword}>
          <label>
            Current Password
            <input
              type="password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </label>
          <label>
            New Strong Password
            <input
              type="password"
              required
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Min 8 chars (uppercase, lowercase, digit)"
            />
          </label>
          <div style={{ alignSelf: 'end' }}>
            <button type="submit" className="primary">Update Password</button>
          </div>
        </form>
      </div>

      {resetTarget && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h2>Reset Password for {resetTarget.full_name}</h2>
            <p className="muted-note">{resetTarget.email}</p>
            <form onSubmit={submitResetPassword}>
              <label>
                New Strong Password
                <input
                  type="password"
                  required
                  value={resetPassword}
                  onChange={(e) => setResetPassword(e.target.value)}
                  placeholder="Min 8 chars (A-Z, a-z, 0-9)"
                />
              </label>
              <div className="row-gap" style={{ marginTop: 14 }}>
                <button type="submit" className="primary">Save Password</button>
                <button type="button" className="secondary" onClick={() => setResetTarget(null)}>Cancel</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );

  return embedded ? body : <Shell>{body}</Shell>;
}
