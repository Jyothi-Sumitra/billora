import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  BarChart3,
  Bell,
  BookOpen,
  Building2,
  CheckCircle2,
  Database,
  FileText,
  History,
  LogOut,
  Package,
  Plus,
  Receipt,
  Settings,
  ShieldCheck,
  UserCheck,
  UserPlus,
  Users,
} from 'lucide-react';
import { api, openAuthBlob } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { AnalyticsPoint, RevenueChart } from '../components/RevenueChart';
import { FinancialYearOption } from '../types';

interface DashboardPayload {
  as_of_date: string;
  active_financial_year: string;
  active_financial_year_label: string;
  period: { key: string; from_date: string; to_date: string; financial_year: string };
  overview: {
    total_invoiced: string;
    payments_received: string;
    current_outstanding: string;
    current_outstanding_display: string;
    total_invoices_generated: number;
    fully_settled_invoices: number;
    pending_invoices: number;
  };
  analytics: AnalyticsPoint[];
  outstanding_accounts: {
    customer_id: number;
    customer_name: string;
    area?: string | null;
    active: boolean;
    total_invoiced: string;
    total_paid: string;
    outstanding_balance: string;
    outstanding_balance_display: string;
    last_payment_date?: string | null;
  }[];
  recent_transactions: {
    id: number;
    date: string;
    customer_id: number;
    customer_name: string;
    voucher_type: string;
    voucher_number: string;
    entry_type: string;
    direction: 'DR' | 'CR';
    amount: string;
    status: string;
    narration: string;
    invoice_id?: number | null;
    payment_receipt_id?: number | null;
  }[];
  alerts: {
    severity: 'high' | 'medium' | 'info';
    kind: string;
    title: string;
    detail: string;
    customer_id?: number | null;
    invoice_id?: number | null;
    payment_receipt_id?: number | null;
  }[];
  customer_insights: {
    total_active_customers: number;
    new_customers_this_month: number;
    customers_with_outstanding: number;
    frequently_billed: { customer_id: number; customer_name: string; invoice_count: number; total_billed: string }[];
    highest_purchasing: { customer_id: number; customer_name: string; total_billed: string; invoice_count: number }[];
  };
  system: {
    database_connected: boolean;
    database_engine: string;
    database_latency_ms: number;
    backup_configured: boolean;
    backup_status: string;
  };
}

interface SubscriptionOverview {
  business_id: number;
  status: string;
  plan: {
    id: number;
    code: string;
    name: string;
    description?: string | null;
    price_inr_monthly: string;
    price_inr_yearly: string;
    trial_days: number;
    grace_period_days: number;
  };
  dates: {
    trial_ends_at?: string | null;
    current_period_start?: string | null;
    current_period_end?: string | null;
    grace_ends_at?: string | null;
    days_remaining?: number | null;
  };
  usage: {
    invoices_this_month: number;
    active_members: number;
    pending_invitations: number;
    users_effective: number;
    customers: number;
    products: number;
    stored_backups: number;
    storage_bytes: number;
    storage_mb: number;
  };
  limits: {
    max_users?: number | null;
    max_invoices_per_month?: number | null;
    max_customers?: number | null;
    max_products?: number | null;
    max_storage_mb?: number | null;
  };
  features: Record<string, boolean>;
  warnings: string[];
  billing?: {
    gateway_configured?: boolean;
    supported_mode?: string;
    providers?: string[];
  };
  upgrade_contact_email?: string;
}

