import React, { useEffect, useRef, useState } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { API, api, clearDevBusinessContext } from '../services/api';
import { useAuth } from '../context/AuthContext';

declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize: (opts: { client_id: string; callback: (res: { credential: string }) => void }) => void;
          renderButton: (el: HTMLElement, opts: Record<string, unknown>) => void;
        };
      };
    };
  }
}

export function GoogleButton({
  onToken,
  onError,
}: {
  onToken: (cred: string) => Promise<void>;
  onError: (msg: string) => void;
}) {
  const btnRef = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'unconfigured'>('loading');

  useEffect(() => {
    let active = true;
    fetch(API + '/api/auth/providers')
      .then((r) => r.json())
      .then((cfg) => {
        if (!active) return;
        if (!cfg?.google_enabled || !cfg?.google_client_id) {
          setStatus('unconfigured');
          return;
        }
        const render = () => {
          if (!active || !window.google?.accounts?.id || !btnRef.current) return;
          window.google.accounts.id.initialize({
            client_id: cfg.google_client_id,
            callback: (resp) => {
              if (resp?.credential) void onToken(resp.credential);
              else onError('Google sign-in did not return a credential.');
            },
          });
          btnRef.current.innerHTML = '';
          window.google.accounts.id.renderButton(btnRef.current, {
            theme: 'outline',
            size: 'large',
            width: 320,
            text: 'continue_with',
          });
          setStatus('ready');
        };
        if (window.google?.accounts?.id) {
          render();
        } else {
          const s = document.createElement('script');
          s.src = 'https://accounts.google.com/gsi/client';
          s.async = true;
          s.defer = true;
          s.onload = render;
          document.head.appendChild(s);
        }
      })
      .catch(() => {
        if (active) setStatus('unconfigured');
      });
    return () => {
      active = false;
    };
  }, []);

  if (status === 'unconfigured') {
    return (
      <div style={{ marginTop: 12, padding: '8px 10px', background: '#f8fafc', border: '1px dashed #cbd5e1', borderRadius: 6, fontSize: 12, color: '#64748b', textAlign: 'center' }}>
        Google Sign-In awaits <code>GOOGLE_CLIENT_ID</code> configuration on the server.
      </div>
    );
  }
  return <div ref={btnRef} style={{ marginTop: 12, display: 'flex', justifyContent: 'center', minHeight: 40 }} />;
}

