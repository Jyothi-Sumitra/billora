import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { API, api, clearDevBusinessContext, saveAuthTokens } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { GoogleButton } from './AuthPages';

interface InviteValidation {
  valid: boolean;
  business_name: string;
  email: string;
  role: string;
  existing_user: boolean;
  google_enabled: boolean;
  expires_at: string;
}

export function AcceptInvitationPage() {
  const [params] = useSearchParams();
  const nav = useNavigate();
  const { refreshAuth } = useAuth();
  const token = params.get('token') || '';

  const [checking, setChecking] = useState(true);
  const [info, setInfo] = useState<InviteValidation | null>(null);
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) {
      setError('Missing invitation token.');
      setChecking(false);
      return;
    }
    fetch(`${API}/api/invitations/validate?token=${encodeURIComponent(token)}`)
      .then(async (r) => {
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || 'Invalid or expired invitation.');
        setInfo(d);
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setChecking(false));
  }, [token]);

  const finishAccept = async (payload: Record<string, unknown>) => {
    setError('');
    setBusy(true);
    try {
      clearDevBusinessContext();
      const res = await api<{ access_token: string; refresh_token?: string; role: string }>('/api/invitations/accept', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ token, ...payload }),
      });
      saveAuthTokens(res.access_token, res.refresh_token, res.role);
      await refreshAuth();
      nav('/dashboard');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const submitForm = async (e: React.FormEvent) => {
    e.preventDefault();
    await finishAccept({
      full_name: info?.existing_user ? undefined : fullName,
      password,
    });
  };

  return (
    <div className="auth">
      <div className="card" style={{ width: 'min(440px, 92vw)', padding: 30 }}>
        <h1 style={{ marginTop: 0 }}>Accept Accountant Invitation</h1>
        {checking ? (
          <p>Validating invitation link...</p>
        ) : !info ? (
          <>
            <div className="error">{error || 'Invalid invitation link.'}</div>
            <Link to="/login" className="secondary" style={{ display: 'inline-block', textAlign: 'center', marginTop: 12 }}>
              Go to Sign In
            </Link>
          </>
        ) : (
          <form onSubmit={submitForm} style={{ padding: 0, border: 0, width: '100%' }}>
            <div className="classification-preview preview-info" style={{ marginBottom: 14 }}>
              <strong>{info.business_name}</strong> has invited <strong>{info.email}</strong> as <strong>Accountant</strong>.
            </div>
            {error && <div className="error">{error}</div>}

            {info.existing_user ? (
              <>
                <p className="muted-note" style={{ fontSize: 13 }}>
                  An existing JOBILLS account uses this email. Confirm your current JOBILLS password (or Google account matching{' '}
                  <code>{info.email}</code>) to link your Accountant membership without changing your credentials.
                </p>
                <label>
                  Current JOBILLS Password
                  <input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
                </label>
                <button className="primary" type="submit" disabled={busy}>
                  {busy ? 'Accepting...' : `Verify Password & Join ${info.business_name}`}
                </button>
              </>
            ) : (
              <>
                <label>
                  Full Name
                  <input required value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Your full name" />
                </label>
                <label>
                  Create Password
                  <input
                    type="password"
                    required
                    minLength={8}
                    placeholder="Min 8 chars (A-Z, a-z, 0-9)"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
                <button className="primary" type="submit" disabled={busy}>
                  {busy ? 'Creating Account...' : `Accept & Join ${info.business_name}`}
                </button>
              </>
            )}

            {info.google_enabled && (
              <GoogleButton
                onToken={(cred) => finishAccept({ id_token: cred })}
                onError={setError}
              />
            )}
          </form>
        )}
      </div>
    </div>
  );
}
