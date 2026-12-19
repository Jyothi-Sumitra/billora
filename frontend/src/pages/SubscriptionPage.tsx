import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUp,
  BarChart3,
  Building2,
  Calendar,
  Check,
  Coins,
  CreditCard,
  Crown,
  Database,
  FileText,
  HardDrive,
  Headphones,
  Layers,
  Package,
  Tag,
  TrendingUp,
  Users,
  Zap,
} from 'lucide-react';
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

interface UpiPaymentIntent {
  configured: boolean;
  upi_id: string;
  upi_name: string;
  plan_code: string;
  plan_name: string;
  billing_cycle: string;
  amount_inr: string;
  txn_note: string;
  upi_link: string | null;
  gpay_link: string | null;
  phonepe_link: string | null;
  paytm_link: string | null;
  qr_svg_data_url: string | null;
}

interface PendingPlanRequest {
  id: number;
  plan_code: string;
  plan_name: string;
  billing_cycle: string;
  amount_inr: string;
  payment_mode: string;
  payment_reference: string;
  status: string;
  created_at?: string | null;
}

interface SubscriptionOverview {
  business_id: number;
  status: string;
  billing_cycle?: 'MONTHLY' | 'ANNUAL' | string;
  current_rate_inr?: string;
  pending_request?: PendingPlanRequest | null;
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

const planIconFor = (index: number) => {
  if (index === 0) return <Zap size={18} />;
  if (index === 1) return <TrendingUp size={18} />;
  return <Building2 size={18} />;
};

export function SubscriptionPage({ Shell }: { Shell: React.FC<{ children: React.ReactNode }> }) {
  const { hasPermission } = useAuth();
  const plansRef = useRef<HTMLDivElement>(null);
  const [business, setBusiness] = useState<any>(null);
  const [subInfo, setSubInfo] = useState<SubscriptionOverview | null>(null);
  const [planCycleView, setPlanCycleView] = useState<'MONTHLY' | 'ANNUAL'>('MONTHLY');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [selectedPlan, setSelectedPlan] = useState<AvailablePlanOption | null>(null);
  const [paymentMode, setPaymentMode] = useState<'UPI' | 'BANK_TRANSFER' | 'CHEQUE' | 'OTHER'>('UPI');
  const [paymentRef, setPaymentRef] = useState('');
  const [paymentNotes, setPaymentNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [upiIntent, setUpiIntent] = useState<UpiPaymentIntent | null>(null);
  const [upiLoading, setUpiLoading] = useState(false);
  const [copiedUpi, setCopiedUpi] = useState(false);

  const loadSub = async () => {
    setLoading(true);
    setError('');
    try {
      const [biz, sub] = await Promise.all([
        api('/api/business').catch(() => null),
        api<SubscriptionOverview>('/api/subscription/me'),
      ]);
      setBusiness(biz);
      setSubInfo(sub);
      setPlanCycleView(sub.billing_cycle === 'ANNUAL' ? 'ANNUAL' : 'MONTHLY');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSub();
  }, []);

  const openPlanPaymentModal = async (pl: AvailablePlanOption) => {
    setSelectedPlan(pl);
    setPaymentMode('UPI');
    setPaymentRef('');
    setPaymentNotes('');
    setError('');
    setCopiedUpi(false);
    setUpiIntent(null);
    setUpiLoading(true);
    try {
      const intent = await api<UpiPaymentIntent>(
        `/api/subscription/upi-intent?plan_code=${encodeURIComponent(pl.code)}&billing_cycle=${encodeURIComponent(planCycleView)}`,
      );
      setUpiIntent(intent);
    } catch {
      setUpiIntent(null);
    } finally {
      setUpiLoading(false);
    }
  };

  const submitPlanPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPlan || !paymentRef.trim()) return;
    setSubmitting(true);
    setError('');
    setNotice('');
    try {
      const res = await api<{ plan_name: string; billing_cycle: string; amount_inr: string; payment_reference: string }>(
        '/api/subscription/request-plan',
        {
          method: 'POST',
          body: JSON.stringify({
            plan_code: selectedPlan.code,
            billing_cycle: planCycleView,
            payment_mode: paymentMode,
            payment_reference: paymentRef.trim(),
            notes: paymentNotes.trim() || null,
          }),
        },
      );
      setNotice(
        `Payment reference ${res.payment_reference} (₹ ${Number(res.amount_inr).toLocaleString('en-IN')}) submitted for ${res.plan_name} (${res.billing_cycle === 'ANNUAL' ? 'Annually' : 'Monthly'}). Your plan will be activated once verified.`,
      );
      setSelectedPlan(null);
      setPaymentRef('');
      setPaymentNotes('');
      await loadSub();
    } catch (ex) {
      setError((ex as Error).message);
    } finally {
      setSubmitting(false);
    }
  };

