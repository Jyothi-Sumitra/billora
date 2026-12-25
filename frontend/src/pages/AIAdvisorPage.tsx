import React, { useEffect, useRef, useState } from 'react';
import { Bot, Package, RotateCcw, Send, User as UserIcon } from 'lucide-react';
import { api } from '../services/api';

type ProductInsight = {
  name: string;
  is_catalog_product: boolean;
  hsn_code: string;
  total_quantity: string;
  taxable_value: string;
  gst_total: string;
  total_revenue: string;
  invoice_count: number;
  customer_count: number;
  avg_rate: string;
  revenue_share_pct: number;
  last_sold_date: string;
  prev_revenue: string;
  trend_pct: number | null;
  status: 'TOP_DRIVER' | 'RISING' | 'DECLINING' | 'STEADY' | 'SLOW_MOVER';
};

type InsightsResponse = {
  period_label: string;
  invoice_count: number;
  total_revenue: string;
  products: ProductInsight[];
  hindsight_configured: boolean;
};

type ChatMessage = {
  role: 'user' | 'assistant';
  text: string;
  time: string;
  engine?: 'hindsight' | 'sql_analytics';
  meta?: string;
};

const QUICK_PROMPTS = [
  'Which products sold the most?',
  'What should I focus on next?',
  'Which products are slow or not selling?',
  'Who are my top customers?',
];

