import React, { useEffect, useState } from 'react';
import { History, MailPlus, RefreshCw, ShieldCheck, UserCheck, UserMinus, UserX, Users } from 'lucide-react';
import { api } from '../../services/api';

interface InvitationItem {
  id: number;
  email: string;
  role: string;
  status: 'PENDING' | 'ACCEPTED' | 'EXPIRED' | 'REVOKED' | 'SEND_FAILED';
  expires_at: string | null;
  resent_count: number;
  last_sent_at: string | null;
  created_at: string | null;
  invited_by_email: string | null;
}

interface TeamMemberItem {
  membership_id: number;
  user_id: number;
  email: string;
  full_name: string;
  role: 'ADMIN' | 'ACCOUNTANT';
  status: 'ACTIVE' | 'DEACTIVATED' | 'REVOKED';
  permission_profile: string;
  joined_at: string | null;
  deactivated_at: string | null;
  last_login_at: string | null;
}

interface MemberActivityPayload {
  email: string;
  full_name: string;
  role: string;
  status: string;
  audit_events: { id: number; action: string; entity_type: string; details: string; created_at: string | null }[];
  login_events: { id: number; success: boolean; ip_address: string | null; failure_reason: string | null; created_at: string | null }[];
}

export function TeamSettingsSection({ onSaved }: { onSaved?: () => Promise<void> }) {
  const [inviteEmail, setInviteEmail] = useState('');
  const [invitations, setInvitations] = useState<InvitationItem[]>([]);
  const [members, setMembers] = useState<TeamMemberItem[]>([]);
  const [activity, setActivity] = useState<MemberActivityPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const load = async () => {
    try {
      const [invList, memList] = await Promise.all([
        api<InvitationItem[]>('/api/team/invitations'),
        api<TeamMemberItem[]>('/api/team/members'),
      ]);
      setInvitations(invList);
      setMembers(memList);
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

  const sendInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    setBusy(true);
    try {
      await api('/api/team/invitations', {
        method: 'POST',
        body: JSON.stringify({ email: inviteEmail }),
      });
      setMsg(`Invitation email sent to ${inviteEmail}. Link is valid for 24 hours.`);
      setInviteEmail('');
      await load();
      if (onSaved) await onSaved();
    } catch (ex) {
      setErr((ex as Error).message);
      await load();
    } finally {
      setBusy(false);
    }
  };

  const resendInvite = async (id: number) => {
    setMsg('');
    setErr('');
    try {
      await api(`/api/team/invitations/${id}/resend`, { method: 'POST' });
      setMsg('Fresh invitation link sent (previous link invalidated).');
      await load();
    } catch (ex) {
      setErr((ex as Error).message);
      await load();
    }
  };

  const revokeInvite = async (id: number) => {
    setMsg('');
    setErr('');
    try {
      await api(`/api/team/invitations/${id}/revoke`, { method: 'POST' });
      setMsg('Pending invitation revoked.');
      await load();
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const updateMember = async (m: TeamMemberItem, action: 'deactivate' | 'reactivate' | 'remove') => {
    setMsg('');
    setErr('');
    if (action === 'remove' && !window.confirm(`Remove ${m.full_name} (${m.email}) from this business? Historical invoices and ledger entries remain intact.`)) {
      return;
    }
    try {
      if (action === 'remove') {
        await api(`/api/team/members/${m.membership_id}`, { method: 'DELETE' });
        setMsg(`Removed ${m.email} from business team (historical financial records preserved).`);
      } else {
        await api(`/api/team/members/${m.membership_id}/${action}`, { method: 'POST' });
        setMsg(`${m.email} has been ${action === 'deactivate' ? 'deactivated' : 'reactivated'}.`);
      }
      await load();
      if (onSaved) await onSaved();
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const openActivity = async (membershipId: number) => {
    setErr('');
    try {
      const data = await api<MemberActivityPayload>(`/api/team/members/${membershipId}/activity`);
      setActivity(data);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  };

  const fmtDate = (iso: string | null) => {
    if (!iso) return '-';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('en-IN');
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="grid">
        <form className="card" onSubmit={sendInvite}>
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <MailPlus size={18} /> Invite Accountant
          </h2>
          <p className="muted-note">
            Send a single-use 24-hour invitation email. Accountants receive fixed V1 operational accounting permissions (invoices, customers, ledgers, payments, and reports) without Admin settings or team controls.
          </p>
          <label>
            Accountant Email Address *
            <input
              required
              type="email"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              placeholder="accountant@company.com"
            />
          </label>
          <button className="primary" type="submit" disabled={busy}>
            {busy ? 'Sending Invitation...' : 'Send Accountant Invitation'}
          </button>
        </form>

        <div className="card">
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldCheck size={18} /> Fixed V1 Accountant Scope
          </h2>
          <ul className="clean-list" style={{ marginTop: 0 }}>
            <li><strong>Permitted</strong><span>Dashboard overview, create/view invoices, customers (create/edit), select products, customer ledgers, record payments, vouchers &amp; reports</span></li>
            <li><strong>Restricted</strong><span>Cancel invoices, edit/reverse payments, edit product masters, opening balances, adjustments, settings, audit logs &amp; team invites</span></li>
          </ul>
        </div>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <Users size={18} /> Team Members ({members.length})
        </h2>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Status</th>
                <th>Last Login</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6} className="muted-note">Loading team members...</td>
                </tr>
              ) : members.length === 0 ? (
                <tr>
                  <td colSpan={6} className="muted-note">No team members found yet.</td>
                </tr>
              ) : (
                members.map((m) => (
                <tr key={m.membership_id}>
                  <td><strong>{m.full_name}</strong></td>
                  <td>{m.email}</td>
                  <td><span className="badge badge-invoice">{m.role}</span></td>
                  <td>
                    <span className={`badge ${m.status === 'ACTIVE' ? 'badge-paid' : 'badge-muted'}`}>
                      {m.status}
                    </span>
                  </td>
                  <td>{fmtDate(m.last_login_at)}</td>
                  <td>
                    <div className="row-gap">
                      <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void openActivity(m.membership_id)}>
                        <History size={13} /> Activity
                      </button>
                      {m.role === 'ACCOUNTANT' && (
                        <>
                          {m.status === 'ACTIVE' ? (
                            <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void updateMember(m, 'deactivate')}>
                              <UserMinus size={13} /> Deactivate
                            </button>
                          ) : m.status === 'DEACTIVATED' ? (
                            <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void updateMember(m, 'reactivate')}>
                              <UserCheck size={13} /> Reactivate
                            </button>
                          ) : null}
                          {m.status !== 'REVOKED' && (
                            <button type="button" className="plain" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void updateMember(m, 'remove')}>
                              <UserX size={13} /> Remove
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </td>
                </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Accountant Invitations ({invitations.length})</h2>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>Email</th>
                <th>Status</th>
                <th>Expires</th>
                <th>Resends</th>
                <th>Sent</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {invitations.map((inv) => (
                <tr key={inv.id}>
                  <td><strong>{inv.email}</strong></td>
                  <td>
                    <span className={`badge ${inv.status === 'ACCEPTED' ? 'badge-paid' : inv.status === 'PENDING' ? 'badge-invoice' : 'badge-muted'}`}>
                      {inv.status}
                    </span>
                  </td>
                  <td>{fmtDate(inv.expires_at)}</td>
                  <td>{inv.resent_count}</td>
                  <td>{fmtDate(inv.last_sent_at || inv.created_at)}</td>
                  <td>
                    <div className="row-gap">
                      {(inv.status === 'PENDING' || inv.status === 'EXPIRED' || inv.status === 'SEND_FAILED') && (
                        <button type="button" className="secondary" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void resendInvite(inv.id)}>
                          <RefreshCw size={13} /> Resend
                        </button>
                      )}
                      {inv.status === 'PENDING' && (
                        <button type="button" className="plain" style={{ width: 'auto', margin: 0, padding: '5px 10px' }} onClick={() => void revokeInvite(inv.id)}>
                          Revoke
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {invitations.length === 0 && (
                <tr>
                  <td colSpan={6} className="muted-note">No invitations sent yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {activity && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: 680 }}>
            <h2>Activity: {activity.full_name} ({activity.role})</h2>
            <p className="muted-note">{activity.email} · Status: {activity.status}</p>
            <h3>Recent Business Actions</h3>
            <ul className="clean-list" style={{ maxHeight: 220, overflowY: 'auto' }}>
              {activity.audit_events.length === 0 && <li className="muted-note">No recorded business activity yet.</li>}
              {activity.audit_events.map((ev) => (
                <li key={ev.id} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
                  <strong>{ev.action} ({ev.entity_type})</strong>
                  <small className="muted-note">{ev.details} · {fmtDate(ev.created_at)}</small>
                </li>
              ))}
            </ul>
            <button type="button" className="secondary" style={{ marginTop: 12 }} onClick={() => setActivity(null)}>
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