export function LoginPage() {
  const nav = useNavigate();
  const { refreshAuth } = useAuth();
  const [params] = useSearchParams();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(
    params.get('reason') === 'expired' ? 'Your session expired or was revoked. Please sign in again.' : ''
  );
  const [forgotMode, setForgotMode] = useState(false);
  const [resetEmail, setResetEmail] = useState('');
  const [busy, setBusy] = useState(false);

  const routeAfterAuth = async (d: { access_token: string; needs_business_setup?: boolean; role?: string; context_type?: string }) => {
    clearDevBusinessContext();
    localStorage.setItem('token', d.access_token);
    if (d.role) localStorage.setItem('user_role', d.role);
    await refreshAuth();
    if (d.context_type === 'DEVELOPER' || d.role === 'DEVELOPER') {
      nav('/dev');
    } else if (d.needs_business_setup) {
      nav('/onboarding');
    } else {
      nav('/dashboard');
    }
  };

  const handleGoogleCredential = async (credential: string) => {
    setError('');
    try {
      const d = await api<{ access_token: string; needs_business_setup?: boolean; role?: string; context_type?: string }>('/api/auth/google', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ id_token: credential }),
      });
      await routeAfterAuth(d);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const submitLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setBusy(true);
    try {
      const body = new URLSearchParams({ username: email, password });
      const r = await fetch(API + '/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body,
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Sign in failed');
      await routeAfterAuth(d);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const submitForgot = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setBusy(true);
    try {
      await api('/api/auth/password-reset/request', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ email: resetEmail }),
      });
      setNotice(`A unique 30-minute password reset link has been emailed to ${resetEmail}.`);
      setForgotMode(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <div className="card" style={{ width: 'min(420px, 92vw)', padding: 32 }}>
        <h1 style={{ marginTop: 0 }}>Jobills</h1>
        <p style={{ marginTop: 0 }}>Jobills GST Invoicing &amp; Ledger Management</p>

        {error && <div className="error">{error}</div>}
        {notice && <p className="notice">{notice}</p>}

        {!forgotMode ? (
          <form onSubmit={submitLogin} style={{ padding: 0, border: 0, width: '100%' }}>
            <label>Email<input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
            <label>Password<input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? 'Signing in...' : 'Sign in'}
            </button>

            <div style={{ textAlign: 'right', marginTop: 8 }}>
              <button
                type="button"
                className="link-btn"
                style={{ width: 'auto', margin: 0, fontSize: 12.5 }}
                onClick={() => {
                  setResetEmail(email);
                  setError('');
                  setForgotMode(true);
                }}
              >
                Forgot password?
              </button>
            </div>

            <GoogleButton onToken={handleGoogleCredential} onError={setError} />

            <p style={{ marginTop: 14, textAlign: 'center', fontSize: 13 }}>
              New business? <Link to="/register">Verify email &amp; create account</Link>
            </p>
          </form>
        ) : (
          <form onSubmit={submitForgot} style={{ padding: 0, border: 0, width: '100%' }}>
            <h2 style={{ marginTop: 6 }}>Reset Password</h2>
            <p className="muted-note" style={{ fontSize: 13 }}>
              Enter your registered email. If registered in our database, we will email a unique reset link valid for 30 minutes.
            </p>
            <label>
              Registered Email
              <input type="email" required value={resetEmail} onChange={(e) => setResetEmail(e.target.value)} placeholder="you@company.com" />
            </label>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? 'Sending Link...' : 'Send 30-Min Reset Link'}
            </button>
            <button
              type="button"
              className="secondary"
              style={{ marginTop: 8 }}
              onClick={() => {
                setForgotMode(false);
                setError('');
              }}
            >
              Back to Sign In
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

export function RegisterPage() {
  const nav = useNavigate();
  const { refreshAuth } = useAuth();
  const [step, setStep] = useState<'account' | 'otp'>('account');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [otp, setOtp] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  const requestOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setBusy(true);
    try {
      await api('/api/auth/register/request-otp', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ full_name: fullName, email, password }),
      });
      setStep('otp');
      setNotice(`A 6-digit verification code has been emailed to ${email} (expires in 10 minutes).`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const verifyOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      clearDevBusinessContext();
      const res = await api<{ access_token: string; role?: string }>('/api/auth/register/verify-otp', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ email, otp }),
      });
      localStorage.setItem('token', res.access_token);
      if (res.role) localStorage.setItem('user_role', res.role);
      await refreshAuth();
      nav('/onboarding');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleGoogle = async (credential: string) => {
    setError('');
    try {
      clearDevBusinessContext();
      const d = await api<{ access_token: string; needs_business_setup?: boolean; role?: string; context_type?: string }>('/api/auth/google', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ id_token: credential }),
      });
      localStorage.setItem('token', d.access_token);
      if (d.role) localStorage.setItem('user_role', d.role);
      await refreshAuth();
      if (d.context_type === 'DEVELOPER' || d.role === 'DEVELOPER') {
        nav('/dev');
      } else if (d.needs_business_setup) {
        nav('/onboarding');
      } else {
        nav('/dashboard');
      }
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="auth">
      <div className="card" style={{ width: 'min(430px, 92vw)', padding: 32 }}>
        <h1 style={{ marginTop: 0 }}>Create Your Account</h1>
        <p style={{ marginTop: 0 }}>Step 1 of 2: Verify your email with OTP or continue with Google before setting up your business.</p>

        {error && <div className="error">{error}</div>}
        {notice && <p className="notice">{notice}</p>}

        {step === 'account' ? (
          <form onSubmit={requestOtp} style={{ padding: 0, border: 0, width: '100%' }}>
            <label>Your Full Name<input required value={fullName} onChange={(e) => setFullName(e.target.value)} /></label>
            <label>Email Address<input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
            <label>Strong Password<input required type="password" minLength={8} placeholder="Min 8 chars (A-Z, a-z, 0-9)" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? 'Sending OTP...' : 'Send Verification OTP'}
            </button>

            <GoogleButton onToken={handleGoogle} onError={setError} />

            <p style={{ marginTop: 14, textAlign: 'center', fontSize: 13 }}>
              Already registered? <Link to="/login">Sign in</Link>
            </p>
          </form>
        ) : (
          <form onSubmit={verifyOtp} style={{ padding: 0, border: 0, width: '100%' }}>
            <label>
              6-Digit Email OTP
              <input
                required
                maxLength={6}
                pattern="[0-9]{6}"
                placeholder="Enter 6-digit code"
                value={otp}
                onChange={(e) => setOtp(e.target.value)}
              />
            </label>
            <button className="primary" type="submit" disabled={busy}>
              {busy ? 'Verifying...' : 'Verify OTP & Continue'}
            </button>
            <button type="button" className="secondary" style={{ marginTop: 8 }} onClick={() => setStep('account')}>
              Change Email / Resend OTP
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

export function OnboardingPage() {
  const nav = useNavigate();
  const { user, loading: authLoading, refreshAuth } = useAuth();
  const [form, setForm] = useState({
    name: '',
    gstin: '',
    address: '',
    state: 'Andhra Pradesh',
    state_code: '37',
    phone: '',
    email: '',
    bank_name: '',
    invoice_prefix: 'GST',
    starting_invoice_number: '1',
  });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const set = (k: keyof typeof form, v: string) => setForm((prev) => ({ ...prev, [k]: v }));

  if (!localStorage.getItem('token')) {
    return <Navigate to="/login" replace />;
  }
  if (authLoading) {
    return (
      <div className="auth">
        <div className="card" style={{ width: 'min(420px, 92vw)', padding: 30 }}>
          <p>Verifying session...</p>
        </div>
      </div>
    );
  }
  if (user && user.memberships.length > 0 && !user.is_developer) {
    return <Navigate to="/dashboard" replace />;
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const bizRes = await api<{ access_token?: string }>('/api/business', {
        method: 'POST',
        body: JSON.stringify({
          ...form,
          gstin: form.gstin || null,
          phone: form.phone || null,
          email: form.email || null,
          bank_name: form.bank_name || null,
          starting_invoice_number: Number(form.starting_invoice_number || 1),
        }),
      });
      if (bizRes?.access_token) {
        localStorage.setItem('token', bizRes.access_token);
        localStorage.setItem('user_role', 'ADMIN');
      }
      await refreshAuth();
      nav('/dashboard');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <form className="card" style={{ width: 'min(520px, 94vw)', padding: 30 }} onSubmit={submit}>
        <h1 style={{ marginTop: 0 }}>Complete Business Setup</h1>
        <p style={{ marginTop: 0 }}>Step 2 of 2: Enter your business profile and invoice numbering details to launch Jobills.</p>
        {error && <div className="error">{error}</div>}
        <label>Business Name *<input required value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. JK Manufacturing Enterprises" /></label>
        <div className="item">
          <label>GSTIN (Optional)<input maxLength={15} value={form.gstin} onChange={(e) => set('gstin', e.target.value.toUpperCase())} placeholder="37AVIPV0643F1ZF" /></label>
          <label>Phone<input value={form.phone} onChange={(e) => set('phone', e.target.value)} /></label>
        </div>
        <label>Business Address *<textarea required rows={2} value={form.address} onChange={(e) => set('address', e.target.value)} /></label>
        <div className="item">
          <label>State *<input required value={form.state} onChange={(e) => set('state', e.target.value)} /></label>
          <label>State Code *<input required pattern="[0-9]{2}" maxLength={2} value={form.state_code} onChange={(e) => set('state_code', e.target.value)} /></label>
        </div>
        <div className="item">
          <label>Bank Name (Optional)<input value={form.bank_name} onChange={(e) => set('bank_name', e.target.value)} /></label>
          <label>Invoice Prefix<input required value={form.invoice_prefix} onChange={(e) => set('invoice_prefix', e.target.value.toUpperCase())} /></label>
          <label>Starting Invoice No.<input required type="number" min={1} value={form.starting_invoice_number} onChange={(e) => set('starting_invoice_number', e.target.value)} /></label>
        </div>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? 'Creating Business...' : 'Launch Jobills'}
        </button>
      </form>
    </div>
  );
}

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const nav = useNavigate();
  const token = params.get('token') || '';
  const [checking, setChecking] = useState(true);
  const [email, setEmail] = useState('');
  const [pw, setPw] = useState('');
  const [confirmPw, setConfirmPw] = useState('');
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!token) {
      setError('Missing password reset token.');
      setChecking(false);
      return;
    }
    fetch(`${API}/api/auth/password-reset/validate?token=${encodeURIComponent(token)}`)
      .then(async (r) => {
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || 'Invalid or expired reset link');
        setEmail(d.email);
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setChecking(false));
  }, [token]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (pw !== confirmPw) {
      setError('Passwords do not match.');
      return;
    }
    try {
      await api('/api/auth/password-reset/confirm', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ token, new_password: pw }),
      });
      setDone(true);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="auth">
      <div className="card" style={{ width: 'min(420px, 92vw)', padding: 32 }}>
        <h1 style={{ marginTop: 0 }}>Set a New Password</h1>
        {checking ? (
          <p className="muted-note">Validating reset link...</p>
        ) : done ? (
          <>
            <p className="notice">Your password has been reset and all older sessions were signed out.</p>
            <button type="button" className="primary" onClick={() => nav('/login')}>Sign In with New Password</button>
          </>
        ) : error && !email ? (
          <>
            <div className="error">{error}</div>
            <Link to="/login" className="secondary" style={{ display: 'inline-flex', justifyContent: 'center' }}>
              Request a New Reset Link
            </Link>
          </>
        ) : (
          <form onSubmit={submit} style={{ padding: 0, border: 0, width: '100%' }}>
            <p className="muted-note" style={{ fontSize: 13 }}>Resetting password for <strong>{email}</strong> (link valid for 30 minutes).</p>
            {error && <div className="error">{error}</div>}
            <label>
              New Strong Password
              <input type="password" required minLength={8} placeholder="Min 8 chars (A-Z, a-z, 0-9)" value={pw} onChange={(e) => setPw(e.target.value)} />
            </label>
            <label>
              Confirm New Password
              <input type="password" required minLength={8} value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} />
            </label>
            <button className="primary" type="submit">Reset Password</button>
          </form>
        )}
      </div>
    </div>
  );
}