const fmtINR = (val: string | number) => {
  const num = Number(val || 0);
  return `₹ ${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

function nowLabel(): string {
  return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function makeWelcomeMessage(): ChatMessage {
  return {
    role: 'assistant',
    time: nowLabel(),
    text: "Hey there! 👋 I'm your **Jobills Business Assistant**.\n\nI look directly at your issued invoices to help you spot your **best-selling products**, **revenue trends**, and **where to focus next**. Ask me anything below, or tap a quick question to get started!",
    engine: 'sql_analytics',
  };
}

function currentIndianFY(): string {
  const d = new Date();
  const y = d.getMonth() + 1 >= 4 ? d.getFullYear() : d.getFullYear() - 1;
  return `${String(y).slice(2)}-${String(y + 1).slice(2)}`;
}

function fyOptions(): string[] {
  const cur = currentIndianFY();
  const start = 2000 + Number(cur.slice(0, 2));
  return [
    `${String(start).slice(2)}-${String(start + 1).slice(2)}`,
    `${String(start - 1).slice(2)}-${String(start).slice(2)}`,
    `${String(start - 2).slice(2)}-${String(start - 1).slice(2)}`,
    'ALL',
  ];
}

function StatusBadge({ status }: { status: ProductInsight['status'] }) {
  const map: Record<string, { label: string; bg: string; color: string }> = {
    TOP_DRIVER: { label: 'Top Driver', bg: '#dbeafe', color: '#1d4ed8' },
    RISING: { label: 'Rising', bg: '#dcfce7', color: '#15803d' },
    DECLINING: { label: 'Declining', bg: '#fee2e2', color: '#b91c1c' },
    STEADY: { label: 'Steady', bg: '#f1f5f9', color: '#475569' },
    SLOW_MOVER: { label: 'Slow Mover', bg: '#fef3c7', color: '#92400e' },
  };
  const s = map[status] || map.STEADY;
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        padding: '2px 8px',
        borderRadius: 999,
        fontSize: 11,
        fontWeight: 600,
        background: s.bg,
        color: s.color,
      }}
    >
      {s.label}
    </span>
  );
}

function renderBoldText(text: string) {
  return text.split('\n').map((line, i) => {
    const parts = line.split(/(\*\*.*?\*\*)/g);
    return (
      <div key={i} style={{ marginBottom: line.trim() === '' ? 6 : 2 }}>
        {parts.map((part, j) =>
          part.startsWith('**') && part.endsWith('**') ? (
            <strong key={j}>{part.slice(2, -2)}</strong>
          ) : (
            <React.Fragment key={j}>{part}</React.Fragment>
          )
        )}
      </div>
    );
  });
}

export function AIAdvisorPage() {
  const [fy, setFy] = useState<string>(currentIndianFY());
  const [data, setData] = useState<InsightsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [messages, setMessages] = useState<ChatMessage[]>(() => [makeWelcomeMessage()]);
  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);

  const load = async (selectedFy: string) => {
    setLoading(true);
    setError('');
    try {
      const res = await api<InsightsResponse>(`/api/insights/products?financial_year=${encodeURIComponent(selectedFy)}`);
      setData(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load(fy);
  }, [fy]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, asking]);

  const sendQuestion = async (qText: string) => {
    const clean = qText.trim();
    if (!clean || asking) return;
    setMessages((prev) => [...prev, { role: 'user', text: clean, time: nowLabel() }]);
    setQuestion('');
    setAsking(true);
    try {
      const history = messages.slice(-6).map((m) => ({ role: m.role, text: m.text }));
      const res = await api<{
        answer: string;
        engine: 'hindsight' | 'sql_analytics';
        period_label: string;
        invoice_count: number;
      }>('/api/insights/ask', {
        method: 'POST',
        body: JSON.stringify({ question: clean, financial_year: fy, history }),
      });
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: res.answer,
          time: nowLabel(),
          engine: res.engine,
          meta: `${res.invoice_count} issued invoice(s) · ${res.period_label}`,
        },
      ]);
    } catch (e) {
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          time: nowLabel(),
          text: `Sorry, I ran into a snag checking your data: ${(e as Error).message}. Please try again in a moment!`,
        },
      ]);
    } finally {
      setAsking(false);
    }
  };

  return (
    <div style={{ display: 'grid', gap: 18 }}>
      {error && <div className="error">{error}</div>}

      {/* Ask Your Business — Professional Chatbot */}
      <div className="advisor-shell">
        <div className="advisor-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div className="advisor-avatar">
              <Bot size={20} />
            </div>
            <div>
              <div style={{ fontSize: 16, fontWeight: 700, letterSpacing: '-0.01em' }}>
                Ask Your Business
              </div>
              <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.85)', display: 'flex', alignItems: 'center', gap: 7, marginTop: 2 }}>
                <span className="advisor-status-dot" />
                <span>Online · {data ? `${data.invoice_count} issued invoice(s)` : 'Ready to help'}</span>
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <select
              aria-label="Select financial year"
              className="advisor-header-select"
              value={fy}
              onChange={(e) => setFy(e.target.value)}
            >
              {fyOptions().map((opt) => (
                <option key={opt} value={opt}>
                  {opt === 'ALL' ? 'All Time' : `FY ${opt}`}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="advisor-clear-btn"
              onClick={() => setMessages([makeWelcomeMessage()])}
              title="Start a fresh conversation"
            >
              <RotateCcw size={13} /> Clear
            </button>
          </div>
        </div>

        <div className="advisor-thread">
          {messages.map((m, idx) => (
            <div key={idx} className={`advisor-msg-row ${m.role}`}>
              <div className={`advisor-avatar-sm ${m.role === 'user' ? 'advisor-avatar-user' : 'advisor-avatar-bot'}`}>
                {m.role === 'user' ? <UserIcon size={15} /> : <Bot size={15} />}
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: m.role === 'user' ? 'flex-end' : 'flex-start' }}>
                <div className={`advisor-bubble ${m.role}`}>
                  {renderBoldText(m.text)}
                </div>
                <div className="advisor-msg-meta">
                  <span>{m.time}</span>
                  {m.meta && <span>· {m.meta}</span>}
                  {m.role === 'assistant' && m.engine && (
                    <span className={`advisor-source-pill ${m.engine === 'hindsight' ? 'hindsight' : 'sql'}`}>
                      {m.engine === 'hindsight' ? 'Hindsight AI' : 'Verified Data'}
                    </span>
                  )}
                </div>
              </div>
            </div>
          ))}

          {asking && (
            <div className="advisor-msg-row assistant">
              <div className="advisor-avatar-sm advisor-avatar-bot">
                <Bot size={15} />
              </div>
              <div className="advisor-bubble assistant advisor-typing" aria-label="Thinking">
                <span />
                <span />
                <span />
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>

        <div className="advisor-prompts">
          {QUICK_PROMPTS.map((p) => (
            <button
              key={p}
              type="button"
              className="advisor-prompt-chip"
              onClick={() => void sendQuestion(p)}
              disabled={asking}
            >
              {p}
            </button>
          ))}
        </div>

        <form
          className="advisor-composer"
          onSubmit={(e) => {
            e.preventDefault();
            void sendQuestion(question);
          }}
        >
          <input
            type="text"
            className="advisor-input"
            placeholder="Ask me about your best sellers, trends, or customers…"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            aria-label="Ask your business a question"
          />
          <button
            type="submit"
            className="advisor-send-btn"
            disabled={asking || !question.trim()}
            aria-label="Send message"
            title="Send"
          >
            <Send size={17} />
          </button>
        </form>
      </div>

      {/* Product Performance Table */}
      <div className="card" style={{ borderRadius: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
          <h2 style={{ margin: 0, fontSize: 16, display: 'flex', alignItems: 'center', gap: 7 }}>
            <Package size={17} color="#175ea8" /> Product Performance ({data?.period_label || `FY ${fy}`})
          </h2>
          {data && (
            <span className="muted-note" style={{ fontSize: 12.5 }}>
              Total Revenue: <strong style={{ color: '#0f172a' }}>{fmtINR(data.total_revenue)}</strong> (incl. GST)
            </span>
          )}
        </div>

        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>Product / Item</th>
                <th>Status</th>
                <th style={{ textAlign: 'right' }}>Qty Sold</th>
                <th style={{ textAlign: 'right' }}>Invoices</th>
                <th style={{ textAlign: 'right' }}>Customers</th>
                <th style={{ textAlign: 'right' }}>Revenue (incl. GST)</th>
                <th style={{ textAlign: 'right' }}>Share</th>
                <th style={{ textAlign: 'right' }}>Trend</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={8}>Loading…</td></tr>
              ) : !data?.products.length ? (
                <tr><td colSpan={8} className="muted-note">No issued invoices found in this period.</td></tr>
              ) : (
                data.products.map((p) => (
                  <tr key={p.name}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{p.name}</div>
                      {p.hsn_code && <div className="muted-note" style={{ fontSize: 11 }}>HSN: {p.hsn_code}</div>}
                    </td>
                    <td><StatusBadge status={p.status} /></td>
                    <td style={{ textAlign: 'right' }}>{p.total_quantity}</td>
                    <td style={{ textAlign: 'right' }}>{p.invoice_count}</td>
                    <td style={{ textAlign: 'right' }}>{p.customer_count}</td>
                    <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmtINR(p.total_revenue)}</td>
                    <td style={{ textAlign: 'right' }}>{p.revenue_share_pct.toFixed(1)}%</td>
                    <td style={{ textAlign: 'right', fontWeight: 600, color: p.trend_pct === null ? '#64748b' : p.trend_pct >= 0 ? '#15803d' : '#b91c1c' }}>
                      {p.trend_pct === null ? '—' : `${p.trend_pct >= 0 ? '+' : ''}${p.trend_pct.toFixed(1)}%`}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
