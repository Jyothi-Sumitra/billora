import React, { useEffect, useState } from 'react';
import { api } from '../services/api';
import { FinancialYearOption, VoucherSeries } from '../types';

export function VoucherSettingsPage({ Shell }: { Shell: React.FC<{ children: React.ReactNode }> }) {
  const [series, setSeries] = useState<VoucherSeries[]>([]);
  const [fys, setFys] = useState<FinancialYearOption[]>([]);
  const [form, setForm] = useState({
    series_kind: 'INVOICE',
    prefix: 'GST',
    financial_year: '26-27',
    starting_number: '505',
    padding: '0',
    active: true,
  });
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  const load = () => {
    api<VoucherSeries[]>('/api/voucher-series').then(setSeries).catch(() => {});
    api<FinancialYearOption[]>('/api/financial-years').then((list) => {
      setFys(list);
      const cur = list.find((x) => x.is_current);
      if (cur) setForm((f) => ({ ...f, financial_year: cur.short }));
    }).catch(() => {});
  };

  useEffect(load, []);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice('');
    setError('');
    try {
      const saved = await api<VoucherSeries>('/api/voucher-series', {
        method: 'POST',
        body: JSON.stringify({
          series_kind: form.series_kind,
          prefix: form.prefix,
          financial_year: form.series_kind === 'INVOICE' ? form.financial_year : (form.financial_year || 'ALL'),
          starting_number: Number(form.starting_number),
          padding: Number(form.padding),
          active: form.active,
        }),
      });
      setNotice(`Saved series ${saved.prefix}/${saved.financial_year} (next number: ${saved.next_number}).`);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const previewExample =
    form.series_kind === 'INVOICE'
      ? `${form.prefix.toUpperCase() || 'GST'}/${form.financial_year || '26-27'}/${
          Number(form.padding) > 0 ? String(form.starting_number || 1).padStart(Number(form.padding), '0') : form.starting_number || 1
        }`
      : `${form.prefix.toUpperCase() || form.series_kind}/${form.starting_number || 1}`;

  return (
    <Shell>
      <header>
        <div>
          <h1>Voucher Series & Financial Year Settings</h1>
          <p>Configure invoice voucher prefixes, Indian financial years (Apr 1 – Mar 31), starting numbers, and padding.</p>
        </div>
      </header>

      <div className="grid">
        <form className="card" onSubmit={save}>
          <h2>Configure Voucher Series</h2>
          {error && <div className="error">{error}</div>}
          {notice && <p className="notice">{notice}</p>}

          <label>
            Voucher Kind
            <select
              value={form.series_kind}
              onChange={(e) => {
                const k = e.target.value;
                setForm({
                  ...form,
                  series_kind: k,
                  prefix: k === 'INVOICE' ? 'GST' : k,
                  financial_year: k === 'INVOICE' ? (fys.find((x) => x.is_current)?.short || '26-27') : 'ALL',
                  starting_number: k === 'INVOICE' ? '505' : '1',
                });
              }}
            >
              <option value="INVOICE">Sales Invoice Series (e.g. GST/26-27/505)</option>
              <option value="BR">Bank Receipt Series (BR)</option>
              <option value="CR">Cash Receipt Series (CR)</option>
              <option value="ADV">Customer Advance Series (ADV)</option>
              <option value="ADJ">Adjustment Series (ADJ)</option>
            </select>
          </label>

          <div className="item">
            <label>
              Voucher Prefix
              <input required value={form.prefix} onChange={(e) => setForm({ ...form, prefix: e.target.value })} />
            </label>
            <label>
              Financial Year
              {form.series_kind === 'INVOICE' ? (
                <select value={form.financial_year} onChange={(e) => setForm({ ...form, financial_year: e.target.value })}>
                  {fys.map((f) => (
                    <option key={f.short} value={f.short}>{f.short} ({f.label})</option>
                  ))}
                </select>
              ) : (
                <input value={form.financial_year} onChange={(e) => setForm({ ...form, financial_year: e.target.value })} placeholder="ALL or 26-27" />
              )}
            </label>
          </div>

          <div className="item">
            <label>
              Starting Number
              <input required type="number" min="1" value={form.starting_number} onChange={(e) => setForm({ ...form, starting_number: e.target.value })} />
            </label>
            <label>
              Zero-Padding Width (0 = 505, 5 = 00505)
              <input required type="number" min="0" max="10" value={form.padding} onChange={(e) => setForm({ ...form, padding: e.target.value })} />
            </label>
          </div>

          <div className="summary-pill">
            <span>Format Preview:</span>
            <strong>{previewExample}</strong>
          </div>

          <button className="primary">Save Voucher Series</button>
        </form>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>Configured Series</h2>
          <table>
            <thead>
              <tr>
                <th>Kind</th>
                <th>Prefix</th>
                <th>FY</th>
                <th>Start</th>
                <th>Next</th>
                <th>Padding</th>
                <th>Active</th>
              </tr>
            </thead>
            <tbody>
              {series.length === 0 && (
                <tr><td colSpan={7}>Default settings active. Configure a series on the left to customize numbering.</td></tr>
              )}
              {series.map((s) => (
                <tr key={s.id}>
                  <td>{s.series_kind}</td>
                  <td><strong>{s.prefix}</strong></td>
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
    </Shell>
  );
}