  const maxAnnualSavings = Math.max(
    0,
    ...(subInfo?.available_plans || []).map((p) => p.annual_savings_pct || 0),
  );

  return (
    <Shell>
      <header style={{ marginBottom: 18 }}>
        <div>
          <h1 style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <CreditCard size={24} style={{ color: '#0f62fe' }} /> Subscription &amp; Plan Usage
          </h1>
          <p style={{ margin: 0 }}>View your active plan, billing cycle (Monthly or Annually), quota usage, and available plan options.</p>
        </div>
      </header>

      {error && <div className="error">{error}</div>}
      {notice && <p className="notice">{notice}</p>}
      {loading && (
        <div className="card">
          <p className="muted-note">Loading subscription details...</p>
        </div>
      )}

      {!loading && subInfo && (
        <>
          <div className="sub-hero-card" data-testid="admin-subscription-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 16 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                <div className="sub-crown-box">
                  <Crown size={28} />
                </div>
                <div>
                  <div style={{ fontSize: 12.5, fontWeight: 600, color: '#64748b' }}>Current Plan</div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: '#0c1e3e', lineHeight: 1.25 }}>
                    {subInfo.plan.name}{' '}
                    <span style={{ fontSize: 13, fontWeight: 600, color: '#64748b' }}>({subInfo.plan.code})</span>
                  </div>
                  {subInfo.plan.description && (
                    <div style={{ fontSize: 13, color: '#52627a', marginTop: 2 }}>{subInfo.plan.description}</div>
                  )}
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
                  style={{ padding: '6px 12px', fontSize: 11.5 }}
                >
                  {subInfo.status}
                </span>
                {(subInfo.available_plans?.length ?? 0) > 0 && (
                  <button
                    type="button"
                    className="primary"
                    style={{ width: 'auto', margin: 0, padding: '8px 16px' }}
                    onClick={() => plansRef.current?.scrollIntoView({ behavior: 'smooth' })}
                  >
                    <ArrowUp size={15} /> Upgrade Plan
                  </button>
                )}
                {hasPermission('settings.manage') && subInfo.upgrade_contact_email && (
                  <a
                    className="btn-secondary"
                    href={`mailto:${subInfo.upgrade_contact_email}?subject=${encodeURIComponent(`Upgrade / Plan Inquiry (${subInfo.billing_cycle === 'ANNUAL' ? 'Annual' : 'Monthly'}) - ${business?.name || 'JOBILLS'}`)}`}
                    style={{
                      textDecoration: 'none',
                      fontSize: 13,
                      padding: '8px 14px',
                      borderRadius: 9,
                      border: '1px solid #cbd9ee',
                      background: '#ffffff',
                      color: '#0c1e3e',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                      fontWeight: 600,
                    }}
                  >
                    <Headphones size={15} /> Contact Support
                  </a>
                )}
              </div>
            </div>

            {subInfo.pending_request && (
              <div
                style={{
                  background: '#eff6ff',
                  border: '1px solid #bfdbfe',
                  borderRadius: 10,
                  padding: '11px 14px',
                  marginTop: 14,
                  color: '#1e3a8a',
                  fontSize: 13,
                }}
              >
                <strong>Pending Payment Verification:</strong> You selected{' '}
                <strong>{subInfo.pending_request.plan_name}</strong> ({subInfo.pending_request.billing_cycle === 'ANNUAL' ? 'Annually' : 'Monthly'}) —{' '}
                ₹ {Number(subInfo.pending_request.amount_inr).toLocaleString('en-IN')} via {subInfo.pending_request.payment_mode} (Ref:{' '}
                <code>{subInfo.pending_request.payment_reference}</code>). Your plan will be activated once verified.
              </div>
            )}

            {subInfo.warnings.length > 0 && (
              <div
                style={{
                  background: '#fffbeb',
                  border: '1px solid #fde68a',
                  borderRadius: 10,
                  padding: '10px 14px',
                  marginTop: 14,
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

            <div className="sub-meta-row">
              <div className="sub-meta-item">
                <div className="sub-meta-icon"><Calendar size={17} /></div>
                <div>
                  <div className="sub-meta-label">Billing Cycle</div>
                  <div className="sub-meta-val">
                    {subInfo.billing_cycle === 'ANNUAL' ? 'Annually' : 'Monthly'}
                  </div>
                </div>
              </div>
              <div className="sub-meta-item">
                <div className="sub-meta-icon"><Coins size={17} /></div>
                <div>
                  <div className="sub-meta-label">Current Plan Rate</div>
                  <div className="sub-meta-val">
                    ₹ {Number(subInfo.current_rate_inr ?? (subInfo.billing_cycle === 'ANNUAL' ? subInfo.plan.price_inr_yearly : subInfo.plan.price_inr_monthly) ?? 0).toLocaleString('en-IN')}{' '}
                    / {subInfo.billing_cycle === 'ANNUAL' ? 'year' : 'month'}
                  </div>
                </div>
              </div>
              <div className="sub-meta-item">
                <div className="sub-meta-icon"><Tag size={17} /></div>
                <div>
                  <div className="sub-meta-label">Plan Options (Mo / Yr)</div>
                  <div className="sub-meta-val">
                    ₹ {Number(subInfo.plan.price_inr_monthly || 0).toLocaleString('en-IN')}/mo · ₹{' '}
                    {Number(subInfo.plan.price_inr_yearly || 0).toLocaleString('en-IN')}/yr
                  </div>
                </div>
              </div>
              <div className="sub-meta-item">
                <div className="sub-meta-icon"><Zap size={17} /></div>
                <div>
                  <div className="sub-meta-label">Enabled Features</div>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 3 }}>
                    {Object.entries(subInfo.features || {})
                      .filter(([, enabled]) => enabled)
                      .map(([k]) => (
                        <span
                          key={k}
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 4,
                            padding: '2px 9px',
                            borderRadius: 999,
                            background: '#eaf2ff',
                            color: '#0f52ba',
                            fontSize: 11.5,
                            fontWeight: 600,
                            textTransform: 'capitalize',
                          }}
                        >
                          {k === 'backups' ? <Database size={11} /> : <BarChart3 size={11} />}
                          {k}
                        </span>
                      ))}
                  </div>
                </div>
              </div>
            </div>

            <div className="sub-quota-grid">
              {[
                { label: 'Invoices (This Month)', used: subInfo.usage.invoices_this_month, max: subInfo.limits.max_invoices_per_month, icon: <FileText size={15} /> },
                { label: 'Team Users & Invites', used: subInfo.usage.users_effective, max: subInfo.limits.max_users, icon: <Users size={15} /> },
                { label: 'Customers', used: subInfo.usage.customers, max: subInfo.limits.max_customers, icon: <Building2 size={15} /> },
                { label: 'Products', used: subInfo.usage.products, max: subInfo.limits.max_products, icon: <Package size={15} /> },
                { label: 'Storage', used: `${subInfo.usage.storage_mb}`, max: subInfo.limits.max_storage_mb ? `${subInfo.limits.max_storage_mb} MB` : null, numUsed: subInfo.usage.storage_mb, numMax: subInfo.limits.max_storage_mb, icon: <HardDrive size={15} /> },
              ].map((m) => {
                const nUsed = 'numUsed' in m ? Number(m.numUsed || 0) : Number(m.used || 0);
                const nMax = 'numMax' in m ? (m.numMax ?? 0) : Number(m.max || 0);
                const pct = nMax > 0 ? Math.min(100, Math.round((nUsed / nMax) * 1000) / 10) : 0;
                const nearCap = nMax > 0 && nUsed >= nMax;
                return (
                  <div key={m.label} className="sub-quota-card">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ color: '#0f62fe', display: 'grid', placeItems: 'center' }}>{m.icon}</span>
                      <span style={{ fontSize: 12, color: '#52627a', fontWeight: 500 }}>{m.label}</span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginTop: 6 }}>
                      <span style={{ fontSize: 15.5, fontWeight: 800, color: nearCap ? '#b42318' : '#0c1e3e' }}>
                        {m.used} / {m.max ?? 'Unlimited'}
                      </span>
                      {nMax > 0 && (
                        <span style={{ fontSize: 12, fontWeight: 600, color: nearCap ? '#b42318' : '#64748b' }}>
                          {pct}%
                        </span>
                      )}
                    </div>
                    {nMax > 0 ? (
                      <div style={{ height: 6, borderRadius: 99, background: '#dbe6f6', overflow: 'hidden', marginTop: 8 }}>
                        <div style={{ width: `${Math.max(pct > 0 ? 3 : 0, pct)}%`, height: '100%', borderRadius: 99, background: nearCap ? '#dc2626' : 'linear-gradient(90deg, #0f62fe, #38bdf8)' }} />
                      </div>
                    ) : (
                      <div style={{ fontSize: 11, color: '#15803d', marginTop: 8, fontWeight: 600 }}>Unlimited on current plan</div>
                    )}
                  </div>
                );
              })}
            </div>

            <div style={{ marginTop: 14, fontSize: 12, color: '#64748b', display: 'flex', flexWrap: 'wrap', gap: 14 }}>
              <span>
                Billing Mode:{' '}
                {subInfo.billing?.gateway_configured ? 'Automated Online Billing' : 'Direct UPI / Manual Verification'}
              </span>
              {subInfo.dates.trial_ends_at && (
                <span>Trial Ends: <strong>{new Date(subInfo.dates.trial_ends_at).toLocaleDateString('en-IN')}</strong></span>
              )}
              {subInfo.dates.current_period_end && (
                <span>Renewal Date: <strong>{new Date(subInfo.dates.current_period_end).toLocaleDateString('en-IN')}</strong></span>
              )}
              {subInfo.upgrade_contact_email && <span>Support: {subInfo.upgrade_contact_email}</span>}
            </div>
          </div>

          {(subInfo.available_plans?.length ?? 0) > 0 && (
            <div ref={plansRef} className="card" style={{ marginTop: 22 }} data-testid="subscription-plans-compare">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 20 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                  <div className="sub-meta-icon" style={{ width: 42, height: 42, borderRadius: 12 }}>
                    <Layers size={20} />
                  </div>
                  <div>
                    <h2 style={{ margin: 0, fontSize: 18 }}>Available Plans — Monthly vs Annual</h2>
                    <div style={{ fontSize: 12.5, color: '#64748b', marginTop: 2 }}>
                      Switch between Monthly and Annual pricing and pay securely via GPay, PhonePe, Paytm, or any UPI app.
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <div className="sub-toggle-pill" role="group" aria-label="Billing cycle toggle">
                    <button
                      type="button"
                      className={`sub-toggle-btn ${planCycleView === 'MONTHLY' ? 'active' : ''}`}
                      onClick={() => setPlanCycleView('MONTHLY')}
                    >
                      Monthly
                    </button>
                    <button
                      type="button"
                      className={`sub-toggle-btn ${planCycleView === 'ANNUAL' ? 'active' : ''}`}
                      onClick={() => setPlanCycleView('ANNUAL')}
                    >
                      Annually
                    </button>
                  </div>
                  {maxAnnualSavings > 0 && (
                    <span className="badge badge-settlement" style={{ padding: '6px 12px', fontSize: 12 }}>
                      Save up to {maxAnnualSavings}%
                    </span>
                  )}
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(235px, 1fr))', gap: 16 }}>
                {subInfo.available_plans!.map((pl, idx) => {
                  const isCurrent = pl.code === subInfo.plan.code && (subInfo.billing_cycle || 'MONTHLY') === planCycleView;
                  const price = planCycleView === 'ANNUAL' ? Number(pl.price_inr_yearly || 0) : Number(pl.price_inr_monthly || 0);
                  const cycleLabel = planCycleView === 'ANNUAL' ? 'Annually' : 'Monthly';
                  return (
                    <div key={pl.id} className={`sub-plan-card ${isCurrent ? 'current' : ''}`}>
                      {isCurrent && (
                        <div className="sub-plan-current-pill">
                          <Check size={12} /> Current Plan
                        </div>
                      )}
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginTop: isCurrent ? 4 : 0 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
                          <span className="sub-meta-icon" style={{ width: 32, height: 32, borderRadius: 9 }}>
                            {planIconFor(idx)}
                          </span>
                          <strong style={{ fontSize: 15.5 }}>{pl.name}</strong>
                        </div>
                        {planCycleView === 'ANNUAL' && (pl.annual_savings_pct ?? 0) > 0 && (
                          <span className="badge badge-settlement" style={{ fontSize: 10.5 }}>Save {pl.annual_savings_pct}%</span>
                        )}
                      </div>

                      <div style={{ fontSize: 28, fontWeight: 800, margin: '12px 0 2px', color: '#0c1e3e' }}>
                        ₹ {price.toLocaleString('en-IN')}{' '}
                        <span style={{ fontSize: 13, fontWeight: 500, color: '#64748b' }}>
                          / {planCycleView === 'ANNUAL' ? 'year' : 'month'}
                        </span>
                      </div>
                      <div style={{ fontSize: 12, color: '#64748b' }}>
                        Alt: ₹ {Number(planCycleView === 'ANNUAL' ? pl.price_inr_monthly : pl.price_inr_yearly).toLocaleString('en-IN')}
                        {planCycleView === 'ANNUAL' ? '/mo' : '/yr'}
                      </div>

                      <ul className="sub-check-list">
                        <li><Check size={15} style={{ color: '#16a34a', flexShrink: 0 }} /> {pl.max_invoices_per_month ?? 'Unlimited'} invoices/month</li>
                        <li><Check size={15} style={{ color: '#16a34a', flexShrink: 0 }} /> {pl.max_users ?? 'Unlimited'} team users</li>
                        <li><Check size={15} style={{ color: '#16a34a', flexShrink: 0 }} /> {pl.max_customers ?? 'Unlimited'} customers</li>
                      </ul>

                      {isCurrent ? (
                        <button type="button" className="secondary" disabled style={{ width: '100%', margin: 0, justifyContent: 'center' }}>
                          Active ({cycleLabel})
                        </button>
                      ) : (
                        hasPermission('settings.manage') && (
                          <button
                            type="button"
                            className="primary"
                            style={{ width: '100%', margin: 0, justifyContent: 'center', padding: '10px 14px' }}
                            disabled={Boolean(subInfo.pending_request)}
                            onClick={() => void openPlanPaymentModal(pl)}
                          >
                            {subInfo.pending_request ? 'Awaiting Verification' : `Choose ${cycleLabel}`}
                          </button>
                        )
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {selectedPlan && (
            <div className="modal-backdrop">
              <form className="modal-card" onSubmit={submitPlanPayment}>
                <h2 style={{ marginTop: 0 }}>Confirm Plan &amp; Submit Payment</h2>
                <p className="muted-note" style={{ marginTop: 0 }}>
                  Selected: <strong>{selectedPlan.name}</strong> ({planCycleView === 'ANNUAL' ? 'Annually' : 'Monthly'}) —{' '}
                  <strong>
                    ₹ {Number(planCycleView === 'ANNUAL' ? selectedPlan.price_inr_yearly : selectedPlan.price_inr_monthly).toLocaleString('en-IN')}
                  </strong>
                  .
                </p>
                {upiLoading && (
                  <p className="muted-note" style={{ marginBottom: 12 }}>Generating UPI QR code &amp; payment links...</p>
                )}

                {!upiLoading && upiIntent?.configured && (
                  <div
                    style={{
                      background: '#f8fafc',
                      border: '1px solid #e2e8f0',
                      borderRadius: 10,
                      padding: 14,
                      marginBottom: 14,
                      textAlign: 'center',
                    }}
                  >
                    {upiIntent.qr_svg_data_url && (
                      <div
                        style={{
                          display: 'inline-block',
                          background: '#ffffff',
                          padding: 10,
                          borderRadius: 10,
                          border: '1px solid #cbd5e1',
                          marginBottom: 10,
                        }}
                      >
                        <img
                          src={upiIntent.qr_svg_data_url}
                          alt={`UPI QR code for ${upiIntent.plan_name}`}
                          style={{ width: 170, height: 170, display: 'block' }}
                        />
                      </div>
                    )}
                    <div style={{ fontSize: 13, color: '#0f172a', marginBottom: 6 }}>
                      Scan with <strong>GPay, PhonePe, Paytm</strong> or any UPI app to pay{' '}
                      <strong>₹ {Number(upiIntent.amount_inr).toLocaleString('en-IN')}</strong>
                    </div>
                    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, marginBottom: 12, fontSize: 12.5, color: '#334155' }}>
                      <span>UPI ID: <code>{upiIntent.upi_id}</code> ({upiIntent.upi_name})</span>
                      <button
                        type="button"
                        className="secondary"
                        style={{ width: 'auto', margin: 0, padding: '3px 8px', fontSize: 11.5 }}
                        onClick={() => {
                          void navigator.clipboard?.writeText(upiIntent.upi_id);
                          setCopiedUpi(true);
                          setTimeout(() => setCopiedUpi(false), 2000);
                        }}
                      >
                        {copiedUpi ? 'Copied!' : 'Copy'}
                      </button>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'center' }}>
                      {upiIntent.gpay_link && (
                        <a className="btn-secondary" href={upiIntent.gpay_link} style={{ textDecoration: 'none', fontSize: 12, padding: '6px 12px' }}>
                          Open GPay
                        </a>
                      )}
                      {upiIntent.phonepe_link && (
                        <a className="btn-secondary" href={upiIntent.phonepe_link} style={{ textDecoration: 'none', fontSize: 12, padding: '6px 12px' }}>
                          Open PhonePe
                        </a>
                      )}
                      {upiIntent.paytm_link && (
                        <a className="btn-secondary" href={upiIntent.paytm_link} style={{ textDecoration: 'none', fontSize: 12, padding: '6px 12px' }}>
                          Open Paytm
                        </a>
                      )}
                      {upiIntent.upi_link && (
                        <a className="btn-secondary" href={upiIntent.upi_link} style={{ textDecoration: 'none', fontSize: 12, padding: '6px 12px' }}>
                          Any UPI App
                        </a>
                      )}
                    </div>
                    <div style={{ fontSize: 11.5, color: '#64748b', marginTop: 8 }}>
                      After completing the payment, enter the 12-digit UTR / Transaction Reference below so your plan can be activated.
                    </div>
                  </div>
                )}

                {!upiLoading && (!upiIntent || !upiIntent.configured) && (
                  <div
                    style={{
                      background: '#f8fafc',
                      border: '1px solid #e2e8f0',
                      borderRadius: 8,
                      padding: '10px 12px',
                      fontSize: 12.5,
                      color: '#334155',
                      marginBottom: 12,
                    }}
                  >
                    Direct UPI ID is not configured yet by the platform administrator. You can still pay via UPI / Bank Transfer and submit your transaction/UTR reference below.
                    {subInfo.upgrade_contact_email ? ` Support: ${subInfo.upgrade_contact_email}` : ''}
                  </div>
                )}

                <label>
                  Payment Mode
                  <select value={paymentMode} onChange={(e) => setPaymentMode(e.target.value as typeof paymentMode)}>
                    <option value="UPI">UPI</option>
                    <option value="BANK_TRANSFER">Bank Transfer (NEFT / IMPS / RTGS)</option>
                    <option value="CHEQUE">Cheque</option>
                    <option value="OTHER">Other</option>
                  </select>
                </label>
                <label>
                  Transaction / UTR Reference *
                  <input
                    required
                    minLength={3}
                    value={paymentRef}
                    onChange={(e) => setPaymentRef(e.target.value)}
                    placeholder="e.g. 432109876543 / NEFT-2026-001"
                  />
                </label>
                <label>
                  Notes (Optional)
                  <input
                    value={paymentNotes}
                    onChange={(e) => setPaymentNotes(e.target.value)}
                    placeholder="Any additional payment details"
                  />
                </label>
                <div className="row-gap" style={{ marginTop: 12 }}>
                  <button type="submit" className="primary" disabled={submitting}>
                    {submitting ? 'Submitting...' : 'Submit Payment for Verification'}
                  </button>
                  <button type="button" className="secondary" onClick={() => setSelectedPlan(null)}>
                    Cancel
                  </button>
                </div>
              </form>
            </div>
          )}
        </>
      )}
    </Shell>
  );
}