const fmtCurrency = (v: string | number) =>
  `₹ ${Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function DashboardPage({ Shell }: { Shell: React.FC<{ children: React.ReactNode }> }) {
  const nav = useNavigate();
  const { hasPermission, signOut, user } = useAuth();
  const alertsRef = useRef<HTMLDivElement>(null);

  const [business, setBusiness] = useState<any>(null);
  const [fys, setFys] = useState<FinancialYearOption[]>([]);
  const [period, setPeriod] = useState<'today' | 'week' | 'month' | 'fy' | 'custom'>('fy');
  const [selectedFy, setSelectedFy] = useState<string>('');
  const [fromDate, setFromDate] = useState<string>('');
  const [toDate, setToDate] = useState<string>('');
  const [chartRange, setChartRange] = useState<'fy' | '6m' | '12m'>('fy');

  const [data, setData] = useState<DashboardPayload | null>(null);
  const [subInfo, setSubInfo] = useState<SubscriptionOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [showProfileMenu, setShowProfileMenu] = useState(false);

  useEffect(() => {
    api('/api/business').then(setBusiness).catch(() => {});
    api<SubscriptionOverview>('/api/subscription/me').then(setSubInfo).catch(() => {});
    api<FinancialYearOption[]>('/api/financial-years')
      .then((list) => {
        setFys(list);
        const cur = list.find((x) => x.is_current) || list[0];
        if (cur) setSelectedFy(cur.short);
      })
      .catch(() => {});
  }, []);

  const loadDashboard = async () => {
    setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams();
      params.set('period', period);
      params.set('chart_range', chartRange);
      if (selectedFy) params.set('financial_year', selectedFy);
      if (period === 'custom') {
        if (fromDate) params.set('from_date', fromDate);
        if (toDate) params.set('to_date', toDate);
      }
      const res = await api<DashboardPayload>(`/api/dashboard?${params.toString()}`);
      setData(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDashboard();
  }, [period, selectedFy, fromDate, toDate, chartRange]);

  const statusBadgeClass = (st: string) => {
    if (st === 'Settled' || st === 'Issued') return 'badge-settlement';
    if (st === 'Partial') return 'badge-partial';
    if (st === 'Advance') return 'badge-advance';
    if (st === 'Reversed') return 'badge-muted';
    return 'badge-invoice';
  };

  const openTransaction = (t: DashboardPayload['recent_transactions'][number]) => {
    if (t.invoice_id && t.entry_type === 'INVOICE') {
      void openAuthBlob(`/api/invoices/${t.invoice_id}/pdf`);
      return;
    }
    if (t.customer_id) {
      nav(`/party-ledger?customerId=${t.customer_id}`);
    }
  };

  return (
    <Shell>
      {/* 1. DASHBOARD HEADER */}
      <div className="dash-topbar card">
        <div className="dash-brand-block">
          <img src="/favicon.png" alt="Jobills logo" className="dash-logo" />
          <div>
            <div className="dash-biz-title">{business?.name || 'Business Dashboard'}</div>
            <div className="dash-biz-sub">
              {business?.gstin ? `GSTIN: ${business.gstin}` : 'GSTIN not set'}
              {business?.state ? ` · ${business.state} (${business.state_code})` : ''}
            </div>
          </div>
        </div>

        <div className="dash-header-right">
          <div className="dash-meta-pill">
            <span>Date</span>
            <strong>{data?.as_of_date || new Date().toISOString().slice(0, 10)}</strong>
          </div>
          <div className="dash-meta-pill">
            <span>Active FY</span>
            <strong>FY {data?.active_financial_year_label || '2026-27'}</strong>
          </div>

          <button
            type="button"
            className="icon-bell-btn"
            title="View Payment Alerts & Notifications"
            onClick={() => alertsRef.current?.scrollIntoView({ behavior: 'smooth' })}
          >
            <Bell size={18} />
            {data && data.alerts.length > 0 && <span className="bell-count">{data.alerts.length}</span>}
          </button>

          <div className="profile-wrap">
            <button type="button" className="profile-trigger" onClick={() => setShowProfileMenu((v) => !v)}>
              <span className="profile-avatar">
                {(business?.user?.full_name || 'U').slice(0, 1).toUpperCase()}
              </span>
              <span className="profile-name">{business?.user?.full_name || 'Account'}</span>
            </button>
            {showProfileMenu && (
              <div className="profile-menu">
                <div className="profile-menu-head">
                  <strong>{user?.full_name || business?.user?.full_name || 'Business Owner'}</strong>
                  <small>{user?.email || business?.user?.email || ''}</small>
                  {(user?.role || business?.user?.role) && <small>Role: {user?.role || business?.user?.role}</small>}
                </div>
                {hasPermission('settings.manage') && (
                  <>
                    <button type="button" onClick={() => { setShowProfileMenu(false); nav('/settings/security'); }}>
                      <ShieldCheck size={14} /> Security &amp; Reset Link
                    </button>
                    <button type="button" onClick={() => { setShowProfileMenu(false); nav('/settings'); }}>
                      <Settings size={14} /> Settings &amp; Configuration
                    </button>
                    <button type="button" onClick={() => { setShowProfileMenu(false); nav('/template'); }}>
                      <FileText size={14} /> Invoice Template
                    </button>
                  </>
                )}
                <button
                  type="button"
                  style={{ color: '#b42318' }}
                  onClick={() => {
                    signOut();
                    nav('/login');
                  }}
                >
                  <LogOut size={14} /> Sign out
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* 8. QUICK ACTIONS */}
      <div className="quick-actions-bar">
        {hasPermission('invoices.create') && (
          <button className="primary quick-cta" onClick={() => nav('/invoices/new')}>
            <Plus size={17} /> Create Invoice
          </button>
        )}
        {hasPermission('payments.record') && (
          <button className="secondary" onClick={() => nav('/payments')}>
            <Receipt size={15} /> Record Payment
          </button>
        )}
        {hasPermission('customers.create') && (
          <button className="secondary" onClick={() => nav('/customers')}>
            <UserPlus size={15} /> Add Customer
          </button>
        )}
        {hasPermission('products.manage') && (
          <button className="secondary" onClick={() => nav('/products')}>
            <Package size={15} /> Add Product
          </button>
        )}
        {hasPermission('ledger.read') && (
          <button className="secondary" onClick={() => nav('/party-ledger')}>
            <BookOpen size={15} /> Party Ledger
          </button>
        )}
        {hasPermission('invoices.read') && (
          <button className="secondary" onClick={() => nav('/invoices')}>
            <History size={15} /> Invoice History
          </button>
        )}
        {hasPermission('reports.read') && (
          <button className="secondary" onClick={() => nav('/reports')}>
            <BarChart3 size={15} /> Financial Reports
          </button>
        )}
      </div>

      {/* 2. FINANCIAL OVERVIEW + DATE FILTERS */}
      <div className="dash-filter-row">
        <div className="period-pills">
          {(
            [
              ['today', 'Today'],
              ['week', 'This Week'],
              ['month', 'This Month'],
              ['fy', 'This Financial Year'],
              ['custom', 'Custom Date Range'],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              className={period === k ? 'pill-btn pill-active' : 'pill-btn'}
              onClick={() => setPeriod(k)}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="row-gap">
          {period === 'fy' && (
            <select
              className="compact-select"
              value={selectedFy}
              onChange={(e) => setSelectedFy(e.target.value)}
              aria-label="Financial Year"
            >
              {fys.map((f) => (
                <option key={f.short} value={f.short}>
                  FY {f.label}{f.is_current ? ' (Current)' : ''}
                </option>
              ))}
            </select>
          )}
          {period === 'custom' && (
            <>
              <input className="compact-input" type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
              <span style={{ color: '#64748b', fontSize: 13 }}>to</span>
              <input className="compact-input" type="date" value={toDate} onChange={(e) => setToDate(e.target.value)} />
            </>
          )}
        </div>
      </div>

      {error && <div className="error">{error}</div>}
      {loading && !data && <div className="card">Loading business dashboard...</div>}

      {data && (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <span>Total Invoiced</span>
              <strong style={{ color: '#175ea8' }}>{fmtCurrency(data.overview.total_invoiced)}</strong>
              <small>{data.period.from_date} to {data.period.to_date}</small>
            </div>
            <div className="kpi-card">
              <span>Payments Received</span>
              <strong style={{ color: '#0f766e' }}>{fmtCurrency(data.overview.payments_received)}</strong>
              <small>Verified recorded receipts</small>
            </div>
            <div className="kpi-card">
              <span>Current Outstanding</span>
              <strong className={Number(data.overview.current_outstanding) > 0 ? 'bal-dr' : 'bal-zero'}>
                ₹ {data.overview.current_outstanding_display}
              </strong>
              <small>Reconciled across all customer accounts</small>
            </div>
            <div className="kpi-card">
              <span>Total Invoices Generated</span>
              <strong>{data.overview.total_invoices_generated}</strong>
              <small>Issued GST invoices in period</small>
            </div>
            <div className="kpi-card">
              <span>Fully Settled Invoices</span>
              <strong style={{ color: '#15803d' }}>{data.overview.fully_settled_invoices}</strong>
              <small>Paid 100% via allocations</small>
            </div>
            <div className="kpi-card">
              <span>Pending Invoices</span>
              <strong style={{ color: data.overview.pending_invoices > 0 ? '#b45309' : '#15803d' }}>
                {data.overview.pending_invoices}
              </strong>
              <small>Unpaid or partially paid</small>
            </div>
          </div>

          {/* 3. REVENUE AND PAYMENT ANALYTICS + 6. ALERTS */}
          <div className="dash-two-col">
            <div className="card">
              <div className="card-head-row">
                <div>
                  <h2 style={{ margin: 0 }}>Revenue & Payment Analytics</h2>
                  <p style={{ margin: '3px 0 0', fontSize: 13 }}>Monthly invoiced values, payment collections, and outstanding trend.</p>
                </div>
                <select
                  className="compact-select"
                  value={chartRange}
                  onChange={(e) => setChartRange(e.target.value as any)}
                  aria-label="Chart Reporting Period"
                >
                  <option value="fy">Selected FY (Apr–Mar)</option>
                  <option value="6m">Last 6 Months</option>
                  <option value="12m">Last 12 Months</option>
                </select>
              </div>
              <RevenueChart data={data.analytics} />
            </div>

            <div className="card" ref={alertsRef}>
              <div className="card-head-row">
                <h2 style={{ margin: 0 }}>Payment Alerts & Notifications</h2>
                <span className="badge badge-invoice">{data.alerts.length}</span>
              </div>
              {data.alerts.length === 0 ? (
                <div className="empty-state">
                  <CheckCircle2 size={20} color="#15803d" />
                  <span>All invoices are settled and no pending verification alerts exist.</span>
                </div>
              ) : (
                <div className="alert-list">
                  {data.alerts.map((a, idx) => (
                    <div
                      key={idx}
                      className={`alert-item alert-${a.severity}`}
                      onClick={() => {
                        if (a.invoice_id) void openAuthBlob(`/api/invoices/${a.invoice_id}/pdf`);
                        else if (a.customer_id) nav(`/party-ledger?customerId=${a.customer_id}`);
                        else if (a.kind === 'DRAFT_INVOICES') nav('/invoices');
                      }}
                    >
                      <AlertTriangle size={16} />
                      <div>
                        <strong>{a.title}</strong>
                        <div>{a.detail}</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* 4. OUTSTANDING CUSTOMER ACCOUNTS + 5. RECENT TRANSACTIONS */}
          <div className="dash-two-col" style={{ marginTop: 18 }}>
            <div className="card">
              <div className="card-head-row">
                <h2 style={{ margin: 0 }}>Outstanding Customer Accounts</h2>
                <button className="link-btn" onClick={() => nav('/party-ledger')}>View all accounts</button>
              </div>
              {data.outstanding_accounts.length === 0 ? (
                <p style={{ color: '#64748b' }}>No customer account activity recorded yet.</p>
              ) : (
                <div style={{ overflowX: 'auto' }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Customer Name</th>
                        <th className="num">Invoiced</th>
                        <th className="num">Paid</th>
                        <th className="num">Outstanding</th>
                        <th>Last Payment</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.outstanding_accounts.slice(0, 8).map((row) => (
                        <tr
                          key={row.customer_id}
                          className="clickable-row"
                          onClick={() => nav(`/party-ledger?customerId=${row.customer_id}`)}
                        >
                          <td>
                            <strong>{row.customer_name}</strong>
                            {row.area && <><br /><small>{row.area}</small></>}
                          </td>
                          <td className="num">{fmtCurrency(row.total_invoiced)}</td>
                          <td className="num">{fmtCurrency(row.total_paid)}</td>
                          <td className={`num ${Number(row.outstanding_balance) > 0 ? 'bal-dr' : 'bal-zero'}`}>
                            <strong>{row.outstanding_balance_display}</strong>
                          </td>
                          <td>{row.last_payment_date || '-'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="card">
              <div className="card-head-row">
                <h2 style={{ margin: 0 }}>Recent Transactions</h2>
                <button className="link-btn" onClick={() => nav('/payments')}>Manage payments</button>
              </div>
              {data.recent_transactions.length === 0 ? (
                <p style={{ color: '#64748b' }}>No transactions recorded yet.</p>
              ) : (
                <div style={{ overflowX: 'auto' }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Date</th>
                        <th>Customer</th>
                        <th>Voucher</th>
                        <th className="num">Amount</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.recent_transactions.map((t) => (
                        <tr key={t.id} className="clickable-row" onClick={() => openTransaction(t)}>
                          <td>{t.date}</td>
                          <td>{t.customer_name}</td>
                          <td>
                            <span className={`badge ${statusBadgeClass(t.status)}`}>{t.voucher_type}</span>{' '}
                            <small>{t.voucher_number}</small>
                          </td>
                          <td className="num">
                            <strong>{fmtCurrency(t.amount)}</strong> <small>{t.direction}</small>
                          </td>
                          <td><span className={`badge ${statusBadgeClass(t.status)}`}>{t.status}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {/* 7. CUSTOMER INSIGHTS + 9. BUSINESS INFORMATION */}
          <div className="dash-two-col" style={{ marginTop: 18 }}>
            <div className="card">
              <h2 style={{ marginTop: 0 }}>Customer Insights</h2>
              <div className="insights-stats">
                <div className="insight-mini">
                  <Users size={16} color="#175ea8" />
                  <div>
                    <strong>{data.customer_insights.total_active_customers}</strong>
                    <span>Active Customers</span>
                  </div>
                </div>
                <div className="insight-mini">
                  <UserPlus size={16} color="#0f766e" />
                  <div>
                    <strong>{data.customer_insights.new_customers_this_month}</strong>
                    <span>New This Month</span>
                  </div>
                </div>
                <div className="insight-mini">
                  <UserCheck size={16} color="#b45309" />
                  <div>
                    <strong>{data.customer_insights.customers_with_outstanding}</strong>
                    <span>With Outstanding</span>
                  </div>
                </div>
              </div>

              <div className="insights-lists">
                <div>
                  <strong>Frequently Billed Customers</strong>
                  {data.customer_insights.frequently_billed.length === 0 ? (
                    <p style={{ fontSize: 13 }}>No issued invoices yet.</p>
                  ) : (
                    <ul className="clean-list">
                      {data.customer_insights.frequently_billed.map((c) => (
                        <li key={c.customer_id} onClick={() => nav(`/party-ledger?customerId=${c.customer_id}`)}>
                          <span>{c.customer_name}</span>
                          <small>{c.invoice_count} invoice(s)</small>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <strong>Highest Purchasing Customers</strong>
                  {data.customer_insights.highest_purchasing.length === 0 ? (
                    <p style={{ fontSize: 13 }}>No issued invoices yet.</p>
                  ) : (
                    <ul className="clean-list">
                      {data.customer_insights.highest_purchasing.map((c) => (
                        <li key={c.customer_id} onClick={() => nav(`/party-ledger?customerId=${c.customer_id}`)}>
                          <span>{c.customer_name}</span>
                          <small>{fmtCurrency(c.total_billed)}</small>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </div>

            <div className="card">
              <h2 style={{ marginTop: 0 }}>Business & System Information</h2>
              <div className="biz-info-grid">
                <div><Building2 size={15} /> <strong>Business Name:</strong> {business?.name || '-'}</div>
                <div><strong>GSTIN:</strong> {business?.gstin || 'Not configured'}</div>
                <div><strong>Active Financial Year:</strong> FY {data.active_financial_year_label}</div>
                <div>
                  <Database size={15} /> <strong>Database:</strong>{' '}
                  <span style={{ color: data.system.database_connected ? '#15803d' : '#b42318', fontWeight: 600 }}>
                    {data.system.database_connected
                      ? `Connected (${data.system.database_engine} · ${data.system.database_latency_ms} ms)`
                      : 'Disconnected'}
                  </span>
                </div>
                <div><strong>Backup Status:</strong> {data.system.backup_status}</div>
              </div>
            </div>
          </div>

          {subInfo && (
            <div className="card" data-testid="admin-subscription-card" style={{ marginTop: 18 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12, marginBottom: 14 }}>
                <div>
                  <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
                    <ShieldCheck size={18} /> Subscription & Plan Usage
                  </h2>
                  <div style={{ fontSize: 13, color: '#475569', marginTop: 4 }}>
                    <strong>{subInfo.plan.name}</strong> ({subInfo.plan.code})
                    {subInfo.plan.description ? ` — ${subInfo.plan.description}` : ''}
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <span
                    data-testid="subscription-status-badge"
                    className={`badge ${
                      subInfo.status === 'ACTIVE' || subInfo.status === 'LEGACY_EXEMPT'
                        ? 'badge-settlement'
                        : subInfo.status === 'TRIALING'
                          ? 'badge-invoice'
                          : subInfo.status === 'PAST_DUE'
                            ? 'badge-partial'
                            : 'badge-muted'
                    }`}
                  >
                    {subInfo.status}
                  </span>
                  {hasPermission('settings.manage') && subInfo.upgrade_contact_email && (
                    <a
                      className="btn-secondary"
                      href={`mailto:${subInfo.upgrade_contact_email}?subject=${encodeURIComponent(`Upgrade / Plan Inquiry - ${business?.name || 'JOBILLS'}`)}`}
                      style={{ textDecoration: 'none', fontSize: 13, padding: '6px 12px' }}
                    >
                      Upgrade / Contact Support
                    </a>
                  )}
                </div>
              </div>

              {subInfo.warnings.length > 0 && (
                <div
                  style={{
                    background: '#fffbeb',
                    border: '1px solid #fde68a',
                    borderRadius: 10,
                    padding: '10px 14px',
                    marginBottom: 14,
                    color: '#92400e',
                    fontSize: 13,
                  }}
                >
                  {subInfo.warnings.map((w, idx) => (
                    <div key={idx} style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: idx < subInfo.warnings.length - 1 ? 4 : 0 }}>
                      <AlertTriangle size={14} /> <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="biz-info-grid" style={{ marginBottom: 14 }}>
                <div>
                  <strong>Billing Rate:</strong> ₹ {Number(subInfo.plan.price_inr_monthly || 0).toLocaleString('en-IN')}/mo · ₹{' '}
                  {Number(subInfo.plan.price_inr_yearly || 0).toLocaleString('en-IN')}/yr
                </div>
                {subInfo.dates.trial_ends_at && (
                  <div><strong>Trial Ends:</strong> {new Date(subInfo.dates.trial_ends_at).toLocaleDateString('en-IN')}</div>
                )}
                {subInfo.dates.current_period_end && (
                  <div><strong>Renewal / Period End:</strong> {new Date(subInfo.dates.current_period_end).toLocaleDateString('en-IN')}</div>
                )}
                {subInfo.dates.grace_ends_at && (
                  <div><strong>Grace Ends:</strong> {new Date(subInfo.dates.grace_ends_at).toLocaleDateString('en-IN')}</div>
                )}
                {subInfo.dates.days_remaining !== null && subInfo.dates.days_remaining !== undefined && (
                  <div><strong>Days Remaining:</strong> {subInfo.dates.days_remaining} day(s)</div>
                )}
                <div>
                  <strong>Enabled Features:</strong>{' '}
                  {Object.entries(subInfo.features || {})
                    .filter(([, enabled]) => enabled)
                    .map(([k]) => k.toUpperCase())
                    .join(', ') || 'Core Invoicing'}
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
                {[
                  { label: 'Invoices (This Month)', used: subInfo.usage.invoices_this_month, max: subInfo.limits.max_invoices_per_month },
                  { label: 'Team Users & Invites', used: subInfo.usage.users_effective, max: subInfo.limits.max_users },
                  { label: 'Customers', used: subInfo.usage.customers, max: subInfo.limits.max_customers },
                  { label: 'Products', used: subInfo.usage.products, max: subInfo.limits.max_products },
                  { label: 'Storage (MB)', used: subInfo.usage.storage_mb, max: subInfo.limits.max_storage_mb },
                ].map((m) => {
                  const pct = m.max && m.max > 0 ? Math.min(100, Math.round((Number(m.used) / Number(m.max)) * 100)) : 0;
                  const nearCap = m.max && m.max > 0 && Number(m.used) >= Number(m.max);
                  return (
                    <div key={m.label} style={{ border: '1px solid #e2e8f0', borderRadius: 10, padding: '10px 12px', background: '#f8fafc' }}>
                      <div style={{ fontSize: 12, color: '#64748b' }}>{m.label}</div>
                      <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2, color: nearCap ? '#b42318' : '#0f172a' }}>
                        {m.used} / {m.max ?? 'Unlimited'}
                      </div>
                      {m.max ? (
                        <div style={{ height: 6, borderRadius: 99, background: '#e2e8f0', overflow: 'hidden', marginTop: 6 }}>
                          <div style={{ width: `${pct}%`, height: '100%', background: nearCap ? '#dc2626' : '#0284c7' }} />
                        </div>
                      ) : (
                        <div style={{ fontSize: 11, color: '#15803d', marginTop: 6 }}>No cap on current plan</div>
                      )}
                    </div>
                  );
                })}
              </div>

              <div style={{ marginTop: 12, fontSize: 12, color: '#64748b' }}>
                Billing Mode:{' '}
                {subInfo.billing?.gateway_configured
                  ? 'Automated Online Billing'
                  : 'Manual / Legacy Exempt (No online payment gateway enabled yet)'}
                {subInfo.upgrade_contact_email ? ` · Contact ${subInfo.upgrade_contact_email} for plan changes.` : ''}
              </div>
            </div>
          )}
        </>
      )}
    </Shell>
  );
}
