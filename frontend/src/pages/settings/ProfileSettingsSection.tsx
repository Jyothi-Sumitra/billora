import React, { useEffect, useState } from 'react';
import { Building2, Eye, EyeOff, Trash2, Upload } from 'lucide-react';
import { API, api, authHeaders, fetchProtectedImageUrl } from '../../services/api';
import { SettingsBundle } from './types';

interface Props {
  bundle: SettingsBundle;
  onSaved: () => Promise<void>;
  onDirtyChange: (dirty: boolean) => void;
}

const GSTIN_REGEX = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

export function ProfileSettingsSection({ bundle, onSaved, onDirtyChange }: Props) {
  const [form, setForm] = useState(bundle.profile);
  const [showAcct, setShowAcct] = useState(false);
  const [logoUrl, setLogoUrl] = useState<string | null>(null);
  const [sigUrl, setSigUrl] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const canEdit = bundle.user.role === 'DEVELOPER' || bundle.user.role === 'ADMIN';

  const loadAssets = async (hasLogo: boolean, hasSig: boolean) => {
    setLogoUrl(hasLogo ? await fetchProtectedImageUrl(`/api/settings/logo?t=${Date.now()}`) : null);
    setSigUrl(hasSig ? await fetchProtectedImageUrl(`/api/settings/signature?t=${Date.now()}`) : null);
  };

  useEffect(() => {
    setForm(bundle.profile);
    onDirtyChange(false);
    void loadAssets(bundle.profile.has_logo, bundle.profile.has_signature);
  }, [bundle]);

  const update = (k: keyof typeof form, v: string) => {
    setForm((prev) => ({ ...prev, [k]: v }));
    onDirtyChange(true);
  };

  const gstinValid = !form.gstin.trim() || GSTIN_REGEX.test(form.gstin.trim().toUpperCase());

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    if (!gstinValid) {
      setErr('GSTIN must follow the 15-character Indian format (e.g. 37AVIPV0643F1ZF).');
      return;
    }
    setSaving(true);
    try {
      await api('/api/settings/profile', {
        method: 'PUT',
        body: JSON.stringify({
          name: form.name,
          gstin: form.gstin || null,
          registration_details: form.registration_details || null,
          business_type: form.business_type || 'Manufacturing',
          address: form.address,
          city: form.city || null,
          state: form.state,
          state_code: form.state_code,
          pincode: form.pincode || null,
          phone: form.phone || null,
          email: form.email || null,
          website: form.website || null,
          bank_name: form.bank_name || null,
          account_number: form.account_number || null,
          account_holder_name: form.account_holder_name || null,
          ifsc_code: form.ifsc_code || null,
          branch: form.branch || null,
          terms: form.terms || null,
        }),
      });
      onDirtyChange(false);
      setMsg('Business profile saved to PostgreSQL.');
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const uploadAsset = async (kind: 'logo' | 'signature', file: File) => {
    setMsg('');
    setErr('');
    const fd = new FormData();
    fd.append('file', file);
    try {
      const res = await fetch(`${API}/api/settings/${kind}`, {
        method: 'POST',
        headers: authHeaders(),
        body: fd,
      });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.detail || 'Upload failed');
      setMsg(`${kind === 'logo' ? 'Business logo' : 'Authorised signature'} uploaded.`);
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const removeAsset = async (kind: 'logo' | 'signature') => {
    setMsg('');
    setErr('');
    try {
      await api(`/api/settings/${kind}`, { method: 'DELETE' });
      setMsg(`${kind === 'logo' ? 'Business logo' : 'Authorised signature'} removed.`);
      await onSaved();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="card">
        <div className="card-head-row">
          <div>
            <h2 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
              <Building2 size={18} /> Business Profile &amp; Branding
            </h2>
            <p className="muted-note" style={{ marginTop: 4 }}>
              Official identity, Indian GST registration details, bank coordinates, and assets used on invoices and statements.
            </p>
          </div>
          {!canEdit && <span className="badge badge-muted">Read-Only ({bundle.user.role})</span>}
        </div>

        {msg && <p className="notice">{msg}</p>}
        {err && <p className="error">{err}</p>}

        <form onSubmit={save}>
          <div className="grid">
            <div>
              <h3 style={{ marginTop: 0 }}>Business Details</h3>
              <label>
                Business Name *
                <input required disabled={!canEdit} value={form.name} onChange={(e) => update('name', e.target.value)} />
              </label>
              <div className="item">
                <label>
                  Business Type
                  <select disabled={!canEdit} value={form.business_type} onChange={(e) => update('business_type', e.target.value)}>
                    <option value="Manufacturing">Manufacturing</option>
                    <option value="Wholesale & Distribution">Wholesale &amp; Distribution</option>
                    <option value="Trading">Trading / Retail</option>
                    <option value="Services">Services / Consulting</option>
                    <option value="Healthcare">Healthcare / Pharmaceuticals</option>
                  </select>
                </label>
                <label>
                  GSTIN (15-Char)
                  <input
                    disabled={!canEdit}
                    maxLength={15}
                    value={form.gstin}
                    onChange={(e) => update('gstin', e.target.value.toUpperCase())}
                    placeholder="37AVIPV0643F1ZF"
                  />
                  {!gstinValid && <small style={{ color: '#b42318' }}>Invalid Indian GSTIN format</small>}
                </label>
              </div>
              <label>
                Registration Details (Udyam / MSME / CIN / PAN)
                <input
                  disabled={!canEdit}
                  value={form.registration_details}
                  onChange={(e) => update('registration_details', e.target.value)}
                  placeholder="e.g. UDYAM-AP-00-0012345 · PAN: AVIPV0643F"
                />
              </label>
              <label>
                Street Address *
                <textarea required rows={2} disabled={!canEdit} value={form.address} onChange={(e) => update('address', e.target.value)} />
              </label>
              <div className="item">
                <label>City<input disabled={!canEdit} value={form.city} onChange={(e) => update('city', e.target.value)} /></label>
                <label>State *<input required disabled={!canEdit} value={form.state} onChange={(e) => update('state', e.target.value)} /></label>
                <label>State Code *<input required disabled={!canEdit} pattern="[0-9]{2}" maxLength={2} value={form.state_code} onChange={(e) => update('state_code', e.target.value)} /></label>
                <label>PIN Code<input disabled={!canEdit} pattern="[1-9][0-9]{5}" maxLength={6} value={form.pincode} onChange={(e) => update('pincode', e.target.value)} /></label>
              </div>
              <div className="item">
                <label>Phone<input disabled={!canEdit} value={form.phone} onChange={(e) => update('phone', e.target.value)} /></label>
                <label>Email<input type="email" disabled={!canEdit} value={form.email} onChange={(e) => update('email', e.target.value)} /></label>
                <label>Website<input disabled={!canEdit} value={form.website} onChange={(e) => update('website', e.target.value)} placeholder="https://..." /></label>
              </div>
            </div>

            <div>
              <h3 style={{ marginTop: 0 }}>Bank Details &amp; Terms</h3>
              <label>Bank Name<input disabled={!canEdit} value={form.bank_name} onChange={(e) => update('bank_name', e.target.value)} /></label>
              <label>Account Holder Name<input disabled={!canEdit} value={form.account_holder_name} onChange={(e) => update('account_holder_name', e.target.value)} /></label>
              <label>
                Bank Account Number
                <div style={{ display: 'flex', gap: 8, marginTop: 6 }}>
                  <input
                    style={{ marginTop: 0 }}
                    type={showAcct ? 'text' : 'password'}
                    disabled={!canEdit}
                    value={form.account_number}
                    onChange={(e) => update('account_number', e.target.value)}
                  />
                  <button type="button" className="secondary" onClick={() => setShowAcct((v) => !v)} title="Show/Hide Account Number">
                    {showAcct ? <EyeOff size={15} /> : <Eye size={15} />}
                  </button>
                </div>
              </label>
              <div className="item">
                <label>IFSC Code<input disabled={!canEdit} maxLength={11} value={form.ifsc_code} onChange={(e) => update('ifsc_code', e.target.value.toUpperCase())} /></label>
                <label>Branch<input disabled={!canEdit} value={form.branch} onChange={(e) => update('branch', e.target.value)} /></label>
              </div>
              <label>
                Default Invoice Terms &amp; Conditions
                <textarea rows={3} disabled={!canEdit} value={form.terms} onChange={(e) => update('terms', e.target.value)} />
              </label>

              <h3>Logo &amp; Authorised Signature</h3>
              <div className="settings-asset-box">
                {logoUrl ? <img src={logoUrl} alt="Business Logo" className="settings-asset-img" /> : <span className="muted-note">No logo uploaded</span>}
                <div className="row-gap">
                  {canEdit && (
                    <label className="secondary" style={{ margin: 0, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                      <Upload size={14} /> {logoUrl ? 'Replace Logo' : 'Upload Logo'}
                      <input type="file" hidden accept="image/png,image/jpeg,image/webp" onChange={(e) => e.target.files?.[0] && void uploadAsset('logo', e.target.files[0])} />
                    </label>
                  )}
                  {canEdit && logoUrl && (
                    <button type="button" className="plain" onClick={() => void removeAsset('logo')}>
                      <Trash2 size={14} /> Remove
                    </button>
                  )}
                </div>
              </div>

              <div className="settings-asset-box">
                {sigUrl ? <img src={sigUrl} alt="Signature" className="settings-asset-img" /> : <span className="muted-note">No signature uploaded</span>}
                <div className="row-gap">
                  {canEdit && (
                    <label className="secondary" style={{ margin: 0, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                      <Upload size={14} /> {sigUrl ? 'Replace Signature' : 'Upload Signature'}
                      <input type="file" hidden accept="image/png,image/jpeg,image/webp" onChange={(e) => e.target.files?.[0] && void uploadAsset('signature', e.target.files[0])} />
                    </label>
                  )}
                  {canEdit && sigUrl && (
                    <button type="button" className="plain" onClick={() => void removeAsset('signature')}>
                      <Trash2 size={14} /> Remove
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>

          {canEdit && (
            <div className="actions row-gap">
              <button type="submit" className="primary" disabled={saving}>
                {saving ? 'Saving...' : 'Save Business Profile'}
              </button>
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setForm(bundle.profile);
                  onDirtyChange(false);
                  setErr('');
                }}
              >
                Cancel Changes
              </button>
            </div>
          )}
        </form>
      </div>

      <div className="biz-preview-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            {logoUrl && <img src={logoUrl} alt="Preview Logo" className="settings-asset-img" />}
            <div>
              <strong style={{ fontSize: 16 }}>{form.name || 'Your Business Name'}</strong>
              <div className="muted-note" style={{ fontSize: 12.5 }}>
                {form.business_type} · GSTIN: {form.gstin || 'Not Set'} · {form.city ? `${form.city}, ` : ''}{form.state} ({form.state_code}) {form.pincode}
              </div>
              <div className="muted-note" style={{ fontSize: 12 }}>
                {form.phone || ''} {form.email ? `· ${form.email}` : ''} {form.website ? `· ${form.website}` : ''}
              </div>
            </div>
          </div>
          {sigUrl && (
            <div style={{ textAlign: 'right' }}>
              <img src={sigUrl} alt="Authorised Signatory" className="settings-asset-img" style={{ maxHeight: 44 }} />
              <div className="muted-note" style={{ fontSize: 11 }}>Authorised Signatory</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
