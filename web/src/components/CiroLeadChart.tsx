import { useState } from "react";

import { int, tl, tlShort } from "../format";
import type { CiroLeadWeek } from "../types";

export type CiroPick = "ciro" | "edinme" | "elde";

const PICK_LABEL: Record<CiroPick, string> = { ciro: "Ciro", edinme: "Edinme cirosu", elde: "Elde tutma cirosu" };

const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "short", timeZone: "UTC" });
const d = (iso: string) => dayFmt.format(new Date(`${iso}T00:00:00Z`)).replace(".", "");

const W = 1280;
const AREA_H = 240;
const STRIP_H = 56;
const P = { top: 18, bottom: 6, left: 16, right: 24 };

function value(w: CiroLeadWeek, pick: CiroPick): number {
  if (pick === "edinme") return w.edinme;
  if (pick === "elde") return w.elde ?? 0;
  return w.ciro ?? w.edinme;
}

/** Ciro ve gelen lead aynı zaman ekseninde: üstte haftalık ciro alanı, altında ince lead şeridi.
 * İki ölçü tek eksende çizilmez (ölçek oyunu yanıltır); hover ikisini aynı hafta için birlikte okur.
 * Süren hafta kesik çizgiyle; tam haftayla kıyaslanmaz. */
export function CiroLeadChart({
  weeks,
  pick = "edinme",
  showLead = true,
  className = "",
}: {
  weeks: CiroLeadWeek[];
  pick?: CiroPick;
  showLead?: boolean;
  className?: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  if (weeks.length < 2) return <div className="empty">Veri yetersiz.</div>;
  const n = weeks.length;
  const last = n - 1;
  const iw = W - P.left - P.right;
  const x = (i: number) => P.left + (i / last) * iw;
  const max = Math.max(...weeks.map((w) => value(w, pick)), 1) * 1.12;
  const ih = AREA_H - P.top - P.bottom;
  const y = (v: number) => P.top + ih - (v / max) * ih;
  const pt = (i: number) => `${x(i).toFixed(1)},${y(value(weeks[i], pick)).toFixed(1)}`;
  const running = weeks[last].suruyor;
  const solidEnd = running ? last - 1 : last;
  const line = weeks.slice(0, solidEnd + 1).map((_, i) => `${i ? "L" : "M"}${pt(i)}`).join("");
  const area = `${weeks.map((_, i) => `${i ? "L" : "M"}${pt(i)}`).join("")}L${x(last)},${AREA_H - P.bottom}L${x(0)},${AREA_H - P.bottom}Z`;
  const leadMax = Math.max(...weeks.map((w) => w.lead), 1);
  const bw = Math.max(2, Math.min(26, (iw / last) * 0.55));
  const sy = (v: number) => STRIP_H - 2 - (v / leadMax) * (STRIP_H - 8);
  const every = Math.max(1, Math.ceil(n / 7));
  const at = hover ?? last;
  const h = weeks[at];
  const left = (x(at) / W) * 100;
  const perLead = h.lead ? h.edinme / h.lead : null;

  return (
    <div
      className={`chart cl-chart ${className}`}
      onMouseMove={(e) => {
        const box = e.currentTarget.getBoundingClientRect();
        const px = ((e.clientX - box.left) / box.width) * W;
        setHover(Math.max(0, Math.min(last, Math.round(((px - P.left) / iw) * last))));
      }}
      onMouseLeave={() => setHover(null)}
    >
      <div className="cl-area">
        <svg viewBox={`0 0 ${W} ${AREA_H}`} preserveAspectRatio="none" role="img" aria-label={`Haftalık ${PICK_LABEL[pick].toLowerCase()}`}>
          <defs>
            <linearGradient id="cl-fill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.22" />
              <stop offset="100%" stopColor="var(--accent)" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0.25, 0.5, 0.75].map((f) => (
            <line key={f} x1={P.left} x2={W - P.right} y1={P.top + ih * f} y2={P.top + ih * f} className="gridline" />
          ))}
          <path d={area} fill="url(#cl-fill)" />
          <path d={line} fill="none" stroke="var(--accent)" strokeWidth={2} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          {running ? (
            <path
              d={`M${pt(last - 1)}L${pt(last)}`}
              fill="none"
              stroke="var(--accent)"
              strokeWidth={2}
              strokeDasharray="4 5"
              vectorEffect="non-scaling-stroke"
            />
          ) : null}
          {hover !== null ? <line x1={x(at)} x2={x(at)} y1={P.top} y2={AREA_H} className="crosshair" vectorEffect="non-scaling-stroke" /> : null}
        </svg>
        <span className={`cash-dot${h.suruyor ? " partial" : ""}`} style={{ left: `${left}%`, top: `${(y(value(h, pick)) / AREA_H) * 100}%` }} />
        <span className="cl-max">{tlShort(max / 1.12)}</span>
      </div>
      {showLead ? (
        <div className="cl-strip">
          <div className="cl-strip-head">
            <span>
              <span className="sw lc-lead-sw" /> Gelen lead · haftalık
            </span>
            <span>en çok {int(leadMax)}</span>
          </div>
          <svg viewBox={`0 0 ${W} ${STRIP_H}`} preserveAspectRatio="none" role="img" aria-label="Haftalık gelen lead">
            {weeks.map((w, i) => (
              <rect
                key={w.bas}
                x={x(i) - bw / 2}
                y={sy(w.lead)}
                width={bw}
                height={Math.max(STRIP_H - 2 - sy(w.lead), 0)}
                rx={2}
                className={`lc-lead${w.suruyor ? " partial" : ""}${hover === i ? " on" : ""}`}
              />
            ))}
          </svg>
        </div>
      ) : null}
      <div className="cash-ticks cl-ticks">
        {weeks.map((w, i) =>
          i % every === last % every ? (
            <span key={w.bas} style={{ left: `${(x(i) / W) * 100}%` }}>
              {d(w.bas)}
            </span>
          ) : null,
        )}
      </div>
      {hover !== null ? (
        <div
          className="tooltip"
          style={{ left: `${left}%`, top: 0, transform: `translate(${left > 75 ? "-100%" : left < 25 ? "0" : "-50%"}, 0)` }}
        >
          <div className="t-head">
            {d(h.bas)} – {d(h.bit)}
            {h.suruyor ? " · sürüyor" : ""}
          </div>
          <div className="t-row">
            <span>{PICK_LABEL[pick]}</span>
            <b>{tl(value(h, pick))}</b>
          </div>
          {pick === "ciro" && h.elde !== undefined ? (
            <>
              <div className="t-row">
                <span>Edinme</span>
                <b>{tl(h.edinme)}</b>
              </div>
              <div className="t-row">
                <span>Elde tutma (Re-Co)</span>
                <b>{tl(h.elde)}</b>
              </div>
            </>
          ) : null}
          {pick === "elde" ? (
            <div className="t-row">
              <span>Yenileme</span>
              <b>{int(h.yenileme)}</b>
            </div>
          ) : (
            <>
              <div className="t-row">
                <span>Yeni satış</span>
                <b>{int(h.satis)}</b>
              </div>
              <div className="t-row">
                <span>Gelen lead</span>
                <b>{int(h.lead)}</b>
              </div>
              <div className="t-row">
                <span>Lead başı edinme</span>
                <b>{perLead === null ? "—" : tl(perLead)}</b>
              </div>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}
