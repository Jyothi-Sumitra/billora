import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { Customer, OutstandingInvoice, PaymentReceipt } from '../types';

export function PaymentsPage({ Shell }: { Shell: React.FC<{ children: React.ReactNode }> }) {
  const { hasPermission } = useAuth();
  const canRecord = hasPermission('payments.record');
  const canReverse = hasPermission('payments.reverse');
  const [searchParams] = useSearchParams();
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customerId, setCustomerId] = useState(searchParams.get('customerId') || searchParams.get('customer_id') || '');

  const [outstandingBalance, setOutstandingBalance] = useState('0.00');
  const [outstandingDisplay, setOutstandingDisplay] = useState('0.00');
  const [invoices, setInvoices] = useState<OutstandingInvoice[]>([]);
  const [allocations, setAllocations] = useState<Record<number, string>>({});

  const [editingPaymentId, setEditingPaymentId] = useState<number | null>(null);
  const [editingOrigAllocs, setEditingOrigAllocs] = useState<Record<number, number>>({});
  const [receiptDate, setReceiptDate] = useState(new Date().toISOString().slice(0, 10));
  const [amount, setAmount] = useState('');
  const [paymentMode, setPaymentMode] = useState<'BANK_TRANSFER' | 'CASH' | 'UPI' | 'CHEQUE' | 'OTHER'>('BANK_TRANSFER');
  const [accountName, setAccountName] = useState('Bank Account');
  const [txRef, setTxRef] = useState('');
  const [narration, setNarration] = useState('');

  const [preview, setPreview] = useState<any>(null);
  const [payments, setPayments] = useState<PaymentReceipt[]>([]);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [reverseModalPmt, setReverseModalPmt] = useState<PaymentReceipt | null>(null);
  const [reverseReason, setReverseReason] = useState('');

  const loadCustomerPosition = async (cid: string) => {
    if (!cid) return;
    try {
      const data = await api(`/api/customers/${cid}/outstanding-invoices`);
      setOutstandingBalance(data.outstanding_balance);
      setOutstandingDisplay(data.outstanding_balance_display);
      setInvoices(data.invoices);
      if (!editingPaymentId) {
        setAllocations({});
      }
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const loadPayments = async (cid?: string) => {
    const q = cid ? `?customer_id=${cid}` : '';
    const list = await api<PaymentReceipt[]>(`/api/payments${q}`);
    setPayments(list);
  };

  useEffect(() => {
    api<Customer[]>('/api/customers').then((list) => {
      setCustomers(list);
      if (!customerId && list.length > 0) {
        setCustomerId(String(list[0].id));
      }
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (customerId) {
      void loadCustomerPosition(customerId);
      void loadPayments(customerId);
    } else {
      void loadPayments();
    }
  }, [customerId]);

  useEffect(() => {
    if (editingPaymentId) return;
    if (paymentMode === 'CASH' && accountName === 'Bank Account') {
      setAccountName('Cash in Hand');
    } else if (paymentMode !== 'CASH' && accountName === 'Cash in Hand') {
      setAccountName('Bank Account');
    }
  }, [paymentMode, editingPaymentId]);

  useEffect(() => {
    const num = Number(amount);
    if (!customerId || !num || num <= 0 || editingPaymentId) {
      setPreview(null);
      return;
    }
    const primaryInvId = Object.entries(allocations).find(([, v]) => Number(v) > 0)?.[0];
    const timer = setTimeout(() => {
      api('/api/payments/preview', {
        method: 'POST',
        body: JSON.stringify({
          customer_id: Number(customerId),
          receipt_date: receiptDate,
          amount: num,
          payment_mode: paymentMode,
          primary_invoice_id: primaryInvId ? Number(primaryInvId) : null,
        }),
      })
        .then(setPreview)
        .catch(() => setPreview(null));
    }, 180);
    return () => clearTimeout(timer);
  }, [customerId, amount, paymentMode, receiptDate, allocations, editingPaymentId]);

  const startEdit = async (p: PaymentReceipt) => {
    setNotice('');
    setError('');
    try {
      const detail = await api<PaymentReceipt>(`/api/payments/${p.id}`);
      const posData = await api(`/api/customers/${detail.customer_id}/outstanding-invoices`);
      const origMap: Record<number, number> = {};
      const allocMap: Record<number, string> = {};
      const existingInvs: OutstandingInvoice[] = [...posData.invoices];

      for (const a of detail.allocations || []) {
        const val = Number(a.allocated_amount);
        origMap[a.invoice_id] = val;
        allocMap[a.invoice_id] = val.toFixed(2);
        if (!existingInvs.some((inv) => inv.id === a.invoice_id)) {
          existingInvs.push({
            id: a.invoice_id,
            number: a.invoice_number || `#${a.invoice_id}`,
            issue_date: detail.receipt_date,
            financial_year: detail.financial_year,
            voucher_type: detail.voucher_type,
            grand_total: val.toFixed(2),
            paid_amount: '0.00',
            remaining_balance: '0.00',
          });
        }
      }

      setCustomerId(String(detail.customer_id));
      setOutstandingBalance(posData.outstanding_balance);
      setOutstandingDisplay(posData.outstanding_balance_display);
      setInvoices(existingInvs);
      setEditingPaymentId(detail.id);
      setEditingOrigAllocs(origMap);
      setAllocations(allocMap);
      setReceiptDate(detail.receipt_date);
      setAmount(detail.amount);
      setPaymentMode(detail.payment_mode);
      setAccountName(detail.account_name);
      setTxRef(detail.transaction_reference || '');
      setNarration(detail.narration || '');
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const cancelEdit = () => {
    setEditingPaymentId(null);
    setEditingOrigAllocs({});
    setAmount('');
    setTxRef('');
    setNarration('');
    setAllocations({});
    if (customerId) void loadCustomerPosition(customerId);
  };

  const autoFillFifo = () => {
    let budget = Number(amount || 0);
    if (budget <= 0) return;
    const next: Record<number, string> = {};
    for (const inv of invoices) {
      if (budget <= 0) break;
      const rem = Number(inv.remaining_balance) + (editingOrigAllocs[inv.id] || 0);
      const take = Math.min(budget, rem);
      if (take > 0) {
        next[inv.id] = take.toFixed(2);
        budget = Number((budget - take).toFixed(2));
      }
    }
    setAllocations(next);
  };

  const payExactOutstanding = () => {
    const out = Number(outstandingBalance);
    if (out <= 0) return;
    setAmount(out.toFixed(2));
    const next: Record<number, string> = {};
    let budget = out;
    for (const inv of invoices) {
      if (budget <= 0) break;
      const take = Math.min(budget, Number(inv.remaining_balance));
      if (take > 0) {
        next[inv.id] = take.toFixed(2);
        budget = Number((budget - take).toFixed(2));
      }
    }
    setAllocations(next);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice('');
    setError('');
    try {
      const allocList = Object.entries(allocations)
        .filter(([, v]) => Number(v) > 0)
        .map(([invId, v]) => ({ invoice_id: Number(invId), amount: Number(v) }));

      if (editingPaymentId) {
        const res = await api<PaymentReceipt>(`/api/payments/${editingPaymentId}`, {
          method: 'PUT',
          body: JSON.stringify({
            receipt_date: receiptDate,
            amount: Number(amount),
            payment_mode: paymentMode,
            account_name: accountName,
            transaction_reference: txRef || null,
            narration: narration || null,
            allocations: allocList.length > 0 ? allocList : null,
          }),
        });
        setNotice(`Payment updated in place (${res.voucher_type} / ${res.voucher_number} · ₹${res.amount}). Party Ledger refreshed.`);
        setEditingPaymentId(null);
        setEditingOrigAllocs({});
      } else {
        const res = await api<PaymentReceipt>('/api/payments', {
          method: 'POST',
          body: JSON.stringify({
            customer_id: Number(customerId),
            receipt_date: receiptDate,
            amount: Number(amount),
            payment_mode: paymentMode,
            account_name: accountName,
            transaction_reference: txRef || null,
            narration: narration || null,
            allocations: allocList.length > 0 ? allocList : null,
            idempotency_key: `pmt-${customerId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          }),
        });
        setNotice(`Payment recorded as ${res.voucher_type} / ${res.voucher_number} (${res.settlement_status}).`);
      }

      setAmount('');
      setTxRef('');
      setNarration('');
      setAllocations({});
      await loadCustomerPosition(customerId);
      await loadPayments(customerId);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const confirmReverse = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reverseModalPmt || !reverseReason.trim()) return;
    setNotice('');
    setError('');
    try {
      await api(`/api/payments/${reverseModalPmt.id}/reverse`, {
        method: 'POST',
        body: JSON.stringify({ reason: reverseReason.trim() }),
      });
      setNotice(`Payment ${reverseModalPmt.voucher_type}/${reverseModalPmt.voucher_number} reversed via auditable adjustment.`);
      setReverseModalPmt(null);
      setReverseReason('');
      await loadCustomerPosition(customerId);
      await loadPayments(customerId);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <Shell>
      <header>
        <div>
          <h1>Manual Payment Entry & Allocation</h1>
          <p>Verify receipts manually, edit recorded credits directly, and classify final settlements as BR or CR.</p>
        </div>
      </header>

      <div className="grid">
        {canRecord ? (
          <form className="card" onSubmit={submit}>
          <h2>{editingPaymentId ? 'Edit Recorded Credit / Payment' : 'Record Verified Receipt'}</h2>
          {error && <div className="error">{error}</div>}
          {notice && <p className="notice">{notice}</p>}

          <label>
            Customer
            <select required disabled={!!editingPaymentId} value={customerId} onChange={(e) => setCustomerId(e.target.value)}>
              <option value="">Select customer</option>
              {customers.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.company_name}{c.area ? ` · ${c.area}` : ''}{!c.active ? ' [Inactive]' : ''}
                </option>
              ))}
            </select>
          </label>

          <div className="summary-pill">
            <span>Customer Outstanding Position:</span>
            <strong>₹ {outstandingDisplay}</strong>
            {!editingPaymentId && Number(outstandingBalance) > 0 && (
              <button type="button" className="link-btn" onClick={payExactOutstanding}>
                Fill Exact Settlement
              </button>
            )}
          </div>

          <div className="item">
            <label>
              Receipt Date
              <input required type="date" value={receiptDate} onChange={(e) => setReceiptDate(e.target.value)} />
            </label>
            <label>
              Amount Received (₹)
              <input required type="number" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </label>
          </div>

          <div className="item">
            <label>
              Payment Mode
              <select value={paymentMode} onChange={(e) => setPaymentMode(e.target.value as any)}>
                <option value="BANK_TRANSFER">Bank Transfer (NEFT / RTGS / IMPS)</option>
                <option value="UPI">UPI</option>
                <option value="CHEQUE">Cheque</option>
                <option value="CASH">Cash</option>
                <option value="OTHER">Other</option>
              </select>
            </label>
            <label>
              Bank / Cash Account
              <input required value={accountName} onChange={(e) => setAccountName(e.target.value)} />
            </label>
          </div>

          <label>
            Transaction Reference (UTR / Cheque No. / UPI Ref)
            <input value={txRef} onChange={(e) => setTxRef(e.target.value)} placeholder="Optional bank / cheque reference" />
          </label>

          <label>
            Narration
            <input value={narration} onChange={(e) => setNarration(e.target.value)} placeholder="e.g. Payment received against invoice" />
          </label>

          {preview && (
            <div className={`classification-preview ${preview.classification === 'FULL_SETTLEMENT' ? 'preview-settled' : 'preview-info'}`}>
              <strong>Predicted Classification: {preview.voucher_type}</strong>
              <div>{preview.message}</div>
            </div>
          )}

          <div className="actions row-gap">
            <button className="primary">{editingPaymentId ? 'Update Payment & Ledger' : 'Save Verified Payment'}</button>
            {editingPaymentId && (
              <button type="button" className="secondary" onClick={cancelEdit}>
                Cancel Edit
              </button>
            )}
          </div>
        </form>
        ) : (
          <div className="card">
            <h2>Read-Only Payments View</h2>
            <p className="muted-note">You can review recorded receipts and vouchers here. Recording or modifying payments is disabled for this session.</p>
          </div>
        )}

        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h2 style={{ marginTop: 0 }}>Invoice-Wise Allocation</h2>
            <button type="button" className="secondary" onClick={autoFillFifo} disabled={invoices.length === 0 || !amount}>
              Auto-allocate FIFO
            </button>
          </div>
          {invoices.length === 0 ? (
            <p>No unpaid issued invoices for this customer. Any receipt will be recorded against opening balance or as customer advance.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Invoice</th>
                  <th>Date</th>
                  <th className="num">Total</th>
                  <th className="num">Max Alloc</th>
                  <th style={{ width: 120 }}>Allocate (₹)</th>
                </tr>
              </thead>
              <tbody>
                {invoices.map((inv) => {
                  const maxAlloc = (Number(inv.remaining_balance) + (editingOrigAllocs[inv.id] || 0)).toFixed(2);
                  return (
                    <tr key={inv.id}>
                      <td>
                        <strong>{inv.number}</strong>
                        <br /><small>{inv.voucher_type} · FY {inv.financial_year}</small>
                      </td>
                      <td>{inv.issue_date}</td>
                      <td className="num">{inv.grand_total}</td>
                      <td className="num"><strong>{maxAlloc}</strong></td>
                      <td>
                        <input
                          type="number"
                          min="0"
                          max={maxAlloc}
                          step="0.01"
                          style={{ margin: 0, padding: 6 }}
                          value={allocations[inv.id] || ''}
                          onChange={(e) => setAllocations({ ...allocations, [inv.id]: e.target.value })}
                          placeholder="0.00"
                        />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="card" style={{ marginTop: 18 }}>
        <h2 style={{ marginTop: 0 }}>Recorded Payments</h2>
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Voucher</th>
              <th>Customer</th>
              <th>Mode / Account</th>
              <th>Status</th>
              <th className="num">Amount (₹)</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {payments.map((p) => (
              <tr key={p.id}>
                <td>{p.receipt_date}</td>
                <td>
                  <span className={`badge ${p.voucher_type === 'BR' || p.voucher_type === 'CR' ? 'badge-settlement' : 'badge-partial'}`}>
                    {p.voucher_type}
                  </span>{' '}
                  {p.voucher_number}
                </td>
                <td>{p.customer_name}</td>
                <td>
                  {p.payment_mode} · {p.account_name}
                  {p.transaction_reference && <><br /><small>Ref: {p.transaction_reference}</small></>}
                </td>
                <td>{p.status}{p.settlement_status ? ` (${p.settlement_status})` : ''}</td>
                <td className="num">₹ {p.amount}</td>
                <td>
                  {p.status === 'RECORDED' && canReverse && (
                    <div className="row-gap">
                      <button className="link-btn" onClick={() => startEdit(p)}>Edit</button>
                      <button
                        className="plain"
                        onClick={() => {
                          setReverseModalPmt(p);
                          setReverseReason('');
                        }}
                      >
                        Reverse
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {reverseModalPmt && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={confirmReverse}>
            <h2>Reverse Payment — {reverseModalPmt.voucher_type}/{reverseModalPmt.voucher_number}</h2>
            <p className="muted-note">
              Payments are never deleted. Reversing <strong>₹ {reverseModalPmt.amount}</strong> restores invoice outstanding balances and records an auditable debit adjustment.
            </p>
            <label>
              Reversal Reason *
              <input
                required
                minLength={3}
                value={reverseReason}
                onChange={(e) => setReverseReason(e.target.value)}
                placeholder="e.g. Cheque bounced / bank entry returned"
              />
            </label>
            <div className="row-gap" style={{ marginTop: 12 }}>
              <button type="submit" className="primary">Confirm Reversal</button>
              <button type="button" className="secondary" onClick={() => setReverseModalPmt(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}
    </Shell>
  );
}
