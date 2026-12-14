import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Link, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { BookOpen, BarChart3, FileText, LayoutDashboard, LogOut, Plus, Receipt, Settings, Users, Package, History as HistoryIcon, Upload } from 'lucide-react';
import './styles.css';
import { API, api, authHeaders, openAuthBlob } from './services/api';
import { Customer, Product } from './types';
import { DashboardPage } from './pages/DashboardPage';
import { CustomerAccountsPage } from './pages/CustomerAccountsPage';
import { PaymentsPage } from './pages/PaymentsPage';
import { VoucherSettingsPage } from './pages/VoucherSettingsPage';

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
  const nav = useNavigate();
  const loc = useLocation();
  const cls = (path: string) => (loc.pathname.startsWith(path) ? 'active-nav' : '');
  return (
    <div className="app">
      <aside className="no-print">
        <div className="brand">
          <img src="/favicon.png" alt="Billora" style={{ width: 26, height: 26, borderRadius: 6 }} /> Billora
        </div>
        <Link className={cls('/dashboard')} to="/dashboard"><LayoutDashboard size={16} /> Dashboard</Link>
        <Link className={cls('/invoices/new')} to="/invoices/new"><Plus size={16} /> Create Invoice</Link>
        <Link className={loc.pathname === '/invoices' ? 'active-nav' : ''} to="/invoices"><HistoryIcon size={16} /> Invoice History</Link>
        <Link className={cls('/customers')} to="/customers"><Users size={16} /> Customers</Link>
        <Link className={cls('/party-ledger') || cls('/accounts')} to="/party-ledger"><BookOpen size={16} /> Customer Accounts</Link>
        <Link className={cls('/payments')} to="/payments"><Receipt size={16} /> Payments & Vouchers</Link>
        <Link className={cls('/products')} to="/products"><Package size={16} /> Products</Link>
        <Link className={cls('/reports')} to="/reports"><BarChart3 size={16} /> Reports</Link>
        <Link className={cls('/settings')} to="/settings"><Settings size={16} /> Settings</Link>
        <Link className={cls('/template')} to="/template"><Upload size={16} /> Invoice Template</Link>
        <button onClick={() => { localStorage.clear(); nav('/login'); }}>
          <LogOut size={16} /> Sign out
        </button>
      </aside>
      <main>{children}</main>
    </div>
  );
}

function Login() {
  const nav = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const body = new URLSearchParams({ username: email, password });
      const r = await fetch(API + '/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body,
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail);
      localStorage.setItem('token', d.access_token);
      nav('/dashboard');
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <div className="auth">
      <form onSubmit={submit}>
        <h1>Billora</h1>
        <p>Sign in to manage GST invoices, vouchers, and customer accounts.</p>
        {error && <div className="error">{error}</div>}
        <label>Email<input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label>Password<input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        <button className="primary">Sign in</button>
        <p>New business? <Link to="/register">Register and configure it</Link></p>
      </form>
    </div>
  );
}

function Register() {
  const nav = useNavigate();
  const [form, setForm] = useState<any>({
    full_name: '',
    email: '',
    password: '',
    name: '',
    address: '',
    state: 'Andhra Pradesh',
    state_code: '37',
    invoice_prefix: 'GST',
    starting_invoice_number: 1,
  });
  const [error, setError] = useState('');
  const set = (k: string, v: string) => setForm((f: any) => ({ ...f, [k]: v }));
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const a = await api('/api/auth/register', {
        method: 'POST',
        headers: {},
        body: JSON.stringify({ full_name: form.full_name, email: form.email, password: form.password }),
      });
      localStorage.setItem('token', a.access_token);
      await api('/api/business', { method: 'POST', body: JSON.stringify(form) });
      nav('/dashboard');
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <div className="auth">
      <form onSubmit={submit}>
        <h1>Set up your business</h1>
        {error && <div className="error">{error}</div>}
        <label>Your name<input required value={form.full_name} onChange={(e) => set('full_name', e.target.value)} /></label>
        <label>Email<input required type="email" value={form.email} onChange={(e) => set('email', e.target.value)} /></label>
        <label>Password<input required type="password" minLength={8} value={form.password} onChange={(e) => set('password', e.target.value)} /></label>
        <label>Business name<input required value={form.name} onChange={(e) => set('name', e.target.value)} /></label>
        <label>Business address<textarea required value={form.address} onChange={(e) => set('address', e.target.value)} /></label>
        <div className="item">
          <label>State<input required value={form.state} onChange={(e) => set('state', e.target.value)} /></label>
          <label>State code<input required pattern="[0-9]{2}" value={form.state_code} onChange={(e) => set('state_code', e.target.value)} /></label>
        </div>
        <button className="primary">Create business</button>
      </form>
    </div>
  );
}

