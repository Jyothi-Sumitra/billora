import React, { useEffect, useState } from 'react';
import { Percent } from 'lucide-react';
import { api } from '../../services/api';
import { SettingsBundle } from './types';

interface Props {
  bundle: SettingsBundle;
  onSaved: () => Promise<void>;
  onDirtyChange: (dirty: boolean) => void;
}

export function TaxSettingsSection({ bundle, onSaved, onDirtyChange }: Props) {
  const [form, setForm] = useState(bundle.tax);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const canEdit = bundle.user.role === 'DEVELOPER' || bundle.user.role === 'ADMIN';

  useEffect(() => {
    setForm(bundle.tax);
    onDirtyChange(false);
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
      await api('/api/settings/tax', {
        method: 'PUT',
        body: JSON.stringify({
          gst_registration_type: form.gst_registration_type,
          default_gst_rate: Number(form.default_gst_rate),
          default_hsn_code: form.default_hsn_code || null,
          default_place_of_supply: form.default_place_of_supply || null,
          tax_inclusive_pricing: form.tax_inclusive_pricing,
          reverse_charge_applicable: form.reverse_charge_applicable,
          rounding_mode: form.rounding_mode,
          gst_invoice_format: form.gst_invoice_format,
        }),
      });
      onDirtyChange(false);
      setMsg('Tax & GST settings updated.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div className="card">
      <div className="card-head-row">
        <div>
          <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Percent size={18} /> Tax &amp; GST Configuration
          </h2>
          <p className="muted-note" style={{ marginTop: 4 }}>
            Indian GST slabs (CGST + SGST for intra-state, IGST for inter-state), HSN defaults, rounding, and pricing rules.
          </p>
        </div>
        <span className="badge badge-invoice">GSTIN: {bundle.tax.gstin || 'Unregistered'}</span>
      </div>

      <div className="classification-preview preview-info" style={{ marginBottom: 14 }}>
        CGST/SGST (50/50 split when supplier &amp; customer state codes match) and IGST (100% when state codes differ) stay consistent with the invoice calculation engine and never recalculate historical invoices.
      </div>

      {msg && <p className="notice">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <form onSubmit={save}>
        <div className="grid">
          <div>
            <label>
              GST Registration Type
              <select disabled={!canEdit} value={form.gst_registration_type} onChange={(e) => setField('gst_registration_type', e.target.value)}>
                <option value="REGULAR">Regular Taxpayer (GST Invoice)</option>
                <option value="COMPOSITION">Composition Scheme</option>
                <option value="SEZ">SEZ Developer / Unit</option>
                <option value="UNREGISTERED">Unregistered / Exempt</option>
              </select>
            </label>
            <div className="item">
              <label>
                Default GST Rate (%)
                <select disabled={!canEdit} value={String(form.default_gst_rate)} onChange={(e) => setField('default_gst_rate', Number(e.target.value))}>
                  {[0, 5, 12, 18, 28].map((r) => <option key={r} value={String(r)}>{r}% GST (CGST {r / 2}% + SGST {r / 2}% / IGST {r}%)</option>)}
                </select>
              </label>
              <label>
                Default HSN / SAC Code
                <input disabled={!canEdit} value={form.default_hsn_code} onChange={(e) => setField('default_hsn_code', e.target.value)} placeholder="e.g. 4901 / 8471" />
              </label>
            </div>
            <label>
              Default Place of Supply
              <input disabled={!canEdit} value={form.default_place_of_supply} onChange={(e) => setField('default_place_of_supply', e.target.value)} placeholder="State / City" />
            </label>
          </div>

          <div>
            <div className="item">
              <label>
                GST Invoice Format
                <select disabled={!canEdit} value={form.gst_invoice_format} onChange={(e) => setField('gst_invoice_format', e.target.value)}>
                  <option value="TAX_INVOICE">Tax Invoice (B2B / B2C)</option>
                  <option value="BILL_OF_SUPPLY">Bill of Supply</option>
                  <option value="EXPORT_INVOICE">Export / LUT Invoice</option>
                </select>
              </label>
              <label>
                Tax Rounding Preference
                <select disabled={!canEdit} value={form.rounding_mode} onChange={(e) => setField('rounding_mode', e.target.value)}>
                  <option value="ROUND_HALF_UP">Standard Half-Up (₹ 0.01 Paise)</option>
                  <option value="ROUND_HALF_EVEN">Banker's Rounding (Half-Even)</option>
                  <option value="ROUND_NEAREST_RUPEE">Nearest Whole Rupee</option>
                </select>
              </label>
            </div>

            <div className="settings-check-row">
              <label htmlFor="tax-incl">Tax-Inclusive Rate Entry (for new draft invoices)</label>
              <input id="tax-incl" type="checkbox" disabled={!canEdit} checked={form.tax_inclusive_pricing} onChange={(e) => setField('tax_inclusive_pricing', e.target.checked)} />
            </div>
            <div className="settings-check-row">
              <label htmlFor="rcm-flag">Reverse Charge Mechanism (RCM) Applicable by Default</label>
              <input id="rcm-flag" type="checkbox" disabled={!canEdit} checked={form.reverse_charge_applicable} onChange={(e) => setField('reverse_charge_applicable', e.target.checked)} />
            </div>
          </div>
        </div>

        {canEdit && (
          <div className="actions row-gap">
            <button type="submit" className="primary">Save Tax &amp; GST Settings</button>
            <button type="button" className="secondary" onClick={() => { setForm(bundle.tax); onDirtyChange(false); }}>Cancel</button>
          </div>
        )}
      </form>
    </div>
  );
}
