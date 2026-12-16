import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  BarChart3,
  Bell,
  Building2,
  Database,
  FileText,
  History,
  Info,
  MessageSquare,
  Palette,
  Search,
  Shield,
  Users,
} from 'lucide-react';
import { api } from '../../services/api';
import { FinancialYearOption, VoucherSeries } from '../../types';
import { CustomerAccountsPage } from '../CustomerAccountsPage';
import { InvoiceSettingsSection } from './InvoiceSettingsSection';
import {
  AboutSupportSection,
  AppearanceSettingsSection,
  AuditLogsSection,
  DataManagementSection,
  FeedbackSettingsSection,
  NotificationsSettingsSection,
  SecuritySettingsSection,
} from './OperationsSettingsSections';
import { ProfileSettingsSection } from './ProfileSettingsSection';
import { TeamSettingsSection } from './TeamSettingsSection';
import { applyAppearancePreferences } from './theme';
import { SettingsBundle } from './types';

interface CategoryDef {
  id: string;
  title: string;
  description: string;
  keywords: string;
  icon: React.ComponentType<{ size?: number }>;
  badge: (b: SettingsBundle) => string;
}

const PassthroughShell: React.FC<{ children: React.ReactNode }> = ({ children }) => <>{children}</>;

const CATEGORIES: CategoryDef[] = [
  {
    id: 'profile',
    title: 'Business Profile',
    description: 'Company name, GSTIN, Indian address, bank details, logo, and authorised signature.',
    keywords: 'name logo gstin registration manufacturing address city state pincode phone email website bank ifsc signature terms',
    icon: Building2,
    badge: (b) => (b.profile.gstin ? 'GSTIN Set' : 'Setup Needed'),
  },
  {
    id: 'invoice',
    title: 'Invoice Configuration & Template',
    description: 'Invoice prefix, voucher numbering series, custom PDF template upload, layout, and sample preview.',
    keywords: 'prefix number series template pdf footer notes due date layout sample dc transport voucher',
    icon: FileText,
    badge: (b) => `${b.invoice.voucher_prefix} · #${b.invoice.next_invoice_number}`,
  },
  {
    id: 'team',
    title: 'Team Members',
    description: 'Invite Accountants via verified email links, revoke pending invites, and manage team access.',
    keywords: 'team members manager accountant user login role permissions access invite revoke',
    icon: Users,
    badge: (b) => `${b.summary.user_count} Users`,
  },
  {
    id: 'reports',
    title: 'Reports & Outstanding',
    description: 'Customer outstanding balances, financial-year analytics, and exportable statements.',
    keywords: 'reports outstanding balances analytics summary export',
    icon: BarChart3,
    badge: () => 'Reports',
  },
  {
    id: 'notifications',
    title: 'Notifications & Reminders',
    description: 'Alerts for invoices, payments, overdue balances, backups, security, and email/WhatsApp readiness.',
    keywords: 'alerts email whatsapp reminders overdue backup security notification',
    icon: Bell,
    badge: (b) => (b.notifications.notify_overdue_invoices ? 'Alerts Active' : 'Minimal'),
  },
  {
    id: 'appearance',
    title: 'Appearance & Preferences',
    description: 'Choose Light or Dark theme mode for Jobills.',
    keywords: 'theme dark light mode appearance',
    icon: Palette,
    badge: (b) => (b.appearance?.theme_mode === 'dark' ? 'Dark' : 'Light'),
  },
  {
    id: 'security',
    title: 'Security',
    description: '30-minute verified password reset links, logout all devices, login history, and failed attempt alerts.',
    keywords: 'password reset link email session logout devices timeout login history failed 2fa recovery',
    icon: Shield,
    badge: () => 'Protected',
  },
  {
    id: 'data',
    title: 'Data Management',
    description: 'PostgreSQL backup snapshots, invoice integrity verification, encrypted restore, and CSV tools.',
    keywords: 'backup restore integrity export csv import customers products invoices payments snapshot',
    icon: Database,
    badge: (b) => (b.data.last_backup_at ? `${b.data.backups?.length ?? 1} Snapshots` : 'Manual Ready'),
  },
  {
    id: 'audit-logs',
    title: 'Audit Logs',
    description: 'Immutable append-only activity trail for settings, invoices, payments, customers, and backups.',
    keywords: 'audit trail history logs changes user actions immutable',
    icon: History,
    badge: (b) => `${b.summary.audit_count} Events`,
  },
  {
    id: 'about',
    title: 'About & Support',
    description: 'Release notes, email support/bug report, sign out, and verified account deletion.',
    keywords: 'about version release notes help support bug email sign out delete account',
    icon: Info,
    badge: () => 'v0.2.0',
  },
  {
    id: 'feedback',
    title: 'Feedback',
    description: 'Share product feedback, feature ideas, or ratings directly with the developer.',
    keywords: 'feedback rating review suggestion bug developer',
    icon: MessageSquare,
    badge: () => 'Feedback',
  },
];

