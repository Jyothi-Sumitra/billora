import React, { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  BookOpen,
  CreditCard,
  History as HistoryIcon,
  LayoutDashboard,
  LogOut,
  Package,
  Plus,
  Receipt,
  Settings,
  Shield,
  Sparkles,
  Users,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';

function WorkspaceSwitcher({ compact = false }: { compact?: boolean }) {
  const nav = useNavigate();
  const { user, switchContext } = useAuth();
  const [switching, setSwitching] = useState(false);
  const [switchErr, setSwitchErr] = useState('');
  if (!user) return null;
  const hasMultiple = user.memberships.length > 1 || (user.is_developer && user.memberships.length > 0);
  if (!hasMultiple) return null;

  const currentVal = user.context_type === 'DEVELOPER' ? 'DEV' : `BIZ:${user.active_business_id ?? ''}`;
  const onChange = async (val: string) => {
    setSwitchErr('');
    setSwitching(true);
    try {
      if (val === 'DEV') {
        await switchContext('DEVELOPER');
        nav('/dev');
      } else if (val.startsWith('BIZ:')) {
        const id = Number(val.slice(4));
        await switchContext('BUSINESS', id);
        nav('/dashboard');
      }
    } catch (e) {
      setSwitchErr((e as Error).message);
    } finally {
      setSwitching(false);
    }
  };

  return (
    <div style={{ marginBottom: compact ? 8 : 12 }}>
      <select
        aria-label="Switch workspace"
        disabled={switching}
        value={currentVal}
        onChange={(e) => void onChange(e.target.value)}
        style={{ margin: 0, fontSize: 12, padding: '6px 8px' }}
      >
        {user.is_developer && <option value="DEV">Developer Console</option>}
        {user.memberships.map((m) => (
          <option key={m.business_id} value={`BIZ:${m.business_id}`}>
            {m.business_name} ({m.role})
          </option>
        ))}
      </select>
      {switchErr && (
        <div style={{ marginTop: 4, fontSize: 11, color: '#fecaca' }}>{switchErr}</div>
      )}
    </div>
  );
}

function SupportBanner() {
  const nav = useNavigate();
  const { isSupportMode, supportBusinessId, supportBusinessName, exitSupportMode } = useAuth();
  if (!isSupportMode) return null;
  return (
    <div
      className="no-print"
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 12,
        padding: '8px 14px',
        marginBottom: 14,
        borderRadius: 10,
        background: '#fffbeb',
        border: '1px solid #fde68a',
        color: '#92400e',
        fontSize: 13,
      }}
    >
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
        <Shield size={15} /> Read-Only Support Mode: Viewing{' '}
        <strong>{supportBusinessName || `Business #${supportBusinessId}`}</strong> (financial edits blocked &amp; audited)
      </span>
      <button
        type="button"
        className="secondary"
        style={{ width: 'auto', margin: 0, padding: '4px 10px', fontSize: 12 }}
        onClick={async () => {
          await exitSupportMode();
          nav('/dev');
          window.location.reload();
        }}
      >
        Exit Support Mode
      </button>
    </div>
  );
}

export function DeveloperLayout({ children }: { children: React.ReactNode }) {
  const nav = useNavigate();
  const loc = useLocation();
  const { signOut, isSupportMode } = useAuth();
  const cls = (path: string) => (loc.pathname.startsWith(path) ? 'active-nav' : '');
  return (
    <div className="app">
      <aside className="no-print">
        <div className="brand">
          <img src="/favicon.png" alt="Jobills" style={{ width: 26, height: 26, borderRadius: 6 }} /> Jobills
        </div>
        <WorkspaceSwitcher />
        <Link className={cls('/dev')} to="/dev"><Shield size={16} /> Developer Console</Link>
        {isSupportMode && (
          <>
            <Link className={cls('/dashboard')} to="/dashboard"><LayoutDashboard size={16} /> Business Overview</Link>
            <Link className={loc.pathname === '/invoices' ? 'active-nav' : ''} to="/invoices"><HistoryIcon size={16} /> Invoices (Read-Only)</Link>
            <Link className={cls('/party-ledger')} to="/party-ledger"><BookOpen size={16} /> Party Ledger (Read-Only)</Link>
          </>
        )}
        <button
          style={{ marginTop: 'auto' }}
          onClick={() => {
            signOut();
            nav('/login');
          }}
        >
          <LogOut size={16} /> Sign out
        </button>
      </aside>
      <main>
        <SupportBanner />
        {children}
      </main>
    </div>
  );
}

export function AdminLayout({ children }: { children: React.ReactNode }) {
  const loc = useLocation();
  const cls = (path: string) => (loc.pathname.startsWith(path) ? 'active-nav' : '');
  return (
    <div className="app">
      <aside className="no-print">
        <div className="brand">
          <img src="/favicon.png" alt="Jobills" style={{ width: 26, height: 26, borderRadius: 6 }} /> Jobills
        </div>
        <WorkspaceSwitcher />
        <Link className={cls('/dashboard')} to="/dashboard"><LayoutDashboard size={16} /> Dashboard</Link>
        <Link className={cls('/invoices/new')} to="/invoices/new"><Plus size={16} /> Create Invoice</Link>
        <Link className={loc.pathname === '/invoices' ? 'active-nav' : ''} to="/invoices"><HistoryIcon size={16} /> Invoice history</Link>
        <Link className={loc.pathname.startsWith('/party-ledger') || loc.pathname.startsWith('/accounts') ? 'active-nav' : ''} to="/party-ledger"><BookOpen size={16} /> Party ledger</Link>
        <Link className={cls('/customers')} to="/customers"><Users size={16} /> Add customers</Link>
        <Link className={cls('/products')} to="/products"><Package size={16} /> Add products</Link>
        <Link className={cls('/payments')} to="/payments"><Receipt size={16} /> Payments &amp; vouchers</Link>
        <Link className={cls('/ai-advisor')} to="/ai-advisor"><Sparkles size={16} /> AI Advisor</Link>
        <Link className={cls('/subscription')} to="/subscription"><CreditCard size={16} /> Subscription</Link>
        <Link className={cls('/settings')} to="/settings" style={{ marginTop: 'auto' }}><Settings size={16} /> Settings</Link>
      </aside>
      <main>{children}</main>
    </div>
  );
}

