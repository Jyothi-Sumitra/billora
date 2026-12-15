import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Bell,
  Building2,
  CalendarRange,
  Database,
  FileText,
  History,
  Info,
  Palette,
  Percent,
  Search,
  Shield,
  Users,
  Wallet,
} from 'lucide-react';
import { api } from '../../services/api';
import { FinancialYearOption, VoucherSeries } from '../../types';
import { UsersPage } from '../UsersPage';
import { FinancialYearSettingsSection } from './FinancialYearSettingsSection';
import { InvoiceSettingsSection } from './InvoiceSettingsSection';
import {
  AboutSupportSection,
  AppearanceSettingsSection,
  AuditLogsSection,
  DataManagementSection,
  NotificationsSettingsSection,
  SecuritySettingsSection,
} from './OperationsSettingsSections';
import { PaymentSettingsSection } from './PaymentSettingsSection';
import { ProfileSettingsSection } from './ProfileSettingsSection';
import { TaxSettingsSection } from './TaxSettingsSection';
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
    title: 'Invoice Configuration',
    description: 'Invoice prefix, voucher numbering series, PDF template upload, layout, and sample preview.',
    keywords: 'prefix number series template pdf footer notes due date layout sample dc transport voucher',
    icon: FileText,
    badge: (b) => `${b.invoice.voucher_prefix} · #${b.invoice.next_invoice_number}`,
  },
  {
    id: 'tax',
    title: 'Tax & GST Configuration',
    description: 'Default GST slabs, CGST/SGST/IGST rules, HSN defaults, reverse charge, and rounding.',
    keywords: 'gst cgst sgst igst hsn sac place of supply tax inclusive reverse charge rounding format',
    icon: Percent,
    badge: (b) => `Default ${b.tax.default_gst_rate}%`,
  },
  {
    id: 'payment',
    title: 'Payment Settings',
    description: 'Bank, cash, UPI, cheque accounts, supported modes, BR/CR series, and FIFO allocation rules.',
    keywords: 'bank cash upi cheque mode receipt br cr advance voucher allocation narration',
    icon: Wallet,
    badge: (b) => b.payment.default_payment_mode.replace('_', ' '),
  },
  {
    id: 'financial-year',
    title: 'Financial Year & Accounting',
    description: 'Indian FY (Apr 1 – Mar 31), currency INR, formatting, period locking, and FY closing.',
    keywords: 'fy financial year april march currency inr opening balance lock period close date format decimal',
    icon: CalendarRange,
    badge: (b) => `FY ${b.financial_year.active_financial_year}`,
  },
  {
    id: 'users',
    title: 'User & Access Management',
    description: 'Create business users in PostgreSQL, assign Owner/Admin/Accountant/Staff/Viewer roles, reset passwords.',
    keywords: 'users roles owner admin accountant staff viewer invite password access rbac permissions',
    icon: Users,
    badge: (b) => `${b.summary.user_count} Users`,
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
    description: 'Light/dark theme, blue & cyan brand accents, table density, language, and landing page.',
    keywords: 'theme dark light color accent sidebar language currency density dashboard zoom',
    icon: Palette,
    badge: (b) => (b.appearance.theme_mode === 'dark' ? 'Dark' : 'Light'),
  },
  {
    id: 'security',
    title: 'Security',
    description: 'Change password, active session version, logout all devices, login history, and failed attempts.',
    keywords: 'password session logout devices timeout login history failed 2fa recovery',
    icon: Shield,
    badge: () => 'Protected',
  },
  {
    id: 'data',
    title: 'Data Management',
    description: 'Encrypted or SHA-256 verified backup, restore, CSV exports, and duplicate-safe CSV imports.',
    keywords: 'backup restore export csv import customers products invoices payments',
    icon: Database,
    badge: (b) => (b.data.last_backup_at ? 'Backup Verified' : 'Manual Ready'),
  },
  {
    id: 'audit-logs',
    title: 'Audit Logs',
    description: 'Immutable append-only activity trail for settings, invoices, payments, customers, and users.',
    keywords: 'audit trail history logs changes user actions immutable',
    icon: History,
    badge: (b) => `${b.summary.audit_count} Events`,
  },
  {
    id: 'about',
    title: 'About & Support',
    description: 'Solution Ultimate v0.2.0 release notes, documentation, support, licence, and sign out.',
    keywords: 'about version release notes help support bug privacy terms licence logout',
    icon: Info,
    badge: () => 'v0.2.0',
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

  const activeCategory = useMemo(() => CATEGORIES.find((c) => c.id === category) || null, [category]);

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
        <div className="card"><p>Loading Solution Ultimate Settings...</p></div>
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
      case 'tax':
        return <TaxSettingsSection bundle={bundle} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'payment':
        return <PaymentSettingsSection bundle={bundle} fys={fys} series={series} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'financial-year':
        return <FinancialYearSettingsSection bundle={bundle} fys={fys} onSaved={loadAll} onDirtyChange={setDirty} />;
      case 'users':
        return <UsersPage Shell={Shell} embedded />;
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
                Solution Ultimate · {bundle.profile.name} · Signed in as {bundle.user.full_name} ({bundle.user.role})
              </p>
            </div>
            <div className="settings-search-wrap">
              <Search size={16} />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search settings (e.g. GSTIN, BR/CR, logo, backup...)"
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
