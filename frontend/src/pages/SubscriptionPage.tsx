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

export function SubscriptionPage({ Shell }: { Shell: React.FC<{ children: React.ReactNode }> }) {
  const { hasPermission } = useAuth();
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
      {notice && <p className="notice">{notice}</p>}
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

            {subInfo.pending_request && (
              <div
                style={{
                  background: '#eff6ff',
                  border: '1px solid #bfdbfe',
                  borderRadius: 10,
                  padding: '12px 14px',
                  marginBottom: 14,
                  color: '#1e3a8a',
                  fontSize: 13,
                }}
              >
                <strong>Pending Payment Verification:</strong> You selected{' '}
                <strong>{subInfo.pending_request.plan_name}</strong> ({subInfo.pending_request.billing_cycle === 'ANNUAL' ? 'Annually' : 'Monthly'}) —{' '}
                ₹ {Number(subInfo.pending_request.amount_inr).toLocaleString('en-IN')} via {subInfo.pending_request.payment_mode} (Ref:{' '}
                <code>{subInfo.pending_request.payment_reference}</code>). Your plan will be activated once payment is verified.
              </div>
            )}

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
                        hasPermission('settings.manage') && (
                          <button
                            type="button"
                            className="primary"
                            style={{ width: 'auto', margin: 0, fontSize: 12.5, padding: '7px 12px' }}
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