export function AccountantLayout({ children }: { children: React.ReactNode }) {
  const nav = useNavigate();
  const loc = useLocation();
  const { signOut } = useAuth();
  const cls = (path: string) => (loc.pathname.startsWith(path) ? 'active-nav' : '');
  return (
    <div className="app">
      <aside className="no-print">
        <div className="brand">
          <img src="/favicon.png" alt="Jobills" style={{ width: 26, height: 26, borderRadius: 6 }} /> Jobills
        </div>
        <WorkspaceSwitcher />
        <Link className={cls('/dashboard')} to="/dashboard"><LayoutDashboard size={16} /> Overview</Link>
        <Link className={cls('/invoices/new')} to="/invoices/new"><Plus size={16} /> Create Invoice</Link>
        <Link className={loc.pathname === '/invoices' ? 'active-nav' : ''} to="/invoices"><HistoryIcon size={16} /> Invoice history</Link>
        <Link className={loc.pathname.startsWith('/party-ledger') || loc.pathname.startsWith('/accounts') ? 'active-nav' : ''} to="/party-ledger"><BookOpen size={16} /> Party ledger</Link>
        <Link className={cls('/customers')} to="/customers"><Users size={16} /> Customers</Link>
        <Link className={cls('/products')} to="/products"><Package size={16} /> Products</Link>
        <Link className={cls('/payments')} to="/payments"><Receipt size={16} /> Payments &amp; vouchers</Link>
        <Link className={cls('/ai-advisor')} to="/ai-advisor"><Sparkles size={16} /> AI Advisor</Link>
        <Link className={cls('/reports')} to="/reports"><BarChart3 size={16} /> Reports</Link>
        <button
          style={{ marginTop: 'auto' }}
          onClick={() => {
            signOut();
            nav('/login');
          }}
        >
          <LogOut size={16} /> Sign out
        </button>
      </aside>
      <main>{children}</main>
    </div>
  );
}

export function RoleShell({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const role = user?.context_type === 'DEVELOPER' ? 'DEVELOPER' : (user?.role || localStorage.getItem('user_role') || 'ADMIN');
  if (role === 'DEVELOPER') return <DeveloperLayout>{children}</DeveloperLayout>;
  if (role === 'ACCOUNTANT') return <AccountantLayout>{children}</AccountantLayout>;
  return <AdminLayout>{children}</AdminLayout>;
}

export function ProtectedRoute({
  children,
  allowedRoles,
  permission,
}: {
  children: React.ReactNode;
  allowedRoles?: Array<'DEVELOPER' | 'ADMIN' | 'ACCOUNTANT'>;
  permission?: string;
}) {
  const nav = useNavigate();
  const { user, loading, isSupportMode, hasPermission } = useAuth();
  const hasToken = Boolean(localStorage.getItem('token') || localStorage.getItem('refresh_token'));
  if (!hasToken) return <Navigate to="/login" replace />;
  if (loading) {
    return (
      <div className="card" style={{ margin: 32 }}>
        <p>Verifying session...</p>
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;

  const effectiveRole: 'DEVELOPER' | 'ADMIN' | 'ACCOUNTANT' =
    user.context_type === 'DEVELOPER' ? 'DEVELOPER' : user.role;

  if (effectiveRole === 'DEVELOPER' && !isSupportMode && (!allowedRoles || !allowedRoles.includes('DEVELOPER'))) {
    return <Navigate to="/dev" replace />;
  }

  if (allowedRoles && !allowedRoles.includes(effectiveRole)) {
    return (
      <RoleShell>
        <div className="card" style={{ maxWidth: 540 }}>
          <h2 style={{ marginTop: 0 }}>Access Restricted</h2>
          <p className="muted-note">
            Your current role (<strong>{effectiveRole}</strong>) does not have permission to open this page.
          </p>
          <button
            type="button"
            className="primary"
            style={{ width: 'auto' }}
            onClick={() => nav(effectiveRole === 'DEVELOPER' ? '/dev' : '/dashboard')}
          >
            Return to Authorized Dashboard
          </button>
        </div>
      </RoleShell>
    );
  }

  if (permission && !hasPermission(permission)) {
    return (
      <RoleShell>
        <div className="card" style={{ maxWidth: 540 }}>
          <h2 style={{ marginTop: 0 }}>Permission Required</h2>
          <p className="muted-note">
            This action requires permission <code>{permission}</code>, which is restricted for your current role.
          </p>
          <button
            type="button"
            className="primary"
            style={{ width: 'auto' }}
            onClick={() => nav(effectiveRole === 'DEVELOPER' ? '/dev' : '/dashboard')}
          >
            Back to Dashboard
          </button>
        </div>
      </RoleShell>
    );
  }

  return <>{children}</>;
}
