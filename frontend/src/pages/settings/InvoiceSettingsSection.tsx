import React, { useEffect, useState } from 'react';
import { FileCheck, FileText, Trash2, Upload } from 'lucide-react';
import { API, api, authHeaders, openAuthBlob } from '../../services/api';
import { FinancialYearOption, VoucherSeries } from '../../types';
import { SettingsBundle } from './types';

interface Props {
  bundle: SettingsBundle;
  fys: FinancialYearOption[];
  series: VoucherSeries[];
  onSaved: () => Promise<void>;
  onDirtyChange: (dirty: boolean) => void;
}

export function InvoiceSettingsSection({ bundle, fys, series, onSaved, onDirtyChange }: Props) {
  const [form, setForm] = useState(bundle.invoice);
  const [vsForm, setVsForm] = useState({
    prefix: bundle.invoice.voucher_prefix || 'GST',
    financial_year: fys.find((x) => x.is_current)?.short || bundle.financial_year.active_financial_year || '26-27',
    starting_number: String(bundle.invoice.next_invoice_number || 1),
    padding: String(bundle.invoice.voucher_padding || 0),
    active: true,
  });
  const [tmpl, setTmpl] = useState<{ uploaded: boolean; filename: string | null; mode: string }>({
    uploaded: bundle.summary.template_mode === 'custom',
    filename: bundle.summary.template_filename,
    mode: bundle.summary.template_mode,
  });
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const canEdit = bundle.user.role === 'OWNER' || bundle.user.role === 'ADMIN';

  useEffect(() => {
    setForm(bundle.invoice);
    onDirtyChange(false);
    api<{ uploaded: boolean; filename: string | null; mode: string }>('/api/business/template')
      .then(setTmpl)
      .catch(() => {});
  }, [bundle]);

  const setField = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => {
    setForm((prev) => ({ ...prev, [k]: v }));
    onDirtyChange(true);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      await api('/api/settings/invoice', {
        method: 'PUT',
        body: JSON.stringify({
          ...form,
          next_invoice_number: Number(form.next_invoice_number),
          voucher_padding: Number(form.voucher_padding),
          default_due_days: Number(form.default_due_days),
        }),
      });
      onDirtyChange(false);
      setMsg('Invoice configuration saved. Historical issued invoices remain unchanged.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const saveSeries = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      const saved = await api<VoucherSeries>('/api/voucher-series', {
        method: 'POST',
        body: JSON.stringify({
          series_kind: 'INVOICE',
          prefix: vsForm.prefix,
          financial_year: vsForm.financial_year,
          starting_number: Number(vsForm.starting_number),
          padding: Number(vsForm.padding),
          active: vsForm.active,
        }),
      });
      setMsg(`Saved invoice series ${saved.prefix}/${saved.financial_year} (next number: ${saved.next_number}).`);
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const uploadTemplate = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    const file = (e.currentTarget.elements.namedItem('template') as HTMLInputElement).files?.[0];
    if (!file) return;
    try {
      const fd = new FormData();
      fd.append('file', file);
      const r = await fetch(`${API}/api/business/template`, { method: 'POST', headers: authHeaders(), body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'Upload failed');
      setTmpl(d);
      setMsg(`Custom invoice PDF template "${d.filename}" uploaded.`);
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const removeTemplate = async () => {
    setMsg('');
    setErr('');
    try {
      const d = await api<{ uploaded: boolean; filename: string | null; mode: string }>('/api/business/template', { method: 'DELETE' });
      setTmpl(d);
      setMsg('Reverted to Solution Ultimate default PDF invoice layout.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const invSeries = series.filter((s) => s.series_kind === 'INVOICE');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="classification-preview preview-info">
        <strong>Historical Snapshot Protection:</strong> Updating invoice defaults, numbering prefixes, or templates only affects future invoices. Previously issued invoices preserve their exact numbers, snapshots, and GST totals.
      </div>

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <form className="card" onSubmit={save}>
        <div className="card-head-row">
          <div>
            <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
              <FileText size={18} /> Invoice Defaults &amp; PDF Layout
            </h2>
            <p className="muted-note" style={{ marginTop: 4 }}>Configure numbering behavior, terms, optional field visibility, and PDF formatting.</p>
          </div>
          <button type="button" className="secondary" onClick={() => openAuthBlob('/api/settings/invoice/sample-pdf')}>
            Preview Sample PDF
          </button>
        </div>

        <div className="grid">
          <div>
            <div className="item">
              <label>
                Default Invoice Type
                <select disabled={!canEdit} value={form.invoice_type} onChange={(e) => setField('invoice_type', e.target.value)}>
                  <option value="CREDIT">Credit Invoice</option>
                  <option value="CASH">Cash Invoice</option>
                </select>
              </label>
              <label>
                Invoice Prefix
                <input disabled={!canEdit} value={form.invoice_prefix} onChange={(e) => setField('invoice_prefix', e.target.value)} />
              </label>
              <label>
                Starting / Next Number
                <input type="number" min={1} disabled={!canEdit} value={form.next_invoice_number} onChange={(e) => setField('next_invoice_number', Number(e.target.value))} />
              </label>
              <label>
                Number Padding (0-10)
                <input type="number" min={0} max={10} disabled={!canEdit} value={form.voucher_padding} onChange={(e) => setField('voucher_padding', Number(e.target.value))} />
              </label>
            </div>

            <div className="settings-check-row">
              <label htmlFor="fy-num">Financial-Year Based Numbering (e.g. GST/26-27/505)</label>
              <input id="fy-num" type="checkbox" disabled={!canEdit} checked={form.fy_numbering} onChange={(e) => setField('fy_numbering', e.target.checked)} />
            </div>
            <div className="settings-check-row">
              <label htmlFor="man-num">Allow Manual Override During Draft</label>
              <input id="man-num" type="checkbox" disabled={!canEdit} checked={form.manual_numbering} onChange={(e) => setField('manual_numbering', e.target.checked)} />
            </div>

            <div className="item" style={{ marginTop: 12 }}>
              <label>
                Default Payment Terms
                <input disabled={!canEdit} value={form.default_payment_terms} onChange={(e) => setField('default_payment_terms', e.target.value)} placeholder="e.g. Net 30 Days" />
              </label>
              <label>
                Default Due Days
                <input type="number" min={0} max={365} disabled={!canEdit} value={form.default_due_days} onChange={(e) => setField('default_due_days', Number(e.target.value))} />
              </label>
            </div>
            <label>Default Invoice Notes<textarea rows={2} disabled={!canEdit} value={form.default_notes} onChange={(e) => setField('default_notes', e.target.value)} /></label>
          </div>

          <div>
            <div className="item">
              <label>
                PDF Page Size
                <select disabled={!canEdit} value={form.pdf_page_size} onChange={(e) => setField('pdf_page_size', e.target.value)}>
                  <option value="A4">A4 (210 × 297 mm)</option>
                  <option value="LETTER">Letter (8.5 × 11 in)</option>
                  <option value="A5">A5 Compact</option>
                </select>
              </label>
              <label>
                Default Invoice Layout
                <select disabled={!canEdit} value={form.invoice_layout} onChange={(e) => setField('invoice_layout', e.target.value)}>
                  <option value="standard">Standard GST Layout</option>
                  <option value="compact">Compact Manufacturing</option>
                  <option value="detailed">Detailed Tax Breakdown</option>
                </select>
              </label>
              <label>
                PDF Filename Format
                <input disabled={!canEdit} value={form.pdf_filename_format} onChange={(e) => setField('pdf_filename_format', e.target.value)} placeholder="{number}" />
              </label>
            </div>

            <label>Invoice Footer Text<input disabled={!canEdit} value={form.invoice_footer} onChange={(e) => setField('invoice_footer', e.target.value)} placeholder="Subject to Vijayawada Jurisdiction" /></label>
            <label>Terms &amp; Conditions<textarea rows={2} disabled={!canEdit} value={form.terms} onChange={(e) => setField('terms', e.target.value)} /></label>

            <div className="settings-check-row">
              <label htmlFor="show-dc">Show DC No. &amp; Date Fields</label>
              <input id="show-dc" type="checkbox" disabled={!canEdit} checked={form.show_dc_fields} onChange={(e) => setField('show_dc_fields', e.target.checked)} />
            </div>
            <div className="settings-check-row">
              <label htmlFor="show-tr">Show Transport, LR &amp; Vehicle No.</label>
              <input id="show-tr" type="checkbox" disabled={!canEdit} checked={form.show_transport_fields} onChange={(e) => setField('show_transport_fields', e.target.checked)} />
            </div>
            <div className="settings-check-row">
              <label htmlFor="show-bk">Show Bank Details on PDF</label>
              <input id="show-bk" type="checkbox" disabled={!canEdit} checked={form.show_bank_details} onChange={(e) => setField('show_bank_details', e.target.checked)} />
            </div>
            <div className="settings-check-row">
              <label htmlFor="show-sig">Show Authorised Signatory Block</label>
              <input id="show-sig" type="checkbox" disabled={!canEdit} checked={form.show_signature} onChange={(e) => setField('show_signature', e.target.checked)} />
            </div>
          </div>
        </div>

        {canEdit && (
          <div className="actions row-gap">
            <button type="submit" className="primary">Save Invoice Configuration</button>
            <button type="button" className="secondary" onClick={() => { setForm(bundle.invoice); onDirtyChange(false); }}>Cancel</button>
          </div>
        )}
      </form>

      <div className="grid">
        <div className="card">
          <h2 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <FileCheck size={18} /> Invoice Template (Custom PDF / Default)
          </h2>
          <p className="muted-note">
            {tmpl.uploaded
              ? `Active custom PDF template: ${tmpl.filename}`
              : 'Using Solution Ultimate built-in A4 Tax Invoice layout.'}
          </p>
          {canEdit && (
            <form onSubmit={uploadTemplate}>
              <label>
                Upload Custom Invoice Template PDF
                <input name="template" required type="file" accept="application/pdf" />
              </label>
              <div className="row-gap">
                <button type="submit" className="primary"><Upload size={14} /> Upload Template</button>
                {tmpl.uploaded && (
                  <button type="button" className="plain" onClick={removeTemplate}>
                    <Trash2 size={14} /> Revert to Default
                  </button>
                )}
              </div>
            </form>
          )}
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>Multiple Invoice Voucher Series</h2>
          {canEdit && (
            <form onSubmit={saveSeries} style={{ marginBottom: 14 }}>
              <div className="item">
                <label>Prefix<input required value={vsForm.prefix} onChange={(e) => setVsForm({ ...vsForm, prefix: e.target.value })} /></label>
                <label>
                  Financial Year
                  <select value={vsForm.financial_year} onChange={(e) => setVsForm({ ...vsForm, financial_year: e.target.value })}>
                    {fys.map((f) => <option key={f.short} value={f.short}>{f.short} ({f.label})</option>)}
                  </select>
                </label>
                <label>Start No.<input required type="number" min={1} value={vsForm.starting_number} onChange={(e) => setVsForm({ ...vsForm, starting_number: e.target.value })} /></label>
                <label>Padding<input required type="number" min={0} max={10} value={vsForm.padding} onChange={(e) => setVsForm({ ...vsForm, padding: e.target.value })} /></label>
              </div>
              <button type="submit" className="secondary">Add / Update Invoice Series</button>
            </form>
          )}
          <table>
            <thead>
              <tr><th>Prefix</th><th>FY</th><th>Next</th><th>Padding</th><th>Active</th></tr>
            </thead>
            <tbody>
              {invSeries.length === 0 && <tr><td colSpan={5}>Default GST series will auto-initialize on first invoice.</td></tr>}
              {invSeries.map((s) => (
                <tr key={s.id}>
                  <td><strong>{s.prefix}</strong></td>
                  <td>{s.financial_year}</td>
                  <td>{s.next_number}</td>
                  <td>{s.padding}</td>
                  <td>{s.active ? 'Yes' : 'No'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