function CreateInvoice() {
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
    api<Product[]>('/api/products').then(setProducts).catch(() => {});
    api<Customer[]>('/api/customers?active_only=true').then(setCustomers).catch(() => {});
  }, []);

  const change = (i: number, k: string, v: string) =>
    setRows((r) => r.map((x, n) => (n === i ? { ...x, [k]: v } : x)));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage('');
    setError('');
    try {
      const d = await api('/api/invoices', {
        method: 'POST',
        body: JSON.stringify({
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
              product_id: +x.product_id,
              description: useProdDesc ? (prod?.description || prod?.name || '') : (x.description || '').trim(),
              use_product_description: useProdDesc,
              quantity: +x.quantity,
              rate: x.rate ? +x.rate : null,
            };
          }),
        }),
      });
      const issued = await api(`/api/invoices/${d.id}/issue`, { method: 'POST' });
      setMessage(`Invoice ${issued.number} issued (${issued.voucher_type}). Debit transaction posted to customer ledger.`);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <Shell>
      <header>
        <div>
          <h1>Create invoice</h1>
          <p>Issuing an invoice automatically assigns the configured voucher series and posts a Debit entry.</p>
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
        <div className="actions">
          <button className="primary">Generate & issue invoice</button>
        </div>
        {message && <p className="notice">{message}</p>}
      </form>
    </Shell>
  );
}

function Catalogue({ kind }: { kind: 'products' | 'customers' }) {
  const product = kind === 'products';
  const [items, setItems] = useState<any[]>([]);
  const [notice, setNotice] = useState('');
  const [listError, setListError] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [editingId, setEditingId] = useState<number | null>(null);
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
                      {!product && (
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
          <p>Use Billora’s default GST design or preserve a business-specific template.</p>
        </div>
      </header>
      <div className="card">
        <h2>{status?.uploaded ? 'Custom template active' : 'Billora default template active'}</h2>
        <p>{status?.uploaded ? `Current file: ${status.filename}` : 'No template is required. Billora will generate a professional GST invoice using its default layout.'}</p>
        <form onSubmit={upload}>
          <label>Upload an invoice template PDF<input name="template" required type="file" accept="application/pdf" /></label>
          <button className="primary">Upload template</button>
        </form>
        {message && <p className="notice">{message}</p>}
      </div>
    </Shell>
  );
}

function History() {
  const [items, setItems] = useState<any[]>([]);
  const [msg, setMsg] = useState('');
  const load = () => api('/api/invoices').then(setItems).catch(() => {});
  useEffect(() => { void load(); }, []);

  const cancelInv = async (x: any) => {
    const reason = window.prompt(`Enter cancellation reason for invoice ${x.number}:`);
    if (!reason) return;
    try {
      await api(`/api/invoices/${x.id}/cancel`, { method: 'POST', body: JSON.stringify({ reason }) });
      setMsg(`Invoice ${x.number} cancelled and reversal entry posted.`);
      void load();
    } catch (e) {
      setMsg((e as Error).message);
    }
  };

  return (
    <Shell>
      <header>
        <div>
          <h1>Invoice history</h1>
          <p>All issued invoices across financial years with payment allocation status.</p>
        </div>
      </header>
      {msg && <p className="notice">{msg}</p>}
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Number</th>
              <th>Customer</th>
              <th>FY</th>
              <th>Date</th>
              <th>Status</th>
              <th className="num">Total</th>
              <th className="num">Paid</th>
              <th className="num">Remaining</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((x) => (
              <tr key={x.id}>
                <td><strong>{x.number || 'Draft'}</strong></td>
                <td>{x.customer_name}</td>
                <td>{x.financial_year || '-'}</td>
                <td>{x.date}</td>
                <td><span className={`badge ${x.status === 'cancelled' ? 'badge-muted' : 'badge-invoice'}`}>{x.status}</span></td>
                <td className="num">₹ {x.total}</td>
                <td className="num">₹ {x.paid_amount}</td>
                <td className="num">₹ {x.remaining_balance}</td>
                <td>
                  <div className="row-gap">
                    <button className="secondary" onClick={() => openAuthBlob(`/api/invoices/${x.id}/pdf`)}>Preview PDF</button>
                    {x.status === 'issued' && Number(x.paid_amount) === 0 && (
                      <button className="plain" onClick={() => cancelInv(x)}>Cancel</button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Shell>
  );
}

function App() {
  const hasToken = Boolean(localStorage.getItem('token'));
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/dashboard" element={<DashboardPage Shell={Shell} />} />
      <Route path="/invoices/new" element={<CreateInvoice />} />
      <Route path="/party-ledger" element={<CustomerAccountsPage Shell={Shell} />} />
      <Route path="/accounts" element={<CustomerAccountsPage Shell={Shell} />} />
      <Route path="/reports" element={<CustomerAccountsPage Shell={Shell} defaultTab="outstanding" />} />
      <Route path="/payments" element={<PaymentsPage Shell={Shell} />} />
      <Route path="/products" element={<Catalogue kind="products" />} />
      <Route path="/customers" element={<Catalogue kind="customers" />} />
      <Route path="/settings" element={<VoucherSettingsPage Shell={Shell} />} />
      <Route path="/template" element={<Template />} />
      <Route path="/invoices" element={<History />} />
      <Route path="*" element={hasToken ? <DashboardPage Shell={Shell} /> : <Login />} />
    </Routes>
  );
}

createRoot(document.getElementById('root')!).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>
);