export function SettingsPage({ Shell }: { Shell: React.ComponentType<{ children: React.ReactNode }> }) {
  const { category } = useParams<{ category?: string }>();
  const nav = useNavigate();

  const [bundle, setBundle] = useState<SettingsBundle | null>(null);
  const [fys, setFys] = useState<FinancialYearOption[]>([]);
  const [series, setSeries] = useState<VoucherSeries[]>([]);
  const [search, setSearch] = useState('');
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const loadAll = async () => {
    try {
      const [allRes, fyRes, vsRes] = await Promise.all([
        api<SettingsBundle>('/api/settings/all'),
        api<FinancialYearOption[]>('/api/financial-years'),
        api<VoucherSeries[]>('/api/voucher-series'),
      ]);
      setBundle(allRes);
      setFys(fyRes);
      setSeries(vsRes);
      applyAppearancePreferences(allRes.appearance);
      setError('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (!dirty) return;
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  const navigateTo = (targetPath: string) => {
    if (dirty && !window.confirm('You have unsaved changes. Discard them and leave this section?')) {
      return;
    }
    setDirty(false);
    nav(targetPath);
  };

  const resolvedCategoryId = category === 'managers' ? 'team' : category;
  const activeCategory = useMemo(() => CATEGORIES.find((c) => c.id === resolvedCategoryId) || null, [resolvedCategoryId]);

  const filteredCats = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return CATEGORIES;
    return CATEGORIES.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.description.toLowerCase().includes(q) ||
        c.keywords.toLowerCase().includes(q)
    );
  }, [search]);

  if (loading) {
    return (
      <Shell>
        <div className="card"><p>Loading Jobills Settings...</p></div>
      </Shell>
    );
  }

  if (error || !bundle) {
    return (
      <Shell>
        <div className="card">
          <div className="error">{error || 'Unable to load settings.'}</div>
          <button type="button" className="primary" onClick={() => void loadAll()}>Retry</button>
        </div>
      </Shell>
    );
  }

  const renderSection = () => {
    switch (activeCategory?.id) {
      case 'profile':
        return <ProfileSettingsSection bundle={bundle} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'invoice':
        return <InvoiceSettingsSection bundle={bundle} fys={fys} series={series} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'team':
        return <TeamSettingsSection onSaved={loadAll} />;
      case 'reports':
        return <CustomerAccountsPage Shell={PassthroughShell} defaultTab="outstanding" />;
      case 'notifications':
        return <NotificationsSettingsSection bundle={bundle} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'appearance':
        return <AppearanceSettingsSection bundle={bundle} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'security':
        return <SecuritySettingsSection bundle={bundle} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'data':
        return <DataManagementSection bundle={bundle} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'audit-logs':
        return <AuditLogsSection bundle={bundle} />;
      case 'about':
        return <AboutSupportSection bundle={bundle} />;
      case 'feedback':
        return <FeedbackSettingsSection bundle={bundle} />;
      default:
        return null;
    }
  };

  return (
    <Shell>
      {!activeCategory ? (
        <>
          <div className="settings-hero">
            <div>
              <h1>Settings &amp; Business Configuration</h1>
              <p>
                Jobills · {bundle.profile.name} · Signed in as {bundle.user.full_name} ({bundle.user.role})
              </p>
            </div>
            <div className="settings-search-wrap">
              <Search size={16} />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search settings (e.g. logo, template, reset, backup...)"
                aria-label="Search settings"
              />
            </div>
          </div>

          {filteredCats.length === 0 ? (
            <div className="card">
              <p className="muted-note">No settings category matched "{search}".</p>
              <button type="button" className="secondary" onClick={() => setSearch('')}>Clear Search</button>
            </div>
          ) : (
            <div className="settings-cat-grid">
              {filteredCats.map((cat) => {
                const Icon = cat.icon;
                return (
                  <button
                    key={cat.id}
                    type="button"
                    className="settings-cat-card"
                    onClick={() => navigateTo(`/settings/${cat.id}`)}
                  >
                    <div className="settings-cat-top">
                      <div className="settings-cat-icon"><Icon size={19} /></div>
                      <span className="badge badge-invoice">{cat.badge(bundle)}</span>
                    </div>
                    <h3>{cat.title}</h3>
                    <p>{cat.description}</p>
                  </button>
                );
              })}
            </div>
          )}
        </>
      ) : (
        <>
          <header>
            <div>
              <button type="button" className="link-btn" onClick={() => navigateTo('/settings')} style={{ paddingLeft: 0, marginBottom: 6 }}>
                <ArrowLeft size={14} /> Back to All Settings Categories
              </button>
              <h1>{activeCategory.title}</h1>
              <p>{activeCategory.description}</p>
            </div>
            <span className="dash-meta-pill">
              <span>Business</span>
              <strong>{bundle.profile.name}</strong>
            </span>
          </header>

          {dirty && (
            <div className="settings-dirty-bar">
              <span><strong>Unsaved changes</strong> — save or cancel before leaving this section.</span>
            </div>
          )}

          <div className="settings-layout">
            <nav className="settings-rail" aria-label="Settings categories">
              {CATEGORIES.map((cat) => {
                const Icon = cat.icon;
                return (
                  <button
                    key={cat.id}
                    type="button"
                    className={`settings-rail-btn ${cat.id === activeCategory.id ? 'active' : ''}`}
                    onClick={() => navigateTo(`/settings/${cat.id}`)}
                  >
                    <Icon size={15} /> {cat.title}
                  </button>
                );
              })}
            </nav>
            <div>{renderSection()}</div>
          </div>
        </>
      )}
    </Shell>
  );
}
