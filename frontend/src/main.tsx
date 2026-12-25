import React, { Suspense, lazy, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes, useNavigate, useParams } from 'react-router-dom';
import { Plus } from 'lucide-react';
import './styles.css';
import { API, api, authHeaders, openAuthBlob } from './services/api';
import { Customer, Product } from './types';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ProtectedRoute, RoleShell } from './layouts/RoleLayouts';
import { LoginPage, OnboardingPage, RegisterPage, ResetPasswordPage } from './pages/AuthPages';

const DashboardPage = lazy(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));
const CustomerAccountsPage = lazy(() => import('./pages/CustomerAccountsPage').then((m) => ({ default: m.CustomerAccountsPage })));
const InvoiceHistoryPage = lazy(() => import('./pages/InvoiceHistoryPage').then((m) => ({ default: m.InvoiceHistoryPage })));
const PaymentsPage = lazy(() => import('./pages/PaymentsPage').then((m) => ({ default: m.PaymentsPage })));
const AcceptInvitationPage = lazy(() => import('./pages/AcceptInvitationPage').then((m) => ({ default: m.AcceptInvitationPage })));
const DeveloperConsolePage = lazy(() => import('./pages/DeveloperConsolePage').then((m) => ({ default: m.DeveloperConsolePage })));
const SettingsPage = lazy(() => import('./pages/settings/SettingsPage').then((m) => ({ default: m.SettingsPage })));
const SubscriptionPage = lazy(() => import('./pages/SubscriptionPage').then((m) => ({ default: m.SubscriptionPage })));
const VoucherSettingsPage = lazy(() => import('./pages/VoucherSettingsPage').then((m) => ({ default: m.VoucherSettingsPage })));
const AIAdvisorPage = lazy(() => import('./pages/AIAdvisorPage').then((m) => ({ default: m.AIAdvisorPage })));

// Prevent mouse-wheel/trackpad scrolling from silently changing focused number inputs (e.g. payment amounts)
document.addEventListener(
  'wheel',
  () => {
    const active = document.activeElement as HTMLInputElement | null;
    if (active && active.tagName === 'INPUT' && active.type === 'number') {
      active.blur();
    }
  },
  { capture: true, passive: true }
);

function Shell({ children }: { children: React.ReactNode }) {
  return <RoleShell>{children}</RoleShell>;
}

