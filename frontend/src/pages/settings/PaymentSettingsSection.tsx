import React, { useEffect, useState } from 'react';
import { Wallet } from 'lucide-react';
import { api } from '../../services/api';
import { FinancialYearOption, VoucherSeries } from '../../types';
import { SettingsBundle } from './types';

interface Props {
  bundle: SettingsBundle;
  fys: FinancialYearOption[];
  series: VoucherSeries[];
  onSaved: () => Promise<void>;
  onDirtyChange: (dirty: boolean) => void;
}

const ALL_MODES = ['CASH', 'BANK_TRANSFER', 'UPI', 'CHEQUE', 'OTHER'] as const;

export function PaymentSettingsSection({ bundle, fys, series, onSaved, onDirtyChange }: Props) {
  const [form, setForm] = useState(bundle.payment);
  const [vsForm, setVsForm] = useState({
    series_kind: 'BR' as 'BR' | 'CR' | 'ADV',
    prefix: 'BR',
    financial_year: 'ALL',
    starting_number: '1',
    padding: '0',
  });
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canEdit = ['OWNER', 'ADMIN', 'ACCOUNTANT'].includes(bundle.user.role);

  useEffect(() => {
    setForm(bundle.payment);
    onDirtyChange(false);
  }, [bundle]);

  const setField = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => {
    setForm((prev) => ({ ...prev, [k]: v }));
    onDirtyChange(true);
  };

  const selectedModes = new Set((form.supported_payment_modes || '').split(',').map((s) => s.trim()).filter(Boolean));
  const toggleMode = (mode: string) => {
    const next = new Set(selectedModes);
    if (next.has(mode)) {
      if (next.size <= 1) return;
      next.delete(mode);
    } else {
      next.add(mode);
    }
    setField('supported_payment_modes', Array.from(next).join(','));
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/settings/payment', { method: 'PUT', body: JSON.stringify(form) });
      onDirtyChange(false);
      setMsg('Payment accounts and allocation preferences saved.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const saveVoucherSeries = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      const saved = await api<VoucherSeries>('/api/voucher-series', {
        method: 'POST',
        body: JSON.stringify({
          series_kind: vsForm.series_kind,
          prefix: vsForm.prefix,
          financial_year: vsForm.financial_year || 'ALL',
          starting_number: Number(vsForm.starting_number),
          padding: Number(vsForm.padding),
          active: true,
        }),
      });
      setMsg(`Saved ${saved.series_kind} voucher series "${saved.prefix}" (next number: ${saved.next_number}).`);
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const paymentSeries = series.filter((s) => s.series_kind === 'BR' || s.series_kind === 'CR' || s.series_kind === 'ADV');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="classification-preview preview-settled">
        <strong>Accounting &amp; BR/CR Rules Enforced:</strong> Every issued invoice posts a debit entry; payments are recorded only after manual verification; partial payments remain under the invoice series (e.g. <code>GST/26-27</code>); <strong>BR</strong> (Bank Receipt) and <strong>CR</strong> (Cash Receipt) vouchers are assigned only when a customer's complete outstanding balance clears to zero; excess amounts become customer advances.
      </div>

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <form className="card" onSubmit={save}>
        <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <Wallet size={18} /> Payment Accounts, Modes &amp; Receipt Preferences
        </h2>
        <div className="grid">
          <div>
            <label>Primary Bank Name<input disabled={!canEdit} value={form.bank_name} onChange={(e) => setField('bank_name', e.target.value)} /></label>
            <div className="item">
              <label>Account Number<input disabled={!canEdit} value={form.account_number} onChange={(e) => setField('account_number', e.target.value)} /></label>
              <label>IFSC<input disabled={!canEdit} value={form.ifsc_code} onChange={(e) => setField('ifsc_code', e.target.value.toUpperCase())} /></label>
            </div>
            <div className="item">
              <label>Cash Account Name<input required disabled={!canEdit} value={form.cash_account_name} onChange={(e) => setField('cash_account_name', e.target.value)} /></label>
              <label>Cheque Favouring<input disabled={!canEdit} value={form.cheque_favouring} onChange={(e) => setField('cheque_favouring', e.target.value)} /></label>
            </div>
            <div className="item">
              <label>UPI ID (VPA)<input disabled={!canEdit} value={form.upi_id} onChange={(e) => setField('upi_id', e.target.value)} placeholder="business@sbi" /></label>
              <label>UPI Display Name<input disabled={!canEdit} value={form.upi_name} onChange={(e) => setField('upi_name', e.target.value)} /></label>
            </div>
          </div>

          <div>
            <label>Supported Payment Modes</label>
            <div className="row-gap" style={{ marginBottom: 12 }}>
              {ALL_MODES.map((m) => (
                <label key={m} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0, cursor: 'pointer' }}>
                  <input type="checkbox" style={{ width: 16, height: 16, margin: 0 }} disabled={!canEdit} checked={selectedModes.has(m)} onChange={() => toggleMode(m)} />
                  <span>{m.replace('_', ' ')}</span>
                </label>
              ))}
            </div>

            <div className="item">
              <label>
                Default Payment Mode
                <select disabled={!canEdit} value={form.default_payment_mode} onChange={(e) => setField('default_payment_mode', e.target.value)}>
                  {ALL_MODES.map((m) => <option key={m} value={m}>{m.replace('_', ' ')}</option>)}
                </select>
              </label>
              <label>
                Payment Receipt Format
                <select disabled={!canEdit} value={form.payment_receipt_format} onChange={(e) => setField('payment_receipt_format', e.target.value)}>
                  <option value="STANDARD">Standard Receipt</option>
                  <option value="DETAILED">Detailed Invoice-wise Receipt</option>
                  <option value="COMPACT">Compact Summary</option>
                </select>
              </label>
            </div>
            <label>
              Default Payment Narration Template
              <input disabled={!canEdit} value={form.payment_narration_template} onChange={(e) => setField('payment_narration_template', e.target.value)} placeholder="Payment received via {mode} ref {ref}" />
            </label>

            <div className="settings-check-row">
              <label htmlFor="req-ref">Require UTR / Cheque Reference for Bank/UPI/Cheque</label>
              <input id="req-ref" type="checkbox" disabled={!canEdit} checked={form.require_payment_reference} onChange={(e) => setField('require_payment_reference', e.target.checked)} />
            </div>
            <div className="settings-check-row">
              <label htmlFor="allow-adv">Record Excess Receipts as Customer Advance</label>
              <input id="allow-adv" type="checkbox" disabled={!canEdit} checked={form.allow_customer_advance} onChange={(e) => setField('allow_customer_advance', e.target.checked)} />
            </div>
            <div className="settings-check-row">
              <label htmlFor="fifo-alloc">Auto-suggest Oldest Invoices First (FIFO Allocation)</label>
              <input id="fifo-alloc" type="checkbox" disabled={!canEdit} checked={form.auto_allocate_fifo} onChange={(e) => setField('auto_allocate_fifo', e.target.checked)} />
            </div>
          </div>
        </div>

        {canEdit && (
          <div className="actions row-gap">
            <button type="submit" className="primary">Save Payment Settings</button>
            <button type="button" className="secondary" onClick={() => { setForm(bundle.payment); onDirtyChange(false); }}>Cancel</button>
          </div>
        )}
      </form>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>BR / CR / Advance Voucher Series</h2>
        {canEdit && (
          <form onSubmit={saveVoucherSeries} style={{ marginBottom: 14 }}>
            <div className="item">
              <label>
                Voucher Series Kind
                <select
                  value={vsForm.series_kind}
                  onChange={(e) => {
                    const k = e.target.value as 'BR' | 'CR' | 'ADV';
                    setVsForm({ ...vsForm, series_kind: k, prefix: k });
                  }}
                >
                  <option value="BR">BR (Bank Receipt)</option>
                  <option value="CR">CR (Cash Receipt)</option>
                  <option value="ADV">ADV (Customer Advance)</option>
                </select>
              </label>
              <label>Prefix<input required value={vsForm.prefix} onChange={(e) => setVsForm({ ...vsForm, prefix: e.target.value.toUpperCase() })} /></label>
              <label>
                Financial Year
                <select value={vsForm.financial_year} onChange={(e) => setVsForm({ ...vsForm, financial_year: e.target.value })}>
                  <option value="ALL">ALL (Continuous)</option>
                  {fys.map((f) => <option key={f.short} value={f.short}>{f.short}</option>)}
                </select>
              </label>
              <label>Starting No.<input required type="number" min={1} value={vsForm.starting_number} onChange={(e) => setVsForm({ ...vsForm, starting_number: e.target.value })} /></label>
              <label>Padding<input required type="number" min={0} max={10} value={vsForm.padding} onChange={(e) => setVsForm({ ...vsForm, padding: e.target.value })} /></label>
            </div>
            <button type="submit" className="secondary">Save Receipt Voucher Series</button>
          </form>
        )}
        <table>
          <thead><tr><th>Kind</th><th>Prefix</th><th>FY</th><th>Start</th><th>Next</th><th>Padding</th><th>Active</th></tr></thead>
          <tbody>
            {paymentSeries.length === 0 && <tr><td colSpan={7}>Default BR/CR/ADV counters auto-initialize on first full settlement or advance.</td></tr>}
            {paymentSeries.map((s) => (
              <tr key={s.id}>
                <td><strong>{s.series_kind}</strong></td>
                <td>{s.prefix}</td>
                <td>{s.financial_year}</td>
                <td>{s.starting_number}</td>
                <td><strong>{s.next_number}</strong></td>
                <td>{s.padding}</td>
                <td>{s.active ? 'Yes' : 'No'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
