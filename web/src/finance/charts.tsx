import { useState } from "react";

import { COMPANY_SHORT, companyColor, dayS, month, niceScale, short, usd } from "./format";
import type { CompanyId, Overview, ProjWeek } from "./types";

// Çizim genişliği; tam genişlik kartlarda daha geniş verilir ki yazı büyümesin.
const NARROW = 720;
export const WIDE = 1280;
const PAD = { top: 16, right: 12, bottom: 26, left: 56 };

function scale(lo: number, hi: number, h: number) {
  const ih = h - PAD.top - PAD.bottom;
  return (v: number) => PAD.top + ih - ((v - lo) / (hi - lo || 1)) * ih;
}

function Grid({ ticks, y, W }: { ticks: number[]; y: (v: number) => number; W: number }) {
  return (
    <>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} className={t === 0 ? "baseline" : "gridline"} />
          <text x={PAD.left - 6} y={y(t) + 4} textAnchor="end" className="tick">
            {short(t)}
          </text>
        </g>
      ))}
    </>
  );
}

export function CompanyKey({ id }: { id: CompanyId }) {
  return (
    <span className="key">
      <span className="sw" style={{ background: companyColor(id) }} />
      {COMPANY_SHORT[id]}
    </span>
  );
}

// --- genel bakış: tek çizgi nakit -----------------------------------------------------

