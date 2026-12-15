import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CalendarRange, Lock } from 'lucide-react';
import { api } from '../../services/api';
import { FinancialYearOption } from '../../types';
import { SettingsBundle } from './types';

interface Props {
  bundle: SettingsBundle;
  fys: FinancialYearOption[];
  onSaved: () => Promise<void>;
  onDirtyChange: (dirty: boolean) => void;
}

export function FinancialYearSettingsSection({ bundle, fys, onSaved, onDirtyChange }: Props) {
  const nav = useNavigate();
  const [form, setForm] = useState(bundle.financial_year);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canEdit = ['OWNER', 'ADMIN', 'ACCOUNTANT'].includes(bundle.user.role);

  useEffect(() => {
    setForm(bundle.financial_year);
    onDirtyChange(false);
  }, [bundle]);

  const setField = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => {
    setForm((prev) => ({ ...prev, [k]: v }));
    onDirtyChange(true);
  };

  const toggleClosedFy = (fyShort: string) => {
    const isClosed = form.closed_financial_years.includes(fyShort);
    const next = isClosed
      ? form.closed_financial_years.filter((x) => x !== fyShort)
      : [...form.closed_financial_years, fyShort];
    setField('closed_financial_years', next);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/settings/financial-year', {
        method: 'PUT',
        body: JSON.stringify({
          active_financial_year: form.active_financial_year,
          fy_start_month: Number(form.fy_start_month),
          fy_start_day: Number(form.fy_start_day),
          currency: form.currency,
          date_format: form.date_format,
          number_format: form.number_format,
          decimal_precision: Number(form.decimal_precision),
          locked_until_date: form.locked_until_date || null,
          closed_financial_years: form.closed_financial_years,
        }),
      });
      onDirtyChange(false);
      setMsg('Financial Year & Accounting settings saved.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="classification-preview preview-info">
        <strong>Multi-Year Single PostgreSQL Architecture:</strong> All financial years (April 1 to March 31) reside in the same PostgreSQL database partitioned logically by <code>financial_year</code> and voucher series. Locking a date or closing an FY blocks back-dated edits in the backend.
      </div>

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <form className="card" onSubmit={save}>
        <div className="card-head-row">
          <div>
            <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
              <CalendarRange size={18} /> Financial Year &amp; Accounting Preferences
            </h2>
            <p className="muted-note" style={{ marginTop: 4 }}>Configure FY defaults, formatting precision, and accounting period locks.</p>
          </div>
          <button type="button" className="secondary" onClick={() => nav('/party-ledger')}>
            Manage Customer Opening Balances →
          </button>
        </div>

        <div className="grid">
          <div>
            <div className="item">
              <label>
                Active Financial Year
                <select disabled={!canEdit} value={form.active_financial_year} onChange={(e) => setField('active_financial_year', e.target.value)}>
                  {fys.map((f) => <option key={f.short} value={f.short}>{f.short} ({f.label})</option>)}
                </select>
              </label>
              <label>
                Default Currency
                <input disabled={!canEdit} maxLength={3} value={form.currency} onChange={(e) => setField('currency', e.target.value.toUpperCase())} />
              </label>
            </div>
            <div className="item">
              <label>
                FY Start Month (India = 4 / April)
                <input type="number" min={1} max={12} disabled={!canEdit} value={form.fy_start_month} onChange={(e) => setField('fy_start_month', Number(e.target.value))} />
              </label>
              <label>
                FY Start Day
                <input type="number" min={1} max={31} disabled={!canEdit} value={form.fy_start_day} onChange={(e) => setField('fy_start_day', Number(e.target.value))} />
              </label>
            </div>
            <div className="item">
              <label>
                Date Format
                <select disabled={!canEdit} value={form.date_format} onChange={(e) => setField('date_format', e.target.value)}>
                  <option value="DD-MM-YYYY">DD-MM-YYYY (Indian)</option>
                  <option value="DD/MM/YYYY">DD/MM/YYYY</option>
                  <option value="YYYY-MM-DD">YYYY-MM-DD (ISO)</option>
                </select>
              </label>
              <label>
                Number Formatting
                <select disabled={!canEdit} value={form.number_format} onChange={(e) => setField('number_format', e.target.value)}>
                  <option value="INDIAN">Indian (1,00,000.00)</option>
                  <option value="INTERNATIONAL">International (100,000.00)</option>
                </select>
              </label>
              <label>
                Decimal Precision
                <select disabled={!canEdit} value={String(form.decimal_precision)} onChange={(e) => setField('decimal_precision', Number(e.target.value))}>
                  <option value="2">2 Decimals (Paise)</option>
                  <option value="0">0 Decimals (Rounded)</option>
                  <option value="3">3 Decimals</option>
                </select>
              </label>
            </div>
          </div>

          <div>
            <h3 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 6 }}>
              <Lock size={15} /> Period Locking &amp; Financial-Year Closing
            </h3>
            <label>
              Lock Accounting Entries On or Before Date
              <div className="row-gap" style={{ marginTop: 6 }}>
                <input
                  style={{ marginTop: 0, flex: 1 }}
                  type="date"
                  disabled={!canEdit}
                  value={form.locked_until_date || ''}
                  onChange={(e) => setField('locked_until_date', e.target.value || null)}
                />
                {canEdit && form.locked_until_date && (
                  <button type="button" className="secondary" onClick={() => setField('locked_until_date', null)}>Unlock Date</button>
                )}
              </div>
              <small className="muted-note">Prevents issuing invoices, recording payments, or posting adjustments up to this date.</small>
            </label>

            <label>Close / Freeze Specific Financial Years</label>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              {fys.map((f) => {
                const closed = form.closed_financial_years.includes(f.short);
                return (
                  <div key={f.short} className="settings-check-row">
                    <span><strong>FY {f.label}</strong> ({f.start_date} to {f.end_date})</span>
                    <button
                      type="button"
                      disabled={!canEdit}
                      className={closed ? 'plain' : 'secondary'}
                      onClick={() => toggleClosedFy(f.short)}
                    >
                      {closed ? 'Closed (Click to Reopen)' : 'Open (Click to Close FY)'}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {canEdit && (
          <div className="actions row-gap">
            <button type="submit" className="primary">Save Financial Year &amp; Locks</button>
            <button type="button" className="secondary" onClick={() => { setForm(bundle.financial_year); onDirtyChange(false); }}>Cancel</button>
          </div>
        )}
      </form>
    </div>
  );
}