function CreateInvoice() {
  const { invoiceId } = useParams();
  const navigate = useNavigate();
  const [draftId, setDraftId] = useState<number | null>(invoiceId ? Number(invoiceId) : null);
  const [editingStatus, setEditingStatus] = useState<'draft' | 'issued' | 'cancelled' | null>(null);
  const [editingNumber, setEditingNumber] = useState<string | null>(null);
  const [products, setProducts] = useState<Product[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customer, setCustomer] = useState('');
  const [issueDate, setIssueDate] = useState(new Date().toISOString().slice(0, 10));
  const [placeOfSupply, setPlaceOfSupply] = useState('');
  const [dcNumber, setDcNumber] = useState('');
  const [transport, setTransport] = useState('');
  const [vehicleNumber, setVehicleNumber] = useState('');
  const [rows, setRows] = useState([
    { product_id: '', desc_mode: 'custom', description: '', quantity: '1', rate: '' },
  ]);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    setDraftId(invoiceId ? Number(invoiceId) : null);
    if (!invoiceId) {
      setEditingStatus(null);
      setEditingNumber(null);
    }
  }, [invoiceId]);

  useEffect(() => {
    api<Product[]>('/api/products').then((prods) => {
      setProducts(prods);
      if (invoiceId) {
        api<any>(`/api/invoices/${invoiceId}`)
          .then((inv) => {
            if (inv.status === 'cancelled') {
              setEditingStatus('cancelled');
              setEditingNumber(inv.number || null);
              setError('Cancelled invoices cannot be edited.');
              return;
            }
            setEditingStatus(inv.status);
            setEditingNumber(inv.number || null);
            setCustomer(inv.customer_id ? String(inv.customer_id) : '');
            setIssueDate(inv.issue_date || new Date().toISOString().slice(0, 10));
            setPlaceOfSupply(inv.place_of_supply || '');
            setDcNumber(inv.dc_number || '');
            setTransport(inv.transport || '');
            setVehicleNumber(inv.vehicle_number || '');
            if (Array.isArray(inv.items) && inv.items.length > 0) {
              setRows(
                inv.items.map((it: any) => {
                  let snapName = '';
                  try {
                    snapName = JSON.parse(it.product_snapshot || '{}')?.name || '';
                  } catch {}
                  const matchedProd = prods.find((p) => p.name === snapName || p.hsn_code === it.hsn_code);
                  return {
                    product_id: matchedProd ? String(matchedProd.id) : '',
                    desc_mode: 'custom',
                    description: it.description || '',
                    quantity: String(it.quantity || '1'),
                    rate: String(it.rate || ''),
                  };
                }),
              );
            }
          })
          .catch((e) => setError((e as Error).message));
      }
    }).catch(() => {});
    api<Customer[]>(invoiceId ? '/api/customers?include_inactive=true' : '/api/customers?active_only=true').then(setCustomers).catch(() => {});
  }, [invoiceId]);

  const change = (i: number, k: string, v: string) =>
    setRows((r) => r.map((x, n) => (n === i ? { ...x, [k]: v } : x)));

  const buildPayload = () => ({
    customer_id: +customer,
    issue_date: issueDate || null,
    place_of_supply: placeOfSupply || null,
    dc_number: dcNumber || null,
    transport: transport || null,
    vehicle_number: vehicleNumber || null,
    items: rows.map((x) => {
      const prod = products.find((p) => p.id === +x.product_id);
      const useProdDesc = (x.desc_mode || 'custom') === 'product';
      return {
        product_id: x.product_id ? +x.product_id : null,
        description: useProdDesc ? (prod?.description || prod?.name || '') : (x.description || '').trim(),
        use_product_description: useProdDesc,
        quantity: +x.quantity,
        rate: x.rate ? +x.rate : null,
      };
    }),
  });

  const saveDraftOnly = async () => {
    setMessage('');
    setError('');
    if (!customer) {
      setError('Please select a customer before saving a draft.');
      return;
    }
    try {
      const payload = buildPayload();
      if (draftId) {
        await api(`/api/invoices/${draftId}`, { method: 'PUT', body: JSON.stringify(payload) });
        setMessage(`Draft invoice #${draftId} updated.`);
      } else {
        const created = await api<{ id: number }>('/api/invoices', { method: 'POST', body: JSON.stringify(payload) });
        setDraftId(created.id);
        setMessage(`Saved as draft invoice #${created.id}. You can continue editing or issue it.`);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage('');
    setError('');
    try {
      const payload = buildPayload();
      let targetId = draftId;
      if (targetId && editingStatus === 'issued') {
        const updated = await api<{ number: string; grand_total: string }>(`/api/invoices/${targetId}`, {
          method: 'PUT',
          body: JSON.stringify(payload),
        });
        setMessage(`Invoice ${updated.number} updated and regenerated (₹${Number(updated.grand_total).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}). Party Ledger debit synced.`);
        setTimeout(() => navigate('/invoices'), 900);
        return;
      }
      if (targetId) {
        await api(`/api/invoices/${targetId}`, { method: 'PUT', body: JSON.stringify(payload) });
      } else {
        const d = await api<{ id: number }>('/api/invoices', { method: 'POST', body: JSON.stringify(payload) });
        targetId = d.id;
      }
      const issued = await api(`/api/invoices/${targetId}/issue`, { method: 'POST' });
      setDraftId(null);
      setEditingStatus(null);
      setEditingNumber(null);
      setMessage(`Invoice ${issued.number} issued (${issued.voucher_type}). Debit transaction posted to customer ledger.`);
      if (invoiceId) {
        setTimeout(() => navigate('/invoices'), 900);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <Shell>
      <header>
        <div>
          <h1>
            {editingStatus === 'issued' && editingNumber
              ? `Edit invoice ${editingNumber}`
              : draftId
                ? `Edit draft invoice #${draftId}`
                : 'Create invoice'}
          </h1>
          <p>
            {editingStatus === 'issued'
              ? 'Changes are saved and regenerated under the exact same invoice number, and the Party Ledger debit entry updates automatically.'
              : 'Save drafts to refine later, or issue immediately to assign the voucher series and post a Debit entry.'}
          </p>
        </div>
      </header>
      <form className="card" onSubmit={submit}>
        {error && <div className="error">{error}</div>}
        <div className="item">
          <label>
            Customer
            <select
              required
              value={customer}
              onChange={(e) => {
                setCustomer(e.target.value);
                const c = customers.find((x) => String(x.id) === e.target.value);
                if (c && !placeOfSupply) setPlaceOfSupply(c.state);
              }}
            >
              <option value="">Select customer</option>
              {customers.map((c) => (
                <option value={c.id} key={c.id}>{c.company_name} · {c.state}{c.area ? ` (${c.area})` : ''}</option>
              ))}
            </select>
          </label>
          <label>
            Invoice Date
            <input type="date" required value={issueDate} onChange={(e) => setIssueDate(e.target.value)} />
          </label>
          <label>
            Place of Supply
            <input value={placeOfSupply} onChange={(e) => setPlaceOfSupply(e.target.value)} placeholder="State / City" />
          </label>
        </div>

        <div className="item">
          <label>DC No.<input value={dcNumber} onChange={(e) => setDcNumber(e.target.value)} /></label>
          <label>Transport<input value={transport} onChange={(e) => setTransport(e.target.value)} /></label>
          <label>Vehicle No.<input value={vehicleNumber} onChange={(e) => setVehicleNumber(e.target.value)} /></label>
        </div>

        <h2>Items</h2>
        {rows.map((r, i) => {
          const selectedProd = products.find((x) => x.id === +r.product_id);
          const prodDescText = selectedProd ? (selectedProd.description || selectedProd.name) : '';
          return (
            <div className="invoice-item-row" key={i}>
              <select
                required
                value={r.product_id}
                onChange={(e) => {
                  const p = products.find((x) => x.id === +e.target.value);
                  setRows((prev) =>
                    prev.map((row, idx) =>
                      idx === i
                        ? {
                            ...row,
                            product_id: e.target.value,
                            rate: p ? String(p.default_rate) : row.rate,
                          }
                        : row
                    )
                  );
                }}
              >
                <option value="">Select Product</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>

              <select
                value={r.desc_mode || 'custom'}
                onChange={(e) => change(i, 'desc_mode', e.target.value)}
              >
                <option value="custom">Custom description</option>
                <option value="product">Existing product description</option>
              </select>

              {(r.desc_mode || 'custom') === 'custom' ? (
                <input
                  required
                  value={r.description || ''}
                  onChange={(e) => change(i, 'description', e.target.value)}
                  placeholder="Enter description of goods"
                />
              ) : (
                <input
                  readOnly
                  value={prodDescText}
                  placeholder="Select a product to use its description"
                />
              )}

              <input required type="number" min="0.001" step="0.001" value={r.quantity} onChange={(e) => change(i, 'quantity', e.target.value)} placeholder="Qty" />
              <input type="number" min="0" step="0.01" value={r.rate} onChange={(e) => change(i, 'rate', e.target.value)} placeholder="Rate" />
              {rows.length > 1 && (
                <button type="button" className="plain" onClick={() => setRows(rows.filter((_, n) => n !== i))}>
                  Remove
                </button>
              )}
            </div>
          );
        })}
        <button
          type="button"
          className="secondary"
          onClick={() => setRows([...rows, { product_id: '', desc_mode: 'custom', description: '', quantity: '1', rate: '' }])}
        >
          <Plus size={16} /> Add item
        </button>
        <div className="actions row-gap">
          {editingStatus !== 'issued' && (
            <button type="button" className="secondary" onClick={() => void saveDraftOnly()}>
              {draftId ? 'Update draft' : 'Save as draft'}
            </button>
          )}
          <button type="submit" className="primary" disabled={editingStatus === 'cancelled'}>
            {editingStatus === 'issued' ? 'Save & regenerate invoice' : 'Generate & issue invoice'}
          </button>
          {editingStatus === 'issued' && draftId && (
            <button type="button" className="secondary" onClick={() => openAuthBlob(`/api/invoices/${draftId}/pdf`)}>
              Preview PDF
            </button>
          )}
        </div>
        {message && <p className="notice">{message}</p>}
      </form>
    </Shell>
  );
}

function Catalogue({ kind }: { kind: 'products' | 'customers' }) {
  const product = kind === 'products';
  const { hasPermission } = useAuth();
  const [items, setItems] = useState<any[]>([]);
  const [notice, setNotice] = useState('');
  const [listError, setListError] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [editingId, setEditingId] = useState<number | null>(null);
  const canSubmitForm = product
    ? hasPermission('products.manage')
    : (editingId ? hasPermission('customers.update') : hasPermission('customers.create'));
  const canEditRow = product ? hasPermission('products.manage') : hasPermission('customers.update');
  const canDeleteCustomer = !product && hasPermission('customers.delete');
  const blank = () =>
    product
      ? { name: '', description: '', hsn_code: '', product_type: 'Goods', unit: 'Nos', default_rate: '', gst_rate: '18' }
      : { company_name: '', billing_address: '', gstin: '', state: 'Andhra Pradesh', state_code: '37', area: '', phone: '', email: '' };
  const [form, setForm] = useState<any>(blank());
  const load = () => api('/api/' + kind).then(setItems).catch((e) => setListError(e.message));
  useEffect(() => {
    setEditingId(null);
    setConfirmDeleteId(null);
    setForm(blank());
    setNotice('');
    setListError('');
    void load();
  }, [kind]);
  const set = (k: string, v: string) => setForm((x: any) => ({ ...x, [k]: v }));

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice('');
    setListError('');
    try {
      const body = product
        ? { ...form, default_rate: Number(form.default_rate), gst_rate: Number(form.gst_rate) }
        : { ...form, area: form.area || null, gstin: form.gstin || null, phone: form.phone || null, email: form.email || null };
      if (editingId) {
        await api(`/api/${kind}/${editingId}`, { method: 'PUT', body: JSON.stringify(body) });
        setNotice(product ? 'Product updated.' : 'Customer updated.');
      } else {
        await api('/api/' + kind, { method: 'POST', body: JSON.stringify(body) });
        setNotice(product ? 'Product saved.' : 'Customer saved. You can now select them on an invoice or open their account.');
      }
      setEditingId(null);
      setForm(blank());
      void load();
    } catch (e) {
      setListError((e as Error).message);
    }
  };

  const toggleActive = async (c: Customer) => {
    setNotice('');
    setListError('');
    try {
      const action = c.active ? 'deactivate' : 'activate';
      await api(`/api/customers/${c.id}/${action}`, { method: 'POST' });
      setNotice(`Customer ${c.company_name} ${c.active ? 'deactivated (historical records preserved)' : 'reactivated'}.`);
      void load();
    } catch (e) {
      setListError((e as Error).message);
    }
  };

  const removeCustomer = async (c: Customer) => {
    setNotice('');
    setListError('');
    try {
      await api(`/api/customers/${c.id}`, { method: 'DELETE' });
      setConfirmDeleteId(null);
      setNotice(`Customer ${c.company_name} deleted.`);
      if (editingId === c.id) {
        setEditingId(null);
        setForm(blank());
      }
      void load();
    } catch (e) {
      setConfirmDeleteId(null);
      setListError((e as Error).message);
    }
  };

  return (
    <Shell>
      <header>
        <div>
          <h1>{product ? 'Product catalogue' : 'Customer catalogue'}</h1>
          <p>Add information once, manage area/status, and open customer accounts.</p>
        </div>
      </header>
      <div className="grid">
        {canSubmitForm && (
          <form className="card" onSubmit={save}>
          <h2>{editingId ? 'Edit' : 'Add'} {product ? 'product' : 'customer'}</h2>
          {product ? (
            <>
              <label>Product name<input required value={form.name} onChange={(e) => set('name', e.target.value)} /></label>
              <label>Description / specification<textarea value={form.description || ''} onChange={(e) => set('description', e.target.value)} /></label>
              <div className="item">
                <label>HSN code<input value={form.hsn_code || ''} onChange={(e) => set('hsn_code', e.target.value)} /></label>
                <label>Unit<input required value={form.unit} onChange={(e) => set('unit', e.target.value)} /></label>
              </div>
              <div className="item">
                <label>Default rate (₹)<input required type="number" min="0" step="0.01" value={form.default_rate} onChange={(e) => set('default_rate', e.target.value)} /></label>
                <label>GST rate (%)<input required type="number" min="0" max="100" step="0.01" value={form.gst_rate} onChange={(e) => set('gst_rate', e.target.value)} /></label>
              </div>
            </>
          ) : (
            <>
              <label>Company / customer name<input required value={form.company_name} onChange={(e) => set('company_name', e.target.value)} /></label>
              <label>Billing address<textarea required value={form.billing_address} onChange={(e) => set('billing_address', e.target.value)} /></label>
              <div className="item">
                <label>Area / Location<input value={form.area || ''} onChange={(e) => set('area', e.target.value)} placeholder="e.g. VIJAYAWADA" /></label>
                <label>State<input required value={form.state} onChange={(e) => set('state', e.target.value)} /></label>
                <label>State code<input required pattern="[0-9]{2}" value={form.state_code} onChange={(e) => set('state_code', e.target.value)} /></label>
              </div>
              <label>GSTIN<input value={form.gstin || ''} onChange={(e) => set('gstin', e.target.value)} /></label>
              <label>Phone<input value={form.phone || ''} onChange={(e) => set('phone', e.target.value)} /></label>
              <label>Email<input type="email" value={form.email || ''} onChange={(e) => set('email', e.target.value)} /></label>
            </>
          )}
          <div className="row-gap">
            <button className="primary">{editingId ? 'Update' : 'Save'} {product ? 'product' : 'customer'}</button>
            {editingId && (
              <button type="button" className="secondary" onClick={() => { setEditingId(null); setForm(blank()); }}>
                Cancel
              </button>
            )}
          </div>
          {notice && <p className="notice">{notice}</p>}
        </form>
        )}
        <div className="card">
          <h2>Saved {product ? 'products' : 'customers'}</h2>
          {listError && <div className="error">{listError}</div>}
          {notice && <p className="notice">{notice}</p>}
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>{product ? 'Rate / GST' : 'Area / State'}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((x) => (
                <tr key={x.id}>
                  <td>
                    {x.name || x.company_name}{' '}
                    {!product && !x.active && <span className="badge badge-muted">Inactive</span>}
                    <br />
                    <small>{x.description || x.hsn_code || x.gstin || ''}</small>
                  </td>
                  <td>{product ? `₹ ${x.default_rate} / ${x.gst_rate}%` : `${x.area ? x.area + ' · ' : ''}${x.state}`}</td>
                  <td>
                    <div className="row-gap">
                      {canEditRow && (
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => {
                            setEditingId(x.id);
                            setForm(x);
                          }}
                        >
                          Edit
                        </button>
                      )}
                      {canDeleteCustomer && (
                        <>
                          <button type="button" className="link-btn" onClick={() => toggleActive(x)}>
                            {x.active ? 'Deactivate' : 'Activate'}
                          </button>
                          {confirmDeleteId === x.id ? (
                            <>
                              <button type="button" className="plain" style={{ padding: '4px 8px', fontSize: 12 }} onClick={() => removeCustomer(x)}>
                                Confirm Delete
                              </button>
                              <button type="button" className="link-btn" onClick={() => setConfirmDeleteId(null)}>
                                Cancel
                              </button>
                            </>
                          ) : (
                            <button type="button" className="link-btn" style={{ color: '#b42318' }} onClick={() => setConfirmDeleteId(x.id)}>
                              Delete
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Shell>
  );
}

function Template() {
  const [status, setStatus] = useState<any>();
  const [message, setMessage] = useState('');
  useEffect(() => {
    api('/api/business/template').then(setStatus).catch((e) => setMessage(e.message));
  }, []);
  const upload = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const file = (e.currentTarget.elements.namedItem('template') as HTMLInputElement).files?.[0];
    if (!file) return;
    try {
      const data = new FormData();
      data.append('file', file);
      const r = await fetch(API + '/api/business/template', { method: 'POST', headers: authHeaders(), body: data });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail);
      setStatus(d);
      setMessage(`Template ${d.filename} uploaded.`);
    } catch (e) {
      setMessage((e as Error).message);
    }
  };
  return (
    <Shell>
      <header>
        <div>
          <h1>Invoice template</h1>
          <p>Use Jobills’s default GST design or preserve a business-specific template.</p>
        </div>
      </header>
      <div className="card">
        <h2>{status?.uploaded ? 'Custom template active' : 'Jobills default template active'}</h2>
        <p>{status?.uploaded ? `Current file: ${status.filename}` : 'No template is required. Jobills will generate a professional GST invoice using its default layout.'}</p>
        <form onSubmit={upload}>
          <label>Upload an invoice template PDF<input name="template" required type="file" accept="application/pdf" /></label>
          <button className="primary">Upload template</button>
        </form>
        {message && <p className="notice">{message}</p>}
      </div>
    </Shell>
  );
}

function HomeRedirect() {
  const { user, loading, isSupportMode } = useAuth();
  if (!localStorage.getItem('token')) return <Navigate to="/login" replace />;
  if (loading) {
    return (
      <div className="card" style={{ margin: 32 }}>
        <p>Loading workspace...</p>
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  if (user.context_type === 'DEVELOPER' && !isSupportMode) return <Navigate to="/dev" replace />;
  return <Navigate to="/dashboard" replace />;
}

function App() {
  return (
    <Suspense fallback={<div className="card" style={{ margin: 24 }}><p className="muted-note">Loading page...</p></div>}>
      <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/onboarding" element={<OnboardingPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/accept-invitation" element={<AcceptInvitationPage />} />
      <Route path="/dev" element={<ProtectedRoute allowedRoles={['DEVELOPER']}><DeveloperConsolePage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/dashboard" element={<ProtectedRoute permission="dashboard.read"><DashboardPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/invoices/new" element={<ProtectedRoute permission="invoices.create"><CreateInvoice /></ProtectedRoute>} />
      <Route path="/invoices/:invoiceId/edit" element={<ProtectedRoute permission="invoices.create"><CreateInvoice /></ProtectedRoute>} />
      <Route path="/party-ledger" element={<ProtectedRoute permission="ledger.read"><CustomerAccountsPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/accounts" element={<ProtectedRoute permission="ledger.read"><CustomerAccountsPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/reports" element={<ProtectedRoute permission="reports.read"><CustomerAccountsPage Shell={RoleShell} defaultTab="outstanding" /></ProtectedRoute>} />
      <Route path="/ai-advisor" element={<ProtectedRoute permission="reports.read"><RoleShell><AIAdvisorPage /></RoleShell></ProtectedRoute>} />
      <Route path="/payments" element={<ProtectedRoute permission="payments.read"><PaymentsPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/subscription" element={<ProtectedRoute allowedRoles={['ADMIN']} permission="settings.manage"><SubscriptionPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/products" element={<ProtectedRoute permission="products.read"><Catalogue kind="products" /></ProtectedRoute>} />
      <Route path="/customers" element={<ProtectedRoute permission="customers.read"><Catalogue kind="customers" /></ProtectedRoute>} />
      <Route path="/settings" element={<ProtectedRoute allowedRoles={['ADMIN']} permission="settings.manage"><SettingsPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/settings/:category" element={<ProtectedRoute allowedRoles={['ADMIN']} permission="settings.manage"><SettingsPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/voucher-series" element={<ProtectedRoute allowedRoles={['ADMIN']} permission="settings.manage"><VoucherSettingsPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="/template" element={<ProtectedRoute allowedRoles={['ADMIN']} permission="settings.manage"><Template /></ProtectedRoute>} />
      <Route path="/invoices" element={<ProtectedRoute permission="invoices.read"><InvoiceHistoryPage Shell={RoleShell} /></ProtectedRoute>} />
      <Route path="*" element={<HomeRedirect />} />
      </Routes>
    </Suspense>
  );
}

createRoot(document.getElementById('root')!).render(
  <BrowserRouter>
    <AuthProvider>
      <App />
    </AuthProvider>
  </BrowserRouter>
);
