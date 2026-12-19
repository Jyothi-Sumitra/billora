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
  const [selectedIds, setSelectedIds] = useState<Record<number, boolean>>({});
  const [allocations, setAllocations] = useState<Record<number, string>>({});
  const [allocationMode, setAllocationMode] = useState<'EXPLICIT' | 'FIFO' | 'UNALLOCATED'>('EXPLICIT');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [saving, setSaving] = useState(false);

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
        setSelectedIds({});
        setAllocations({});
        setAllocationMode('EXPLICIT');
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
      const selMap: Record<number, boolean> = {};
      const existingInvs: OutstandingInvoice[] = [...posData.invoices];

      for (const a of detail.allocations || []) {
        const val = Number(a.allocated_amount);
        origMap[a.invoice_id] = val;
        allocMap[a.invoice_id] = val.toFixed(2);
        selMap[a.invoice_id] = true;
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
      setSelectedIds(selMap);
      setAllocations(allocMap);
      setAllocationMode('EXPLICIT');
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
    setSelectedIds({});
    setAmount('');
    setTxRef('');
    setNarration('');
    setAllocations({});
    setAllocationMode('EXPLICIT');
    setConfirmOpen(false);
    if (customerId) void loadCustomerPosition(customerId);
  };

  const getMaxAllocFor = (inv: OutstandingInvoice) =>
    Number((Number(inv.remaining_balance) + (editingOrigAllocs[inv.id] || 0)).toFixed(2));

  const selectedInvoiceList = invoices.filter((inv) => selectedIds[inv.id] && Number(allocations[inv.id] || 0) > 0);
  const totalAllocated = Number(
    Object.entries(allocations)
      .filter(([id, v]) => selectedIds[Number(id)] && Number(v) > 0)
      .reduce((acc, [, v]) => acc + Number(v || 0), 0)
      .toFixed(2),
  );
  const amtNum = Number(amount || 0);
  const unallocatedAmount = Number(Math.max(0, amtNum - totalAllocated).toFixed(2));

  const toggleInvoiceSelection = (inv: OutstandingInvoice, checked: boolean) => {
    setAllocationMode('EXPLICIT');
    if (!checked) {
      setSelectedIds((prev) => ({ ...prev, [inv.id]: false }));
      setAllocations((prev) => {
        const next = { ...prev };
        delete next[inv.id];
        return next;
      });
      return;
    }
    const maxForInv = getMaxAllocFor(inv);
    const otherAllocated = Object.entries(allocations)
      .filter(([id]) => Number(id) !== inv.id && selectedIds[Number(id)])
      .reduce((acc, [, v]) => acc + Number(v || 0), 0);
    const budget = amtNum > 0 ? Math.max(0, amtNum - otherAllocated) : maxForInv;
    const take = Number(Math.min(maxForInv, budget).toFixed(2));
    setSelectedIds((prev) => ({ ...prev, [inv.id]: true }));
    setAllocations((prev) => ({ ...prev, [inv.id]: take > 0 ? take.toFixed(2) : maxForInv.toFixed(2) }));
  };

  const selectAllEligible = () => {
    setAllocationMode('EXPLICIT');
    const nextSel: Record<number, boolean> = {};
    const nextAlloc: Record<number, string> = {};
    let budget = amtNum > 0 ? amtNum : Number.POSITIVE_INFINITY;
    for (const inv of invoices) {
      const rem = getMaxAllocFor(inv);
      if (rem <= 0) continue;
      if (amtNum > 0 && budget <= 0) break;
      const take = Number(Math.min(rem, budget).toFixed(2));
      if (take > 0) {
        nextSel[inv.id] = true;
        nextAlloc[inv.id] = take.toFixed(2);
        if (Number.isFinite(budget)) budget = Number((budget - take).toFixed(2));
      }
    }
    setSelectedIds(nextSel);
    setAllocations(nextAlloc);
  };

  const autoFillFifo = () => {
    let budget = Number(amount || 0);
    if (budget <= 0) return;
    setAllocationMode('FIFO');
    const nextSel: Record<number, boolean> = {};
    const next: Record<number, string> = {};
    for (const inv of invoices) {
      if (budget <= 0) break;
      const rem = getMaxAllocFor(inv);
      const take = Math.min(budget, rem);
      if (take > 0) {
        nextSel[inv.id] = true;
        next[inv.id] = take.toFixed(2);
        budget = Number((budget - take).toFixed(2));
      }
    }
    setSelectedIds(nextSel);
    setAllocations(next);
  };

  const payExactOutstanding = () => {
    const out = Number(outstandingBalance);
    if (out <= 0) return;
    setAmount(out.toFixed(2));
    setAllocationMode('EXPLICIT');
    const nextSel: Record<number, boolean> = {};
    const next: Record<number, string> = {};
    let budget = out;
    for (const inv of invoices) {
      if (budget <= 0) break;
      const take = Math.min(budget, Number(inv.remaining_balance));
      if (take > 0) {
        nextSel[inv.id] = true;
        next[inv.id] = take.toFixed(2);
        budget = Number((budget - take).toFixed(2));
      }
    }
    setSelectedIds(nextSel);
    setAllocations(next);
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setNotice('');
    setError('');
    if (!customerId) {
      setError('Please select a customer.');
      return;
    }
    if (amtNum <= 0) {
      setError('Amount received must be greater than zero.');
      return;
    }
    if (totalAllocated > amtNum + 0.001) {
      setError(`Total allocated (₹${totalAllocated.toFixed(2)}) cannot exceed amount received (₹${amtNum.toFixed(2)}).`);
      return;
    }
    setConfirmOpen(true);
  };

  const executeSavePayment = async () => {
    setSaving(true);
    setNotice('');
    setError('');
    try {
      const allocList = Object.entries(allocations)
        .filter(([invId, v]) => selectedIds[Number(invId)] && Number(v) > 0)
        .map(([invId, v]) => ({ invoice_id: Number(invId), amount: Number(v) }));
      const effMode = allocList.length > 0 ? allocationMode : (allocationMode === 'FIFO' ? 'FIFO' : 'EXPLICIT');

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
            allocations: allocList,
            allocation_mode: effMode,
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
            allocations: allocList,
            allocation_mode: effMode,
            idempotency_key: `pmt-${customerId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          }),
        });
        setNotice(`Payment recorded as ${res.voucher_type} / ${res.voucher_number} (${res.settlement_status}).`);
      }

      setConfirmOpen(false);
      setAmount('');
      setTxRef('');
      setNarration('');
      setSelectedIds({});
      setAllocations({});
      setAllocationMode('EXPLICIT');
      await loadCustomerPosition(customerId);
      await loadPayments(customerId);
    } catch (e) {
      setError((e as Error).message);
      setConfirmOpen(false);
    } finally {
      setSaving(false);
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
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <h2 style={{ margin: 0 }}>Invoice-Wise Allocation</h2>
            <div className="row-gap">
              <button type="button" className="secondary" onClick={selectAllEligible} disabled={invoices.length === 0}>
                Select All Eligible
              </button>
              <button type="button" className="secondary" onClick={autoFillFifo} disabled={invoices.length === 0 || !amount}>
                Auto-allocate FIFO
              </button>
            </div>
          </div>

          <div className="inv-summary-strip" style={{ marginTop: 12 }}>
            <span>Selected: <strong>{selectedInvoiceList.length}</strong> invoice(s)</span>
            <span>Amount Received: <strong>₹ {amtNum.toFixed(2)}</strong></span>
            <span>Total Allocated: <strong>₹ {totalAllocated.toFixed(2)}</strong></span>
            <span className={unallocatedAmount > 0 ? 'text-blue' : 'text-green'}>
              Unallocated: <strong>₹ {unallocatedAmount.toFixed(2)}</strong>
            </span>
          </div>

          {invoices.length === 0 ? (
            <p>No unpaid issued invoices for this customer. Any receipt will be recorded against opening balance or as customer advance.</p>
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 34 }} />
                    <th>Invoice &amp; Date</th>
                    <th className="num">Total</th>
                    <th className="num">Paid</th>
                    <th className="num">Remaining</th>
                    <th style={{ width: 120 }}>Allocate (₹)</th>
                  </tr>
                </thead>
                <tbody>
                  {invoices.map((inv) => {
                    const maxAlloc = getMaxAllocFor(inv);
                    const isChecked = Boolean(selectedIds[inv.id]);
                    return (
                      <tr key={inv.id} className={isChecked ? 'ledger-allocated-credit-row' : undefined}>
                        <td>
                          <input
                            type="checkbox"
                            style={{ width: 16, height: 16, margin: 0 }}
                            aria-label={`Select invoice ${inv.number}`}
                            checked={isChecked}
                            disabled={maxAlloc <= 0}
                            onChange={(e) => toggleInvoiceSelection(inv, e.target.checked)}
                          />
                        </td>
                        <td>
                          <strong>{inv.number}</strong>
                          <br /><small>{inv.issue_date} · {inv.voucher_type}</small>
                        </td>
                        <td className="num">{inv.grand_total}</td>
                        <td className="num">{inv.paid_amount}</td>
                        <td className="num"><strong>{maxAlloc.toFixed(2)}</strong></td>
                        <td>
                          <input
                            type="number"
                            min="0"
                            max={maxAlloc}
                            step="0.01"
                            style={{ margin: 0, padding: 6 }}
                            value={allocations[inv.id] || ''}
                            onChange={(e) => {
                              const v = e.target.value;
                              setAllocationMode('EXPLICIT');
                              setAllocations({ ...allocations, [inv.id]: v });
                              setSelectedIds((prev) => ({ ...prev, [inv.id]: Number(v) > 0 }));
                            }}
                            placeholder="0.00"
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <small className="muted-note" style={{ display: 'block', marginTop: 10 }}>
            Check specific invoices to allocate explicitly. Any unallocated portion stays as customer advance/credit and is never assigned to unrelated invoices.
          </small>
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

      {confirmOpen && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h2 style={{ marginTop: 0 }}>{editingPaymentId ? 'Confirm Payment Update' : 'Confirm Payment & Allocation'}</h2>
            <ul className="clean-list" style={{ marginTop: 0 }}>
              <li><strong>Customer</strong><span>{customers.find((c) => String(c.id) === customerId)?.company_name || '-'}</span></li>
              <li><strong>Amount Received</strong><span>₹ {amtNum.toFixed(2)}</span></li>
              <li><strong>Payment Mode</strong><span>{paymentMode} ({accountName})</span></li>
              <li><strong>Reference</strong><span>{txRef || '-'}</span></li>
              <li><strong>Total Allocated</strong><span>₹ {totalAllocated.toFixed(2)}</span></li>
              <li><strong>Unallocated Amount</strong><span>₹ {unallocatedAmount.toFixed(2)}</span></li>
            </ul>
            {selectedInvoiceList.length > 0 ? (
              <div style={{ marginTop: 10 }}>
                <strong style={{ fontSize: 13 }}>Selected Invoice Allocations:</strong>
                <ul className="clean-list" style={{ marginTop: 4 }}>
                  {selectedInvoiceList.map((inv) => (
                    <li key={`conf-${inv.id}`}>
                      <span>{inv.number}</span>
                      <strong>₹ {Number(allocations[inv.id] || 0).toFixed(2)}</strong>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="muted-note" style={{ marginTop: 10 }}>
                No invoices selected — the entire ₹ {amtNum.toFixed(2)} will remain unallocated as customer credit/advance.
              </p>
            )}
            <div className="row-gap" style={{ marginTop: 14 }}>
              <button type="button" className="primary" disabled={saving} onClick={() => void executeSavePayment()}>
                {saving ? 'Saving...' : editingPaymentId ? 'Confirm & Update Payment' : 'Confirm & Save Payment'}
              </button>
              <button type="button" className="secondary" disabled={saving} onClick={() => setConfirmOpen(false)}>
                Back to Edit
              </button>
            </div>
          </div>
        </div>
      )}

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
