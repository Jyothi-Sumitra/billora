import React, { useState } from 'react';

export interface AnalyticsPoint {
  month: string;
  label: string;
  invoiced: number;
  collected: number;
  outstanding_trend: number;
}

const fmtShort = (n: number) => {
  const abs = Math.abs(n);
  if (abs >= 10000000) return `${(n / 10000000).toFixed(1)}Cr`;
  if (abs >= 100000) return `${(n / 100000).toFixed(1)}L`;
  if (abs >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(Math.round(n));
};

const fmtInr = (n: number) =>
  `₹ ${n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function RevenueChart({ data }: { data: AnalyticsPoint[] }) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [showInvoiced, setShowInvoiced] = useState(true);
  const [showCollected, setShowCollected] = useState(true);
  const [showTrend, setShowTrend] = useState(true);

  if (!data || data.length === 0) {
    return <p style={{ color: '#64748b' }}>No monthly analytics available for the selected period.</p>;
  }

  const W = 760;
  const H = 260;
  const padL = 56;
  const padR = 20;
  const padT = 18;
  const padB = 34;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const allVals = [0];
  for (const d of data) {
    if (showInvoiced) allVals.push(d.invoiced);
    if (showCollected) allVals.push(d.collected);
    if (showTrend) allVals.push(d.outstanding_trend);
  }
  const minVal = Math.min(0, ...allVals);
  const maxVal = Math.max(100, ...allVals);
  const span = Math.max(1, maxVal - minVal);

  const yFor = (val: number) => padT + plotH - ((val - minVal) / span) * plotH;
  const zeroY = yFor(0);

  const slotW = plotW / data.length;
  const barW = Math.min(18, Math.max(7, slotW * 0.28));

  const trendPoints = data
    .map((d, i) => `${padL + slotW * (i + 0.5)},${yFor(d.outstanding_trend)}`)
    .join(' ');

  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => minVal + span * t);
  const hovered = hoverIdx !== null ? data[hoverIdx] : null;

  return (
    <div>
      <div className="chart-toolbar">
        <div className="chart-legend">
          <button
            type="button"
            className={`legend-btn ${showInvoiced ? '' : 'legend-off'}`}
            onClick={() => setShowInvoiced((v) => !v)}
          >
            <span className="dot" style={{ background: '#175ea8' }} /> Invoiced
          </button>
          <button
            type="button"
            className={`legend-btn ${showCollected ? '' : 'legend-off'}`}
            onClick={() => setShowCollected((v) => !v)}
          >
            <span className="dot" style={{ background: '#0f766e' }} /> Collected
          </button>
          <button
            type="button"
            className={`legend-btn ${showTrend ? '' : 'legend-off'}`}
            onClick={() => setShowTrend((v) => !v)}
          >
            <span className="dot" style={{ background: '#d97706' }} /> Outstanding Trend
          </button>
        </div>
        {hovered && (
          <div className="chart-tooltip-inline">
            <strong>{hovered.label}</strong>
            <span>Invoiced: {fmtInr(hovered.invoiced)}</span>
            <span>Collected: {fmtInr(hovered.collected)}</span>
            <span>Outstanding: {fmtInr(hovered.outstanding_trend)}</span>
          </div>
        )}
      </div>

      <div style={{ width: '100%', overflowX: 'auto' }}>
        <svg viewBox={`0 0 ${W} ${H}`} className="revenue-svg" role="img" aria-label="Monthly Revenue and Payment Analytics">
          {ticks.map((val, idx) => {
            const y = yFor(val);
            return (
              <g key={idx}>
                <line x1={padL} y1={y} x2={W - padR} y2={y} stroke="#e2e8f0" strokeDasharray={val === 0 ? undefined : '3 3'} />
                <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="10.5" fill="#64748b">
                  {fmtShort(val)}
                </text>
              </g>
            );
          })}

          {data.map((d, i) => {
            const cx = padL + slotW * (i + 0.5);
            const invY = yFor(d.invoiced);
            const colY = yFor(d.collected);
            const isHover = hoverIdx === i;
            return (
              <g
                key={d.month}
                onMouseEnter={() => setHoverIdx(i)}
                onMouseLeave={() => setHoverIdx(null)}
                style={{ cursor: 'pointer' }}
              >
                <rect
                  x={padL + slotW * i}
                  y={padT}
                  width={slotW}
                  height={plotH}
                  fill={isHover ? '#eff6ff' : 'transparent'}
                />
                {showInvoiced && (
                  <rect
                    x={cx - barW - 1}
                    y={Math.min(invY, zeroY)}
                    width={barW}
                    height={Math.max(1, Math.abs(zeroY - invY))}
                    rx="2"
                    fill="#175ea8"
                  />
                )}
                {showCollected && (
                  <rect
                    x={cx + 1}
                    y={Math.min(colY, zeroY)}
                    width={barW}
                    height={Math.max(1, Math.abs(zeroY - colY))}
                    rx="2"
                    fill="#0f766e"
                  />
                )}
                <text x={cx} y={H - 12} textAnchor="middle" fontSize="10.5" fill={isHover ? '#0f172a' : '#64748b'} fontWeight={isHover ? 600 : 400}>
                  {d.label}
                </text>
              </g>
            );
          })}

          {showTrend && data.length > 1 && (
            <polyline fill="none" stroke="#d97706" strokeWidth="2.2" points={trendPoints} />
          )}
          {showTrend &&
            data.map((d, i) => {
              const cx = padL + slotW * (i + 0.5);
              const cy = yFor(d.outstanding_trend);
              return (
                <circle
                  key={`pt-${d.month}`}
                  cx={cx}
                  cy={cy}
                  r={hoverIdx === i ? 4.5 : 3}
                  fill="#d97706"
                  stroke="#fff"
                  strokeWidth="1.2"
                  style={{ pointerEvents: 'none' }}
                />
              );
            })}
        </svg>
      </div>
    </div>
  );
}