/** Genel bakışın büyük grafiği: seçili kapsamın toplam nakdi, tek çizgi ve altı yumuşak dolgu. */
export function CashArea({ history, pick }: { history: Overview["history"]; pick: CompanyId | "total" }) {
  const W = WIDE;
  const H = 300;
  const [hover, setHover] = useState<number | null>(null);
  if (history.length < 2) return <div className="empty">Veri yetersiz.</div>;
  const get = (i: number) => (pick === "total" ? history[i].total : (history[i][pick] ?? 0));
  const vals = history.map((_, i) => get(i));
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const pad = (hi - lo) * 0.12 || Math.abs(hi) * 0.1 || 1;
  const P = { top: 18, bottom: 28, left: 12, right: 24 };
  const ih = H - P.top - P.bottom;
  const y = (v: number) => P.top + ih - ((v - (lo - pad)) / (hi + pad - (lo - pad))) * ih;
  const iw = W - P.left - P.right;
  const x = (i: number) => P.left + (i / (history.length - 1)) * iw;
  const line = history.map((_, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(get(i)).toFixed(1)}`).join("");
  const area = `${line}L${x(history.length - 1)},${H - P.bottom}L${x(0)},${H - P.bottom}Z`;
  const last = history.length - 1;
  const every = Math.max(1, Math.ceil(history.length / 6));
  const at = hover ?? last;

  return (
    <div className="chart cash-area">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="Nakit seyri"
        onMouseMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const px = ((e.clientX - box.left) / box.width) * W;
          setHover(Math.max(0, Math.min(last, Math.round(((px - P.left) / iw) * last))));
        }}
        onMouseLeave={() => setHover(null)}
      >
        <defs>
          <linearGradient id="cash-fill" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.22" />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0.25, 0.5, 0.75].map((f) => (
          <line key={f} x1={P.left} x2={W - P.right} y1={P.top + ih * f} y2={P.top + ih * f} className="gridline" />
        ))}
        <path d={area} fill="url(#cash-fill)" />
        <path d={line} fill="none" stroke="var(--accent)" strokeWidth={2} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        {hover !== null ? <line x1={x(at)} x2={x(at)} y1={P.top} y2={H - P.bottom} className="crosshair" vectorEffect="non-scaling-stroke" /> : null}
      </svg>
      <span
        className="cash-dot"
        style={{
          left: `${(x(at) / W) * 100}%`,
          top: `${(y(get(at)) / H) * 100}%`,
        }}
      />
      <div className="cash-ticks">
        {history.map((p, i) =>
          i % every === last % every ? (
            <span key={p.day} style={{ left: `${(x(i) / W) * 100}%` }}>
              {dayS(p.day)}
            </span>
          ) : null,
        )}
      </div>
      {hover !== null ? (
        <div
          className="tooltip"
          style={{
            left: `${(x(at) / W) * 100}%`,
            top: 0,
            transform: "translate(-50%, 0)",
          }}
        >
          <div className="t-head">{dayS(history[at].day)}</div>
          <div className="t-row">
            <span>Nakit</span>
            <b>{usd(get(at))}</b>
          </div>
        </div>
      ) : null}
    </div>
  );
}

// --- aylık giriş / çıkış -----------------------------------------------------------------

interface FlowBar {
  key: string;
  label: string;
  in: number;
  out: number;
  net?: number;
  line?: number;
}

/** Giriş sıfırın üstünde, çıkış altında; tek eksen. İsteğe bağlı kapanış çizgisi. */
function InOutChart({
  bars,
  height,
  floor,
  lineLabel,
  tooltipTitle,
  onPick,
  W = NARROW,
}: {
  W?: number;
  bars: FlowBar[];
  height: number;
  floor?: number;
  lineLabel?: string;
  tooltipTitle: (b: FlowBar) => string;
  onPick?: (i: number) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  if (!bars.length) return <div className="empty">Veri yetersiz.</div>;
  const lines = bars.map((b) => b.line).filter((v): v is number => v !== undefined);
  const axis = niceScale(
    Math.min(...bars.map((b) => -b.out), ...lines, floor ?? 0),
    Math.max(...bars.map((b) => b.in), ...lines, floor ?? 0),
  );
  const y = scale(axis.lo, axis.hi, height);
  const iw = W - PAD.left - PAD.right;
  const slot = iw / bars.length;
  const bw = Math.min(28, slot * 0.6);
  const cx = (i: number) => PAD.left + slot * i + slot / 2;
  const every = Math.max(1, Math.ceil(bars.length / 13));
  const h = hover === null ? null : bars[hover];

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label="Giriş ve çıkış" onMouseLeave={() => setHover(null)}>
        <Grid ticks={axis.ticks} y={y} W={W} />
        {floor !== undefined && floor !== 0 ? (
          <g>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(floor)} y2={y(floor)} className="fin-floor" />
            <text x={W - PAD.right} y={y(floor) - 4} textAnchor="end" className="tick">
              alt limit
            </text>
          </g>
        ) : null}
        {bars.map((b, i) => (
          <g key={b.key} onMouseEnter={() => setHover(i)} onClick={() => onPick?.(i)} style={onPick ? { cursor: "pointer" } : undefined}>
            <rect x={PAD.left + slot * i} y={PAD.top} width={slot} height={height - PAD.top - PAD.bottom} className="hit" />
            {b.in > 0 ? (
              <rect x={cx(i) - bw / 2} y={y(b.in)} width={bw} height={Math.max(y(0) - y(b.in) - 1, 0)} rx={3} className="fin-in" />
            ) : null}
            {b.out > 0 ? (
              <rect x={cx(i) - bw / 2} y={y(0) + 1} width={bw} height={Math.max(y(-b.out) - y(0) - 1, 0)} rx={3} className="fin-out" />
            ) : null}
            {i % every === (bars.length - 1) % every ? (
              <text x={cx(i)} y={height - 8} textAnchor="middle" className="tick">
                {b.label}
              </text>
            ) : null}
          </g>
        ))}
        {lines.length === bars.length ? (
          <>
            <path d={bars.map((b, i) => `${i ? "L" : "M"}${cx(i)},${y(b.line ?? 0)}`).join("")} fill="none" className="fin-total" strokeWidth={2} />
            {bars.map((b, i) => (
              <circle key={b.key} cx={cx(i)} cy={y(b.line ?? 0)} r={hover === i ? 5 : 3} className={`fin-dot${floor !== undefined && (b.line ?? 0) < floor ? " low" : ""}`} />
            ))}
          </>
        ) : null}
      </svg>
      {h && hover !== null ? (
        <div className="tooltip" style={{ left: `${(cx(hover) / W) * 100}%`, top: `${(PAD.top / height) * 100}%`, transform: "translate(-50%, 0)" }}>
          <div className="t-head">{tooltipTitle(h)}</div>
          <div className="t-row">
            <span>Giriş</span>
            <b>{usd(h.in)}</b>
          </div>
          <div className="t-row">
            <span>Çıkış</span>
            <b>{usd(h.out)}</b>
          </div>
          {h.net !== undefined ? (
            <div className="t-row">
              <span>Net</span>
              <b>{usd(h.net)}</b>
            </div>
          ) : null}
          {h.line !== undefined ? (
            <div className="t-row">
              <span>{lineLabel}</span>
              <b>{usd(h.line)}</b>
            </div>
          ) : null}
        </div>
      ) : null}
      <div className="legend fin-legend">
        <span className="key">
          <span className="sw fin-in-sw" />
          Giriş
        </span>
        <span className="key">
          <span className="sw fin-out-sw" />
          Çıkış
        </span>
        {lineLabel ? (
          <span className="key">
            <span className="ln" />
            {lineLabel}
          </span>
        ) : null}
        {floor ? (
          <span className="key">
            <span className="ln dashed critical" />
            Alt limit
          </span>
        ) : null}
      </div>
    </div>
  );
}

export function MonthlyFlowChart({ months }: { months: { month: string; in: number; out: number; net: number }[] }) {
  return (
    <InOutChart
      height={240}
      bars={months.map((m) => ({ key: m.month, label: month(m.month), in: m.in, out: m.out, net: m.net }))}
      tooltipTitle={(b) => month(b.key)}
    />
  );
}

export function ProjectionChart({ weeks, floor, onPick }: { weeks: ProjWeek[]; floor: number; onPick?: (i: number) => void }) {
  return (
    <InOutChart
      W={WIDE}
      height={300}
      floor={floor}
      lineLabel="Hafta sonu kasa"
      onPick={onPick}
      bars={weeks.map((w) => ({ key: w.week, label: dayS(w.week), in: w.in, out: w.out, line: w.close }))}
      tooltipTitle={(b) => `${dayS(b.key)} haftası`}
    />
  );
}
