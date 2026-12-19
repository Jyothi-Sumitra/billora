import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Download, FileSpreadsheet, FileText, Printer, RefreshCw, PlusCircle, Scale, Receipt } from 'lucide-react';
import { api, openAuthBlob } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { Customer, CustomerLedgerResponse, FinancialYearOption, PaymentReceipt } from '../types';

export function CustomerAccountsPage({
  Shell,
  defaultTab = 'ledger',
}: {
  Shell: React.FC<{ children: React.ReactNode }>;
  defaultTab?: 'ledger' | 'outstanding';
}) {
  const navigate = useNavigate();
  const { hasPermission } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const [tab, setTab] = useState<'ledger' | 'outstanding'>(defaultTab);
  useEffect(() => {
    setTab(defaultTab);
  }, [defaultTab]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [areas, setAreas] = useState<string[]>([]);
  const [fys, setFys] = useState<FinancialYearOption[]>([]);

  const currentFyBounds = () => {
    const now = new Date();
    const startYear = now.getMonth() + 1 >= 4 ? now.getFullYear() : now.getFullYear() - 1;
    const short = `${String(startYear % 100).padStart(2, '0')}-${String((startYear + 1) % 100).padStart(2, '0')}`;
    return { short, start: `${startYear}-04-01`, end: `${startYear + 1}-03-31` };
  };
  const initFy = currentFyBounds();

  const [area, setArea] = useState('ALL');
  const [customerSearch, setCustomerSearch] = useState('');
  const [customerId, setCustomerId] = useState<string>(searchParams.get('customerId') || searchParams.get('customer_id') || '');
  const [fyMode, setFyMode] = useState<string>(searchParams.get('fy') || initFy.short);
  const [fromDate, setFromDate] = useState<string>(initFy.start);
  const [toDate, setToDate] = useState<string>(initFy.end);
  const [voucherType, setVoucherType] = useState<string>('ALL');
  const [txType, setTxType] = useState<string>('ALL');
  const [page, setPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(50);

  const [ledger, setLedger] = useState<CustomerLedgerResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // Opening balance / Adjustment modals
  const [showObModal, setShowObModal] = useState(false);
  const [obForm, setObForm] = useState({ amount: '', balance_type: 'DR', effective_date: new Date().toISOString().slice(0, 10), narration: 'Opening Balance' });
  const [showAdjModal, setShowAdjModal] = useState(false);
  const [adjForm, setAdjForm] = useState({
    adjustment_date: new Date().toISOString().slice(0, 10),
    adjustment_type: 'MANUAL_ADJUSTMENT',
    direction: 'DR',
    amount: '',
    reason: '',
  });
  const [modalMsg, setModalMsg] = useState('');

  // Linked Receipt Modal & Edit Credit Modal
  const [receiptModal, setReceiptModal] = useState<PaymentReceipt | null>(null);
  const [editPayModal, setEditPayModal] = useState<{
    id: number;
    receipt_date: string;
    amount: string;
    payment_mode: 'CASH' | 'BANK_TRANSFER' | 'UPI' | 'CHEQUE' | 'OTHER';
    account_name: string;
    transaction_reference: string;
    narration: string;
  } | null>(null);

  // Outstanding Balances Report
  const [outstandingReport, setOutstandingReport] = useState<any>(null);

  useEffect(() => {
    Promise.all([
      api<string[]>('/api/customers/areas').catch(() => [] as string[]),
      api<Customer[]>('/api/customers').catch(() => [] as Customer[]),
      api<FinancialYearOption[]>('/api/financial-years').catch(() => [] as FinancialYearOption[]),
    ]).then(([areaList, custList, fyList]) => {
      setAreas(areaList);
      setCustomers(custList);
      if (!customerId && custList.length > 0) {
        setCustomerId(String(custList[0].id));
      }
      setFys(fyList);
    });
  }, []);

  const filteredCustomers = useMemo(() => {
    return customers.filter((c) => {
      const areaOk = area === 'ALL' || (c.area || '') === area;
      const q = customerSearch.trim().toLowerCase();
      const qOk = !q || c.company_name.toLowerCase().includes(q) || (c.area || '').toLowerCase().includes(q);
      return areaOk && qOk;
    });
  }, [customers, area, customerSearch]);

  useEffect(() => {
    if (filteredCustomers.length > 0 && !filteredCustomers.some((c) => String(c.id) === customerId)) {
      setCustomerId(String(filteredCustomers[0].id));
    }
  }, [filteredCustomers]);

  const buildQuery = (overridePage?: number) => {
    const params = new URLSearchParams();
    if (fyMode !== 'ALL' && fyMode !== 'CUSTOM') params.set('financial_year', fyMode);
    if (fromDate) params.set('from_date', fromDate);
    if (toDate) params.set('to_date', toDate);
    if (voucherType && voucherType !== 'ALL') params.set('voucher_type', voucherType);
    if (txType && txType !== 'ALL') params.set('transaction_type', txType);
    params.set('page', String(overridePage ?? page));
    params.set('page_size', String(pageSize));
    return params.toString();
  };

  const loadLedger = async (overridePage?: number) => {
    if (!customerId) return;
    setLoading(true);
    setError('');
    try {
      const data = await api<CustomerLedgerResponse>(`/api/customers/${customerId}/ledger?${buildQuery(overridePage)}`);
      setLedger(data);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const loadOutstanding = async () => {
    setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams();
      if (area !== 'ALL') params.set('area', area);
      if (fyMode !== 'ALL' && fyMode !== 'CUSTOM') params.set('financial_year', fyMode);
      if (fromDate) params.set('from_date', fromDate);
      if (toDate) params.set('to_date', toDate);
      const data = await api(`/api/reports/outstanding?${params.toString()}`);
      setOutstandingReport(data);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (tab === 'ledger' && customerId) {
      setPage(1);
      void loadLedger(1);
    } else if (tab === 'outstanding') {
      void loadOutstanding();
    }
  }, [customerId, tab, fyMode, fromDate, toDate, voucherType, txType, pageSize, area]);

  const handleFyChange = (val: string) => {
    setFyMode(val);
    if (val === 'ALL') {
      setFromDate('');
      setToDate('');
    } else if (val !== 'CUSTOM') {
      const match = fys.find((x) => x.short === val);
      if (match) {
        setFromDate(match.start_date);
        setToDate(match.end_date);
      }
    }
  };

  const submitOpeningBalance = async (e: React.FormEvent) => {
    e.preventDefault();
    setModalMsg('');
    try {
      await api(`/api/customers/${customerId}/opening-balance`, {
        method: 'POST',
        body: JSON.stringify({
          amount: Number(obForm.amount),
          balance_type: obForm.balance_type,
          effective_date: obForm.effective_date,
          narration: obForm.narration,
        }),
      });
      setShowObModal(false);
      setObForm({ ...obForm, amount: '' });
      void loadLedger(1);
    } catch (e) {
      setModalMsg((e as Error).message);
    }
  };

  const submitAdjustment = async (e: React.FormEvent) => {
    e.preventDefault();
    setModalMsg('');
    try {
      const amt = Number(adjForm.amount);
      await api(`/api/customers/${customerId}/adjustments`, {
        method: 'POST',
        body: JSON.stringify({
          adjustment_date: adjForm.adjustment_date,
          adjustment_type: adjForm.adjustment_type,
          debit_amount: adjForm.direction === 'DR' ? amt : 0,
          credit_amount: adjForm.direction === 'CR' ? amt : 0,
          reason: adjForm.reason,
        }),
      });
      setShowAdjModal(false);
      setAdjForm({ ...adjForm, amount: '', reason: '' });
      void loadLedger(1);
    } catch (e) {
      setModalMsg((e as Error).message);
    }
  };

  const openReceipt = async (paymentId: number) => {
    try {
      const detail = await api<PaymentReceipt>(`/api/payments/${paymentId}`);
      setReceiptModal(detail);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const openEditPayment = async (paymentId: number) => {
    setModalMsg('');
    try {
      const detail = await api<PaymentReceipt>(`/api/payments/${paymentId}`);
      if (detail.status === 'REVERSED') {
        setError('Reversed payments cannot be edited.');
        return;
      }
      setReceiptModal(null);
      setEditPayModal({
        id: detail.id,
        receipt_date: detail.receipt_date,
        amount: detail.amount,
        payment_mode: detail.payment_mode,
        account_name: detail.account_name,
        transaction_reference: detail.transaction_reference || '',
        narration: detail.narration || '',
      });
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const submitEditPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editPayModal) return;
    setModalMsg('');
    try {
      await api(`/api/payments/${editPayModal.id}`, {
        method: 'PUT',
        body: JSON.stringify({
          receipt_date: editPayModal.receipt_date,
          amount: Number(editPayModal.amount),
          payment_mode: editPayModal.payment_mode,
          account_name: editPayModal.account_name,
          transaction_reference: editPayModal.transaction_reference || null,
          narration: editPayModal.narration || null,
        }),
      });
      setEditPayModal(null);
      void loadLedger(page);
    } catch (e) {
      setModalMsg((e as Error).message);
    }
  };

  const balanceTone = (valStr: string) => {
    const n = Number(valStr);
    if (n > 0) return 'bal-dr';
    if (n < 0) return 'bal-cr';
    return 'bal-zero';
  };

  return (
    <Shell>
      <header className="no-print">
        <div>
          <h1>Party Ledger</h1>
          <p>View isolated customer financial statements, running balances, and multi-year history.</p>
        </div>
        <div className="row-gap">
          <button className={tab === 'ledger' ? 'primary' : 'secondary'} onClick={() => setTab('ledger')}>
            Customer Statement
          </button>
          <button className={tab === 'outstanding' ? 'primary' : 'secondary'} onClick={() => setTab('outstanding')}>
            Outstanding Balances
          </button>
        </div>
      </header>

      <div className="card ledger-filter-card no-print">
        <div className="ledger-filter-grid">
          <label>
            Area / Location
            <select value={area} onChange={(e) => setArea(e.target.value)}>
              <option value="ALL">All Areas</option>
              {areas.map((a) => (
                <option key={a} value={a}>{a}</option>
              ))}
            </select>
          </label>

          {tab === 'ledger' && (
            <>
              <label>
                Search Customer
                <input
                  placeholder="Type name or area..."
                  value={customerSearch}
                  onChange={(e) => setCustomerSearch(e.target.value)}
                />
              </label>
              <label>
                Ledger A/c (Customer)
                <select
                  value={customerId}
                  onChange={(e) => {
                    setCustomerId(e.target.value);
                    setSearchParams({ customerId: e.target.value });
                  }}
                >
                  {filteredCustomers.length === 0 && <option value="">No matching customers</option>}
                  {filteredCustomers.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.company_name}{c.area ? ` (${c.area})` : ''}{!c.active ? ' [Inactive]' : ''}
                    </option>
                  ))}
                </select>
              </label>
            </>
          )}

          <label>
            Financial Year
            <select value={fyMode} onChange={(e) => handleFyChange(e.target.value)}>
              <option value="ALL">All-Time History</option>
              {fys.map((f) => (
                <option key={f.short} value={f.short}>
                  FY {f.label}{f.is_current ? ' (Current)' : ''}
                </option>
              ))}
              <option value="CUSTOM">Custom Date Range</option>
            </select>
          </label>

          <label>
            From Date
            <input
              type="date"
              value={fromDate}
              onChange={(e) => {
                setFromDate(e.target.value);
                setFyMode('CUSTOM');
              }}
            />
          </label>

          <label>
            To Date
            <input
              type="date"
              value={toDate}
              onChange={(e) => {
                setToDate(e.target.value);
                setFyMode('CUSTOM');
              }}
            />
          </label>

          {tab === 'ledger' && (
            <>
              <label>
                Voucher Type
                <select value={voucherType} onChange={(e) => setVoucherType(e.target.value)}>
                  <option value="ALL">ALL</option>
                  {(ledger?.voucher_types || []).map((v) => (
                    <option key={v} value={v}>{v}</option>
                  ))}
                </select>
              </label>

              <label>
                Transaction Type
                <select value={txType} onChange={(e) => setTxType(e.target.value)}>
                  <option value="ALL">ALL</option>
                  <option value="DEBIT">Debit Only</option>
                  <option value="CREDIT">Credit Only</option>
                </select>
              </label>
            </>
          )}
        </div>

        <div className="row-gap" style={{ marginTop: 10 }}>
          <button
            className="primary"
            onClick={() => (tab === 'ledger' ? (setPage(1), loadLedger(1)) : loadOutstanding())}
            disabled={loading}
          >
            <RefreshCw size={15} /> {loading ? 'Loading...' : 'Generate Statement'}
          </button>
          {tab === 'ledger' && customerId && (
            <>
              {hasPermission('payments.record') && (
                <button className="secondary" onClick={() => navigate(`/payments?customerId=${customerId}`)}>
                  <Receipt size={15} /> Record Payment
                </button>
              )}
              {hasPermission('opening_balance.manage') && (
                <button className="secondary" onClick={() => { setModalMsg(''); setShowObModal(true); }}>
                  <PlusCircle size={15} /> Set Opening Balance
                </button>
              )}
              {hasPermission('adjustments.manage') && (
                <button className="secondary" onClick={() => { setModalMsg(''); setShowAdjModal(true); }}>
                  <Scale size={15} /> Post Adjustment
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {error && <div className="error" style={{ marginTop: 14 }}>{error}</div>}

      {tab === 'ledger' && ledger && (
        <div className="card" style={{ marginTop: 18 }}>
          <div className="ledger-party-banner">
            <div>
              <h2>
                {ledger.customer.company_name}{' '}
                {!ledger.customer.active && <span className="badge badge-muted">Inactive (Historical)</span>}
              </h2>
              <p style={{ margin: '4px 0 0', fontSize: 13 }}>
                {ledger.customer.billing_address}
                {ledger.customer.area ? ` · Area: ${ledger.customer.area}` : ''}
                {ledger.customer.gstin ? ` · GSTIN: ${ledger.customer.gstin}` : ''}
                {` · ${ledger.customer.state} (${ledger.customer.state_code})`}
              </p>
            </div>
            <div style={{ textAlign: 'right', fontSize: 13, color: '#475569' }}>
              <div><strong>Period:</strong> {ledger.period.from_date || 'Beginning'} to {ledger.period.to_date || 'Present'}</div>
              {ledger.period.financial_year && <div><strong>FY:</strong> {ledger.period.financial_year}</div>}
            </div>
          </div>

          <div className="summary-strip">
            <div className="summary-box">
              <span>Opening Balance</span>
              <strong className={balanceTone(ledger.summary.opening_balance)}>₹ {ledger.summary.opening_balance_display}</strong>
            </div>
            <div className="summary-box">
              <span>Total Debit</span>
              <strong className="bal-dr">₹ {ledger.summary.total_debit}</strong>
            </div>
            <div className="summary-box">
              <span>Total Credit</span>
              <strong className="bal-cr">₹ {ledger.summary.total_credit}</strong>
            </div>
            <div className="summary-box">
              <span>Closing Balance</span>
              <strong className={balanceTone(ledger.summary.closing_balance)}>₹ {ledger.summary.closing_balance_display}</strong>
            </div>
            <div className="summary-box">
              <span>Current Outstanding</span>
              <strong className={balanceTone(ledger.summary.outstanding_amount)}>₹ {ledger.summary.outstanding_amount_display}</strong>
            </div>
          </div>

          <div style={{ overflowX: 'auto' }}>
            <table className="ledger-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Voucher Type</th>
                  <th>Voucher No.</th>
                  <th>Particulars</th>
                  <th className="num">Debit (₹)</th>
                  <th className="num">Credit (₹)</th>
                  <th className="num">Balance (₹)</th>
                  <th className="no-print">Link</th>
                </tr>
              </thead>
              <tbody>
                <tr className="opening-row">
                  <td>{ledger.period.from_date || '-'}</td>
                  <td>-</td>
                  <td>-</td>
                  <td><strong>Opening Balance</strong></td>
                  <td className="num">-</td>
                  <td className="num">-</td>
                  <td className={`num ${balanceTone(ledger.summary.opening_balance)}`}>
                    <strong>{ledger.summary.opening_balance_display}</strong>
                  </td>
                  <td className="no-print" />
                </tr>

                {ledger.transactions.length === 0 && (
                  <tr>
                    <td colSpan={8} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                      No transactions in the selected period / filter.
                    </td>
                  </tr>
                )}

                {(() => {
                  const PALETTE_SIZE = 8;
                  const pmtGroupIdx: Record<number, number> = {};
                  const invGroups: Record<number, Array<{ idx: number; label: string }>> = {};
                  let nextIdx = 0;

                  for (const row of ledger.transactions) {
                    const rowAllocs = row.allocations || [];
                    if (Number(row.credit_amount) > 0 && row.payment_receipt_id && rowAllocs.length > 0) {
                      if (pmtGroupIdx[row.payment_receipt_id] === undefined) {
                        pmtGroupIdx[row.payment_receipt_id] = nextIdx % PALETTE_SIZE;
                        nextIdx += 1;
                      }
                      const gIdx = pmtGroupIdx[row.payment_receipt_id];
                      const pmtLabel = `${row.voucher_type}/${row.voucher_number}`;
                      for (const a of rowAllocs) {
                        invGroups[a.invoice_id] = invGroups[a.invoice_id] || [];
                        if (!invGroups[a.invoice_id].some((g) => g.label === pmtLabel)) {
                          invGroups[a.invoice_id].push({ idx: gIdx, label: pmtLabel });
                        }
                      }
                    }
                  }

                  return ledger.transactions.map((t) => {
                    const isSettlement = t.voucher_type === 'BR' || t.voucher_type === 'CR';
                    const isAdvance = t.voucher_type === 'ADV';
                    const hasCredit = Number(t.credit_amount) > 0;
                    const linkedAllocs = t.allocations || [];
                    const isAllocatedPayment = hasCredit && linkedAllocs.length > 0;
                    const pmtIdx = t.payment_receipt_id ? pmtGroupIdx[t.payment_receipt_id] : undefined;
                    const linkedInvGroups = t.entry_type === 'INVOICE' && t.invoice_id ? (invGroups[t.invoice_id] || []) : [];

                    const groupTooltip = isAllocatedPayment
                      ? `Payment group ${t.voucher_type}/${t.voucher_number}`
                      : linkedInvGroups.length > 0
                        ? `Paid by: ${linkedInvGroups.map((g) => g.label).join(', ')}`
                        : undefined;

                    return (
                      <React.Fragment key={t.id}>
                        <tr title={groupTooltip}>
                          <td>{t.transaction_date}</td>
                          <td>
                            <span
                              className={`badge ${
                                isSettlement ? 'badge-settlement' : isAdvance ? 'badge-advance' : hasCredit ? 'badge-partial' : 'badge-invoice'
                              }`}
                            >
                              {t.voucher_type}
                            </span>
                            {t.allocation_label && (
                              <div style={{ marginTop: 4 }}>
                                <span className={`badge ${isAllocatedPayment ? 'badge-invoice' : isAdvance ? 'badge-advance' : 'badge-muted'}`} style={{ fontSize: 10.5 }}>
                                  {t.allocation_label}
                                </span>
                              </div>
                            )}
                          </td>
                          <td>
                            {linkedInvGroups.length > 0 && (
                              <span style={{ marginRight: 2 }} title={groupTooltip}>
                                {linkedInvGroups.map((g) => (
                                  <span key={`${t.id}-dot-${g.label}`} className={`pay-grp-dot pay-grp-${g.idx}`} />
                                ))}
                              </span>
                            )}
                            {t.voucher_number}
                          </td>
                          <td>
                            {t.particulars}
                            {t.first_item_qty && <span style={{ color: '#64748b', fontSize: 12 }}> · Qty: {t.first_item_qty}</span>}
                            {linkedInvGroups.length > 0 && (
                              <div style={{ fontSize: 11, color: '#475569', marginTop: 3 }}>
                                Paid by: <strong>{linkedInvGroups.map((g) => g.label).join(', ')}</strong>
                              </div>
                            )}
                            {isAllocatedPayment && (
                              <div className="ledger-alloc-chips">
                                <span style={{ fontSize: 11.5, fontWeight: 600 }}>Linked invoices:</span>
                                {linkedAllocs.map((a) => (
                                  <button
                                    key={`${t.id}-alloc-${a.invoice_id}`}
                                    type="button"
                                    className={`alloc-chip no-print ${pmtIdx !== undefined ? `pay-grp-${pmtIdx}` : ''}`}
                                    title={`Open invoice ${a.invoice_number}`}
                                    onClick={() => openAuthBlob(`/api/invoices/${a.invoice_id}/pdf`)}
                                  >
                                    {a.invoice_number}: ₹{Number(a.allocated_amount).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                                  </button>
                                ))}
                              </div>
                            )}
                          </td>
                          <td className="num">{Number(t.debit_amount) > 0 ? t.debit_amount : ''}</td>
                          <td className={`num ${hasCredit ? (isSettlement ? 'credit-highlight' : 'bal-cr') : ''}`}>
                            {hasCredit ? t.credit_amount : ''}
                          </td>
                          <td className={`num ${balanceTone(t.running_balance)}`}>{t.running_balance_display}</td>
                          <td className="no-print">
                            {t.invoice_id && (
                              <button
                                className="link-btn"
                                title="Open linked invoice PDF"
                                onClick={() => openAuthBlob(`/api/invoices/${t.invoice_id}/pdf`)}
                              >
                                <FileText size={14} /> Invoice
                              </button>
                            )}
                            {t.payment_receipt_id && (
                              <span className="row-gap">
                                <button
                                  className="link-btn"
                                  title="Open linked payment receipt"
                                  onClick={() => openReceipt(t.payment_receipt_id!)}
                                >
                                  <Receipt size={14} /> Receipt
                                </button>
                                {t.entry_type !== 'REVERSAL' && hasPermission('payments.reverse') && (
                                  <button
                                    className="link-btn"
                                    title="Edit credit/payment directly in ledger"
                                    onClick={() => openEditPayment(t.payment_receipt_id!)}
                                  >
                                    Edit
                                  </button>
                                )}
                              </span>
                            )}
                          </td>
                        </tr>
                        {(t.extra_items || []).map((ex, idx) => (
                          <tr key={`${t.id}-item-${idx}`} className="sub-item-row">
                            <td />
                            <td />
                            <td style={{ color: '#64748b' }}>{t.voucher_number}</td>
                            <td>
                              {ex.description}
                              <span style={{ color: '#64748b', fontSize: 12 }}> · Qty: {ex.quantity}</span>
                            </td>
                            <td className="num" />
                            <td className="num" />
                            <td className="num" />
                            <td className="no-print" />
                          </tr>
                        ))}
                      </React.Fragment>
                    );
                  });
                })()}
              </tbody>
              <tfoot>
                <tr className="totals-row">
                  <td colSpan={4}><strong>Period Totals / Closing Balance</strong></td>
                  <td className="num"><strong>{ledger.summary.total_debit}</strong></td>
                  <td className="num"><strong>{ledger.summary.total_credit}</strong></td>
                  <td className={`num ${balanceTone(ledger.summary.closing_balance)}`}>
                    <strong>{ledger.summary.closing_balance_display}</strong>
                  </td>
                  <td className="no-print" />
                </tr>
              </tfoot>
            </table>
          </div>

          <div className="ledger-footer no-print">
            <div className="row-gap">
              <button className="secondary" onClick={() => window.print()}>
                <Printer size={15} /> Print Statement
              </button>
              <button className="secondary" onClick={() => openAuthBlob(`/api/customers/${customerId}/statement/pdf?${buildQuery()}`)}>
                <Download size={15} /> Download PDF
              </button>
              <button
                className="secondary"
                onClick={() => openAuthBlob(`/api/customers/${customerId}/statement/csv?${buildQuery()}`, `statement-${customerId}.csv`)}
              >
                <FileSpreadsheet size={15} /> Export CSV
              </button>
            </div>

            <div className="row-gap">
              <span style={{ fontSize: 13, color: '#64748b' }}>
                Page {ledger.pagination.page} of {ledger.pagination.total_pages} ({ledger.pagination.total_items} entries)
              </span>
              <select
                style={{ width: 95, margin: 0, padding: 6 }}
                value={pageSize}
                onChange={(e) => {
                  const ps = Number(e.target.value);
                  setPageSize(ps);
                  setPage(1);
                }}
              >
                <option value={25}>25 / pg</option>
                <option value={50}>50 / pg</option>
                <option value={100}>100 / pg</option>
              </select>
              <button
                className="secondary"
                disabled={page <= 1}
                onClick={() => {
                  const p = page - 1;
                  setPage(p);
                  void loadLedger(p);
                }}
              >
                Prev
              </button>
              <button
                className="secondary"
                disabled={page >= ledger.pagination.total_pages}
                onClick={() => {
                  const p = page + 1;
                  setPage(p);
                  void loadLedger(p);
                }}
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}

      {tab === 'outstanding' && outstandingReport && (
        <div className="card" style={{ marginTop: 18 }}>
          <h2>Customer Outstanding Balances Report</h2>
          <p style={{ fontSize: 13 }}>
            Period: {outstandingReport.period.from_date || 'Beginning'} to {outstandingReport.period.to_date || 'Present'}
          </p>
          <table>
            <thead>
              <tr>
                <th>Customer</th>
                <th>Area</th>
                <th>Status</th>
                <th className="num">Opening (₹)</th>
                <th className="num">Debit (₹)</th>
                <th className="num">Credit (₹)</th>
                <th className="num">Closing Balance (₹)</th>
                <th className="no-print" />
              </tr>
            </thead>
            <tbody>
              {outstandingReport.customers.map((row: any) => (
                <tr key={row.customer_id}>
                  <td>{row.company_name}</td>
                  <td>{row.area || '-'}</td>
                  <td>{row.active ? 'Active' : 'Inactive'}</td>
                  <td className="num">{row.opening_balance_display}</td>
                  <td className="num">{row.total_debit}</td>
                  <td className="num">{row.total_credit}</td>
                  <td className={`num ${balanceTone(row.closing_balance)}`}>
                    <strong>{row.closing_balance_display}</strong>
                  </td>
                  <td className="no-print">
                    <button
                      className="link-btn"
                      onClick={() => {
                        setCustomerId(String(row.customer_id));
                        setTab('ledger');
                      }}
                    >
                      Open Ledger
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="totals-row">
                <td colSpan={3}><strong>Grand Total</strong></td>
                <td className="num"><strong>{outstandingReport.totals.opening_balance}</strong></td>
                <td className="num"><strong>{outstandingReport.totals.total_debit}</strong></td>
                <td className="num"><strong>{outstandingReport.totals.total_credit}</strong></td>
                <td className="num"><strong>{outstandingReport.totals.closing_balance_display}</strong></td>
                <td />
              </tr>
            </tfoot>
          </table>
        </div>
      )}

      {showObModal && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={submitOpeningBalance}>
            <h2>Set Customer Opening Balance</h2>
            {modalMsg && <div className="error">{modalMsg}</div>}
            <label>
              Opening Balance Amount (₹)
              <input required type="number" min="0" step="0.01" value={obForm.amount} onChange={(e) => setObForm({ ...obForm, amount: e.target.value })} />
            </label>
            <label>
              Balance Type
              <select value={obForm.balance_type} onChange={(e) => setObForm({ ...obForm, balance_type: e.target.value })}>
                <option value="DR">Debit (Customer Owes / Receivable)</option>
                <option value="CR">Credit (Customer Advance)</option>
              </select>
            </label>
            <label>
              Effective Date
              <input required type="date" value={obForm.effective_date} onChange={(e) => setObForm({ ...obForm, effective_date: e.target.value })} />
            </label>
            <label>
              Narration
              <input required value={obForm.narration} onChange={(e) => setObForm({ ...obForm, narration: e.target.value })} />
            </label>
            <div className="row-gap">
              <button className="primary">Save Opening Balance</button>
              <button type="button" className="secondary" onClick={() => setShowObModal(false)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {showAdjModal && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={submitAdjustment}>
            <h2>Post Auditable Financial Adjustment</h2>
            {modalMsg && <div className="error">{modalMsg}</div>}
            <label>
              Adjustment Date
              <input required type="date" value={adjForm.adjustment_date} onChange={(e) => setAdjForm({ ...adjForm, adjustment_date: e.target.value })} />
            </label>
            <label>
              Adjustment Type
              <select value={adjForm.adjustment_type} onChange={(e) => setAdjForm({ ...adjForm, adjustment_type: e.target.value })}>
                <option value="MANUAL_ADJUSTMENT">Manual Adjustment</option>
                <option value="OPENING_BALANCE_ADJUSTMENT">Opening Balance Adjustment</option>
              </select>
            </label>
            <div className="item">
              <label>
                Entry Side
                <select value={adjForm.direction} onChange={(e) => setAdjForm({ ...adjForm, direction: e.target.value })}>
                  <option value="DR">Debit (+ Receivable)</option>
                  <option value="CR">Credit (- Receivable / + Advance)</option>
                </select>
              </label>
              <label>
                Amount (₹)
                <input required type="number" min="0.01" step="0.01" value={adjForm.amount} onChange={(e) => setAdjForm({ ...adjForm, amount: e.target.value })} />
              </label>
            </div>
            <label>
              Audit Reason / Narration
              <input required value={adjForm.reason} onChange={(e) => setAdjForm({ ...adjForm, reason: e.target.value })} />
            </label>
            <div className="row-gap">
              <button className="primary">Post Adjustment</button>
              <button type="button" className="secondary" onClick={() => setShowAdjModal(false)}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {receiptModal && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h2>Payment Receipt: {receiptModal.voucher_type} / {receiptModal.voucher_number}</h2>
            <p style={{ margin: '4px 0 12px' }}>
              Customer: <strong>{receiptModal.customer_name}</strong> · Status: <strong>{receiptModal.status}</strong>
            </p>
            <div className="receipt-details">
              <div><strong>Date:</strong> {receiptModal.receipt_date}</div>
              <div><strong>Amount Received:</strong> ₹ {receiptModal.amount}</div>
              <div><strong>Payment Mode:</strong> {receiptModal.payment_mode}</div>
              <div><strong>Account:</strong> {receiptModal.account_name}</div>
              <div><strong>Reference:</strong> {receiptModal.transaction_reference || '-'}</div>
              <div><strong>Classification:</strong> {receiptModal.settlement_status}</div>
              <div><strong>Allocated to Invoices:</strong> ₹ {receiptModal.allocated_amount}</div>
              <div><strong>Excess Advance:</strong> ₹ {receiptModal.excess_advance_amount}</div>
              <div><strong>Narration:</strong> {receiptModal.narration || '-'}</div>
            </div>
            {receiptModal.allocations && receiptModal.allocations.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <strong>Invoice Allocations</strong>
                <table>
                  <thead><tr><th>Invoice</th><th className="num">Allocated (₹)</th></tr></thead>
                  <tbody>
                    {receiptModal.allocations.map((a, i) => (
                      <tr key={i}><td>{a.invoice_number || `#${a.invoice_id}`}</td><td className="num">{a.allocated_amount}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <div className="row-gap" style={{ marginTop: 16 }}>
              {receiptModal.status === 'RECORDED' && (
                <button className="secondary" onClick={() => openEditPayment(receiptModal.id)}>
                  Edit Credit / Payment
                </button>
              )}
              <button className="primary" onClick={() => setReceiptModal(null)}>Close</button>
            </div>
          </div>
        </div>
      )}

      {editPayModal && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={submitEditPayment}>
            <h2>Edit Credit / Payment</h2>
            <p style={{ marginTop: 0, fontSize: 13 }}>
              Updates the existing payment and refreshes this Party Ledger row directly without adding a reversal entry.
            </p>
            {modalMsg && <div className="error">{modalMsg}</div>}
            <div className="item">
              <label>
                Receipt Date
                <input
                  required
                  type="date"
                  value={editPayModal.receipt_date}
                  onChange={(e) => setEditPayModal({ ...editPayModal, receipt_date: e.target.value })}
                />
              </label>
              <label>
                Credit Amount (₹)
                <input
                  required
                  type="number"
                  min="0.01"
                  step="0.01"
                  value={editPayModal.amount}
                  onChange={(e) => setEditPayModal({ ...editPayModal, amount: e.target.value })}
                />
              </label>
            </div>
            <div className="item">
              <label>
                Payment Mode
                <select
                  value={editPayModal.payment_mode}
                  onChange={(e) => setEditPayModal({ ...editPayModal, payment_mode: e.target.value as any })}
                >
                  <option value="BANK_TRANSFER">Bank Transfer</option>
                  <option value="UPI">UPI</option>
                  <option value="CHEQUE">Cheque</option>
                  <option value="CASH">Cash</option>
                  <option value="OTHER">Other</option>
                </select>
              </label>
              <label>
                Bank / Cash Account
                <input
                  required
                  value={editPayModal.account_name}
                  onChange={(e) => setEditPayModal({ ...editPayModal, account_name: e.target.value })}
                />
              </label>
            </div>
            <label>
              Transaction Reference
              <input
                value={editPayModal.transaction_reference}
                onChange={(e) => setEditPayModal({ ...editPayModal, transaction_reference: e.target.value })}
              />
            </label>
            <label>
              Narration
              <input
                value={editPayModal.narration}
                onChange={(e) => setEditPayModal({ ...editPayModal, narration: e.target.value })}
              />
            </label>
            <div className="row-gap">
              <button className="primary">Save Changes</button>
              <button type="button" className="secondary" onClick={() => setEditPayModal(null)}>Cancel</button>
            </div>
          </form>
        </div>
      )}
    </Shell>
  );
}
