import React, { useEffect, useState } from 'react';
import { AlertTriangle, CreditCard, ShieldCheck } from 'lucide-react';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';

interface AvailablePlanOption {
  id: number;
  code: string;
  name: string;
  description?: string | null;
  price_inr_monthly: string;
  price_inr_yearly: string;
  annual_savings_pct?: number;
  max_users?: number | null;
  max_invoices_per_month?: number | null;
  max_customers?: number | null;
  max_products?: number | null;
  max_storage_mb?: number | null;
  features: Record<string, boolean>;
}

interface SubscriptionOverview {
  business_id: number;
  status: string;
  billing_cycle?: 'MONTHLY' | 'ANNUAL' | string;
  current_rate_inr?: string;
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
  available_plans?: AvailablePlanOption[];
  billing?: {
    gateway_configured?: boolean;
    supported_mode?: string;
    providers?: string[];
  };
  upgrade_contact_email?: string;
}

export function SubscriptionPage({ Shell }: { Shell: React.FC<{ children: React.ReactNode }> }) {
  const { hasPermission } = useAuth();
  const [business, setBusiness] = useState<any>(null);
  const [subInfo, setSubInfo] = useState<SubscriptionOverview | null>(null);
  const [planCycleView, setPlanCycleView] = useState<'MONTHLY' | 'ANNUAL'>('MONTHLY');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    setError('');
    Promise.all([
      api('/api/business').catch(() => null),
      api<SubscriptionOverview>('/api/subscription/me'),
    ])
      .then(([biz, sub]) => {
        setBusiness(biz);
        setSubInfo(sub);
        setPlanCycleView(sub.billing_cycle === 'ANNUAL' ? 'ANNUAL' : 'MONTHLY');
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, []);

  return (
    <Shell>
      <header>
        <div>
          <h1 style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <CreditCard size={24} /> Subscription &amp; Plan Usage
          </h1>
          <p>View your active plan, billing cycle (Monthly or Annually), quota usage, and available plan options.</p>
        </div>
      </header>

      {error && <div className="error">{error}</div>}
      {loading && (
        <div className="card">
          <p className="muted-note">Loading subscription details...</p>
        </div>
      )}

      {!loading && subInfo && (
        <>
          <div className="card" data-testid="admin-subscription-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12, marginBottom: 14 }}>
              <div>
                <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <ShieldCheck size={18} /> Current Plan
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
                    href={`mailto:${subInfo.upgrade_contact_email}?subject=${encodeURIComponent(`Upgrade / Plan Inquiry (${subInfo.billing_cycle === 'ANNUAL' ? 'Annual' : 'Monthly'}) - ${business?.name || 'JOBILLS'}`)}`}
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
                <strong>Billing Cycle:</strong>{' '}
                {subInfo.billing_cycle === 'ANNUAL' ? 'Annually (Yearly)' : 'Monthly'}
              </div>
              <div>
                <strong>Current Plan Rate:</strong>{' '}
                ₹ {Number(subInfo.current_rate_inr ?? (subInfo.billing_cycle === 'ANNUAL' ? subInfo.plan.price_inr_yearly : subInfo.plan.price_inr_monthly) ?? 0).toLocaleString('en-IN')}
                {subInfo.billing_cycle === 'ANNUAL' ? '/yr' : '/mo'}
              </div>
              <div>
                <strong>Options (Mo / Yr):</strong> ₹ {Number(subInfo.plan.price_inr_monthly || 0).toLocaleString('en-IN')}/mo · ₹{' '}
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

          {(subInfo.available_plans?.length ?? 0) > 0 && (
            <div className="card" style={{ marginTop: 18 }} data-testid="subscription-plans-compare">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 14 }}>
                <div>
                  <h2 style={{ margin: 0 }}>Available Plans — Monthly vs Annual</h2>
                  <div style={{ fontSize: 12.5, color: '#64748b', marginTop: 2 }}>
                    Switch between Monthly and Annual pricing and contact support to activate or change your plan.
                  </div>
                </div>
                <div className="period-pills" role="group" aria-label="Billing cycle toggle">
                  <button
                    type="button"
                    className={`period-pill ${planCycleView === 'MONTHLY' ? 'active' : ''}`}
                    onClick={() => setPlanCycleView('MONTHLY')}
                  >
                    Monthly
                  </button>
                  <button
                    type="button"
                    className={`period-pill ${planCycleView === 'ANNUAL' ? 'active' : ''}`}
                    onClick={() => setPlanCycleView('ANNUAL')}
                  >
                    Annually
                  </button>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 12 }}>
                {subInfo.available_plans!.map((pl) => {
                  const isCurrent = pl.code === subInfo.plan.code && (subInfo.billing_cycle || 'MONTHLY') === planCycleView;
                  const price = planCycleView === 'ANNUAL' ? Number(pl.price_inr_yearly || 0) : Number(pl.price_inr_monthly || 0);
                  const cycleLabel = planCycleView === 'ANNUAL' ? 'Annually' : 'Monthly';
                  return (
                    <div
                      key={pl.id}
                      style={{
                        border: isCurrent ? '1.5px solid #175ea8' : '1px solid #e2e8f0',
                        borderRadius: 10,
                        padding: 14,
                        background: isCurrent ? '#f0f7ff' : '#ffffff',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <strong>{pl.name}</strong>
                        {planCycleView === 'ANNUAL' && (pl.annual_savings_pct ?? 0) > 0 && (
                          <span className="badge badge-settlement">Save {pl.annual_savings_pct}%</span>
                        )}
                      </div>
                      <div style={{ fontSize: 20, fontWeight: 700, margin: '8px 0 4px', color: '#0f172a' }}>
                        ₹ {price.toLocaleString('en-IN')}{' '}
                        <span style={{ fontSize: 12, fontWeight: 500, color: '#64748b' }}>
                          / {planCycleView === 'ANNUAL' ? 'year' : 'month'}
                        </span>
                      </div>
                      <div style={{ fontSize: 11.5, color: '#64748b', marginBottom: 10 }}>
                        Alt: ₹ {Number(planCycleView === 'ANNUAL' ? pl.price_inr_monthly : pl.price_inr_yearly).toLocaleString('en-IN')}
                        {planCycleView === 'ANNUAL' ? '/mo' : '/yr'}
                      </div>
                      <div style={{ fontSize: 12.5, color: '#475569', lineHeight: 1.5, marginBottom: 12 }}>
                        {pl.max_invoices_per_month ?? 'Unlimited'} invoices/mo · {pl.max_users ?? 'Unlimited'} team users · {pl.max_customers ?? 'Unlimited'} customers
                      </div>
                      {isCurrent ? (
                        <span className="badge badge-invoice">Current ({cycleLabel})</span>
                      ) : (
                        subInfo.upgrade_contact_email && (
                          <a
                            className="btn-secondary"
                            href={`mailto:${subInfo.upgrade_contact_email}?subject=${encodeURIComponent(`Plan Switch Request: ${pl.name} (${pl.code}) - ${cycleLabel} for ${business?.name || 'JOBILLS'}`)}`}
                            style={{ textDecoration: 'none', fontSize: 12, padding: '6px 10px', display: 'inline-block' }}
                          >
                            Request {cycleLabel}
                          </a>
                        )
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}
    </Shell>
  );
}
