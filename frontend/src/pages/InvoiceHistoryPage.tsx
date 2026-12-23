import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Calendar, CheckCircle2, Clock, FileText, Search, X } from 'lucide-react';
import { api, openAuthBlob } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { Customer, FinancialYearOption } from '../types';

interface InvoicePaymentLink {
  payment_receipt_id: number;
  receipt_date: string;
  voucher_type: string;
  voucher_number: string;
  payment_mode: string;
  transaction_reference?: string | null;
  allocated_amount: string;
  receipt_amount: string;
}

interface InvoiceHistoryRow {
  id: number;
  customer_id: number | null;
  customer_name: string;
  number: string | null;
  financial_year: string | null;
  voucher_type: string | null;
  date: string;
  status: string;
  payment_category: 'PAID' | 'UNPAID' | 'PARTIAL' | 'CANCELLED' | 'DRAFT';
  is_paid: boolean;
  total: string | number;
  paid_amount: string | number;
  remaining_balance: string | number;
  allocated_payments?: InvoicePaymentLink[];
}

const fmt = (v: string | number) =>
  Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function InvoiceHistoryPage({ Shell }: { Shell: React.ComponentType<{ children: React.ReactNode }> }) {
  const nav = useNavigate();
  const { hasPermission } = useAuth();
  const [items, setItems] = useState<InvoiceHistoryRow[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [years, setYears] = useState<FinancialYearOption[]>([]);
  const [category, setCategory] = useState<'ALL' | 'PAID' | 'UNPAID' | 'PARTIAL' | 'DRAFT' | 'CANCELLED'>('ALL');
  const [customerId, setCustomerId] = useState<string>('');
  const [issueDate, setIssueDate] = useState<string>('');
  const [fy, setFy] = useState<string>('ALL');
  const [q, setQ] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(true);
  const [msg, setMsg] = useState<string>('');
  const [error, setError] = useState<string>('');
  const [cancelModalInv, setCancelModalInv] = useState<InvoiceHistoryRow | null>(null);
  const [cancelReason, setCancelReason] = useState<string>('');
  const [paymentsModalInv, setPaymentsModalInv] = useState<InvoiceHistoryRow | null>(null);

  useEffect(() => {
    api<Customer[]>('/api/customers?include_inactive=true').then(setCustomers).catch(() => {});
    api<FinancialYearOption[]>('/api/financial-years').then(setYears).catch(() => {});
  }, []);

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams();
      params.set('payment_status', category);
      if (customerId) params.set('customer_id', customerId);
      if (issueDate) params.set('issue_date', issueDate);
      if (fy && fy !== 'ALL') params.set('financial_year', fy);
      if (q.trim()) params.set('q', q.trim());
      const rows = await api<InvoiceHistoryRow[]>(`/api/invoices?${params.toString()}`);
      setItems(rows);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      void load();
    }, q ? 250 : 0);
    return () => clearTimeout(timer);
  }, [category, customerId, issueDate, fy, q]);

  const confirmCancelInv = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cancelModalInv || !cancelReason.trim()) return;
    setMsg('');
    setError('');
    try {
      await api(`/api/invoices/${cancelModalInv.id}/cancel`, {
        method: 'POST',
        body: JSON.stringify({ reason: cancelReason.trim() }),
      });
      setMsg(`Invoice ${cancelModalInv.number} cancelled and auditable reversal entry posted.`);
      setCancelModalInv(null);
      setCancelReason('');
      void load();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const issueDraftInv = async (x: InvoiceHistoryRow) => {
    setMsg('');
    setError('');
    try {
      const issued = await api<{ number: string }>(`/api/invoices/${x.id}/issue`, { method: 'POST' });
      setMsg(`Draft #${x.id} issued as ${issued.number}. Debit entry posted to customer ledger.`);
      void load();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const resetFilters = () => {
    setCategory('ALL');
    setCustomerId('');
    setIssueDate('');
    setFy('ALL');
    setQ('');
  };

  const totals = useMemo(() => {
    let totalAmount = 0;
    let totalPaid = 0;
    let totalRemaining = 0;
    let paidCount = 0;
    let unpaidCount = 0;
    for (const row of items) {
      if (row.payment_category === 'CANCELLED') continue;
      totalAmount += Number(row.total || 0);
      totalPaid += Number(row.paid_amount || 0);
      totalRemaining += Number(row.remaining_balance || 0);
      if (row.payment_category === 'PAID') paidCount += 1;
      if (row.payment_category === 'UNPAID' || row.payment_category === 'PARTIAL') unpaidCount += 1;
    }
    return { totalAmount, totalPaid, totalRemaining, paidCount, unpaidCount };
  }, [items]);

  const rowClass = (cat: InvoiceHistoryRow['payment_category']) => {
    if (cat === 'PAID') return 'inv-row-paid';
    if (cat === 'UNPAID' || cat === 'PARTIAL') return 'inv-row-unpaid';
    if (cat === 'CANCELLED') return 'inv-row-cancelled';
    return '';
  };

  const badgeFor = (x: InvoiceHistoryRow) => {
    if (x.payment_category === 'PAID') {
      return <span className="badge badge-paid">Paid</span>;
    }
    if (x.payment_category === 'PARTIAL') {
      return <span className="badge badge-unpaid">Partial (Unpaid Bal)</span>;
    }
    if (x.payment_category === 'UNPAID') {
      return <span className="badge badge-unpaid">Unpaid</span>;
    }
    if (x.payment_category === 'CANCELLED') {
      return <span className="badge badge-muted">Cancelled</span>;
    }
    return <span className="badge badge-muted">Draft</span>;
  };

  return (
    <Shell>
      <header>
        <div>
          <h1>Invoice history</h1>
          <p>Categorized view of paid and unpaid invoices — filter by status, party, or exact invoice date.</p>
        </div>
        {hasPermission('invoices.create') && (
          <button className="primary" onClick={() => nav('/invoices/new')}>+ Create Invoice</button>
        )}
      </header>

      {error && <div className="error" style={{ marginBottom: 12 }}>{error}</div>}
      {msg && <p className="notice">{msg}</p>}

      <div className="card">
        <div className="inv-cat-bar">
          <div className="inv-cat-tabs" role="tablist" aria-label="Invoice payment category">
            {[
              { id: 'ALL', label: 'All Invoices' },
              { id: 'PAID', label: 'Paid Invoices' },
              { id: 'UNPAID', label: 'Unpaid Invoices' },
              { id: 'PARTIAL', label: 'Partially Paid' },
              { id: 'DRAFT', label: 'Drafts' },
              { id: 'CANCELLED', label: 'Cancelled' },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                className={`inv-cat-tab ${category === t.id ? `inv-cat-active inv-cat-${t.id.toLowerCase()}` : ''}`}
                onClick={() => setCategory(t.id as typeof category)}
              >
                {t.id === 'PAID' && <CheckCircle2 size={14} />}
                {t.id === 'UNPAID' && <Clock size={14} />}
                {t.id === 'ALL' && <FileText size={14} />}
                {t.label}
              </button>
            ))}
          </div>

          <div className="inv-legend">
            <span className="inv-legend-item"><i className="inv-swatch inv-swatch-paid" /> Paid (Light Green)</span>
            <span className="inv-legend-item"><i className="inv-swatch inv-swatch-unpaid" /> Unpaid (Light Blue)</span>
          </div>
        </div>

        <div className="inv-filter-grid">
          <label>
            Search Invoice / Party
            <div className="inv-icon-input">
              <Search size={14} />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Invoice no., party name, voucher..."
              />
            </div>
          </label>

          <label>
            Specific Party
            <select value={customerId} onChange={(e) => setCustomerId(e.target.value)}>
              <option value="">All Parties</option>
              {customers.map((c) => (
                <option key={c.id} value={String(c.id)}>
                  {c.company_name}{c.area ? ` (${c.area})` : ''}{!c.active ? ' [Inactive]' : ''}
                </option>
              ))}
            </select>
          </label>

          <label>
            Specific Day
            <div className="inv-icon-input">
              <Calendar size={14} />
              <input
                type="date"
                value={issueDate}
                onChange={(e) => setIssueDate(e.target.value)}
              />
            </div>
          </label>

          <label>
            Financial Year
            <select value={fy} onChange={(e) => setFy(e.target.value)}>
              <option value="ALL">All Financial Years</option>
              {years.map((y) => (
                <option key={y.short} value={y.short}>{y.label}</option>
              ))}
            </select>
          </label>

          <div className="inv-clear-wrap">
            <button type="button" className="secondary" onClick={resetFilters}>
              <X size={14} /> Clear Filters
            </button>
          </div>
        </div>

        <div className="inv-summary-strip">
          <span>Showing <strong>{items.length}</strong> invoices ({totals.paidCount} paid, {totals.unpaidCount} unpaid)</span>
          <span>Billed: <strong>₹ {fmt(totals.totalAmount)}</strong></span>
          <span className="text-green">Collected: <strong>₹ {fmt(totals.totalPaid)}</strong></span>
          <span className="text-blue">Pending: <strong>₹ {fmt(totals.totalRemaining)}</strong></span>
        </div>

        {loading ? (
          <p className="muted-note">Loading invoices...</p>
        ) : items.length === 0 ? (
          <div className="empty-state" style={{ background: '#f8fafc', color: '#475569' }}>
            No invoices matched your selected category or filters.
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="inv-history-table">
              <thead>
                <tr>
                  <th>Invoice No.</th>
                  <th>Party / Customer</th>
                  <th>FY</th>
                  <th>Date</th>
                  <th>Payment Status</th>
                  <th className="num">Total</th>
                  <th className="num">Paid</th>
                  <th className="num">Remaining</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((x) => (
                  <tr key={x.id} className={rowClass(x.payment_category)}>
                    <td><strong>{x.number || 'Draft'}</strong></td>
                    <td>
                      <button
                        type="button"
                        className="link-btn"
                        onClick={() => x.customer_id && nav(`/party-ledger?customerId=${x.customer_id}`)}
                      >
                        {x.customer_name}
                      </button>
                    </td>
                    <td>{x.financial_year || '-'}</td>
                    <td>{x.date}</td>
                    <td>{badgeFor(x)}</td>
                    <td className="num">₹ {fmt(x.total)}</td>
                    <td className="num">₹ {fmt(x.paid_amount)}</td>
                    <td className="num"><strong>₹ {fmt(x.remaining_balance)}</strong></td>
                    <td>
                      <div className="row-gap">
                        <button className="secondary" onClick={() => openAuthBlob(`/api/invoices/${x.id}/pdf`)}>
                          Preview PDF
                        </button>
                        {(x.allocated_payments?.length ?? 0) > 0 && (
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => setPaymentsModalInv(x)}
                          >
                            Payments ({x.allocated_payments!.length})
                          </button>
                        )}
                        {x.status === 'draft' && hasPermission('invoices.create') && (
                          <>
                            <button className="secondary" onClick={() => nav(`/invoices/${x.id}/edit`)}>
                              Edit Draft
                            </button>
                            <button className="primary" style={{ width: 'auto', margin: 0, padding: '6px 10px' }} onClick={() => void issueDraftInv(x)}>
                              Issue
                            </button>
                          </>
                        )}
                        {x.status === 'issued' && hasPermission('invoices.create') && (
                          <button className="secondary" onClick={() => nav(`/invoices/${x.id}/edit`)}>
                            Edit
                          </button>
                        )}
                        {(x.payment_category === 'UNPAID' || x.payment_category === 'PARTIAL') && x.customer_id && hasPermission('payments.record') && (
                          <button className="secondary" onClick={() => nav(`/payments?customerId=${x.customer_id}`)}>
                            Record Payment
                          </button>
                        )}
                        {x.status === 'issued' && Number(x.paid_amount) === 0 && hasPermission('invoices.cancel') && (
                          <button
                            className="plain"
                            onClick={() => {
                              setCancelModalInv(x);
                              setCancelReason('');
                            }}
                          >
                            Cancel
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {paymentsModalInv && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: 680 }}>
            <h2 style={{ marginTop: 0 }}>Allocated Payments — {paymentsModalInv.number}</h2>
            <p className="muted-note" style={{ marginTop: 0 }}>
              Party: <strong>{paymentsModalInv.customer_name}</strong> · Total: ₹ {fmt(paymentsModalInv.total)} · Paid: ₹ {fmt(paymentsModalInv.paid_amount)} · Remaining: ₹ {fmt(paymentsModalInv.remaining_balance)}
            </p>
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Voucher</th>
                  <th>Mode / Ref</th>
                  <th className="num">Allocated (₹)</th>
                  <th className="num">Receipt Total</th>
                </tr>
              </thead>
              <tbody>
                {(paymentsModalInv.allocated_payments || []).map((pm) => (
                  <tr key={`${pm.payment_receipt_id}-${pm.voucher_number}`}>
                    <td>{pm.receipt_date}</td>
                    <td><strong>{pm.voucher_type}</strong> {pm.voucher_number}</td>
                    <td>
                      {pm.payment_mode}
                      {pm.transaction_reference ? <><br /><small>Ref: {pm.transaction_reference}</small></> : null}
                    </td>
                    <td className="num"><strong>₹ {fmt(pm.allocated_amount)}</strong></td>
                    <td className="num">₹ {fmt(pm.receipt_amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="row-gap" style={{ marginTop: 14 }}>
              <button type="button" className="secondary" onClick={() => setPaymentsModalInv(null)}>Close</button>
              {paymentsModalInv.customer_id && (
                <button
                  type="button"
                  className="primary"
                  style={{ width: 'auto', margin: 0 }}
                  onClick={() => {
                    const cid = paymentsModalInv.customer_id;
                    setPaymentsModalInv(null);
                    nav(`/party-ledger?customerId=${cid}`);
                  }}
                >
                  Open Party Ledger
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {cancelModalInv && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={confirmCancelInv}>
            <h2>Cancel Issued Invoice — {cancelModalInv.number}</h2>
            <p className="muted-note">
              Issued invoices are never deleted. Cancelling posts a linked credit reversal entry to{' '}
              <strong>{cancelModalInv.customer_name}</strong>&apos;s ledger while preserving historical snapshots.
            </p>
            <label>
              Cancellation Reason *
              <input
                required
                minLength={3}
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                placeholder="e.g. Duplicate order / quantity revised before dispatch"
              />
            </label>
            <div className="row-gap" style={{ marginTop: 12 }}>
              <button type="submit" className="primary">Confirm Cancellation</button>
              <button type="button" className="secondary" onClick={() => setCancelModalInv(null)}>Keep Invoice</button>
            </div>
          </form>
        </div>
      )}
    </Shell>
  );
}
