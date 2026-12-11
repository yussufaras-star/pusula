import { useState } from "react";

import { int, num, tl, tlShort } from "../format";
import type { SalesYoy } from "../types";
import type { CiroPick } from "./CiroLeadChart";

const PICK_LABEL: Record<CiroPick, string> = {
  ciro: "Edinme + elde tutma",
  edinme: "Edinme · Premium, Plus, Premium-Kamp",
  elde: "Elde tutma · Re-Co",
};

const monFmt = new Intl.DateTimeFormat("tr-TR", { month: "short", timeZone: "UTC" });
const monYearFmt = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" });
const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
const utc = (iso: string) => new Date(`${iso}T00:00:00Z`);
const mon = (iso: string) => monFmt.format(utc(iso)).replace(".", "");

function Delta({ v }: { v: number | null }) {
  if (v === null) return <span className="muted">—</span>;
  return <span className={v >= 0 ? "fin-pos" : "fin-neg"}>{v >= 0 ? "↑" : "↓"} %{num(Math.abs(v))}</span>;
}

const ratio = (cur: number, prev: number | null): number | null =>
  prev ? Math.round((1000 * (cur - prev)) / prev) / 10 : null;

// Take rate: ayın edinme satışı / aynı ayın gelen lead'i (yüzde).
const rate = (sales: number | null, leads: number | null): number | null =>
  sales !== null && leads ? (100 * sales) / leads : null;
const pctText = (v: number | null) => (v === null ? "—" : `%${v.toFixed(1).replace(".", ",")}`);

/** Aylık geçen yılla kıyas: her ayda bu yıl ve geçen yılın aynı ayı yan yana. Geçen yılı ölçülemeyen
 * aylarda yalnız bu yılın çubuğu ve "ölçülemedi"; süren ay iki yılda da aynı güne kadar. */
export function YoyChart({ data, pick }: { data: SalesYoy; pick: CiroPick }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(...data.aylar.flatMap((m) => [m[pick].ciro, m[pick].onceki_ciro ?? 0]), 1) * 1.08;
  const m = data.aylar[hover ?? data.aylar.length - 1];
  const p = m[pick];
  const tp = data.toplam[pick];
  const count = pick === "elde" ? "yenileme" : pick === "edinme" ? "satış" : "paket";
  const findings = data.tespitler.filter((f) => pick === "ciro" || f.kisim === pick);
  // Lead ve take rate yalnız edinmeyle ilgili; Re-Co'da gösterilmez.
  const showLead = pick !== "elde";
  const leadMax = Math.max(...data.aylar.flatMap((r) => [r.lead.sayi, r.lead.onceki ?? 0]), 1);
  const cellClass = (base: string, i: number, running: boolean) =>
    `${base}${hover === i ? " on" : ""}${running ? " partial" : ""}`;
  const mRate = rate(m.edinme.adet, m.lead.sayi);
  const mPrevRate = m.lead.onceki === null ? null : rate(m.edinme.onceki_adet, m.lead.onceki);

  return (
    <>
      <div className="yoy-legend">
        <span>
          <span className="sw yoy-sw-cur" /> Bu yıl
        </span>
        <span>
          <span className="sw yoy-sw-prev" /> Geçen yılın aynı ayı
        </span>
        <span className="muted">{PICK_LABEL[pick]}</span>
      </div>
      <div className="chart yoy-chart" onMouseLeave={() => setHover(null)}>
        <div className="yoy-bars" role="img" aria-label={`Aylık ${PICK_LABEL[pick].toLowerCase()}, geçen yılla`}>
          {data.aylar.map((row, i) => {
            const x = row[pick];
            return (
              <div
                key={row.ay}
                className={`yoy-month${hover === i ? " on" : ""}${row.suruyor ? " partial" : ""}`}
                onMouseEnter={() => setHover(i)}
              >
                <div className="yoy-pair">
                  {x.onceki_ciro === null ? (
                    <span className="yoy-none">ölçülemedi</span>
                  ) : (
                    <span className="yoy-bar prev" style={{ height: `${(x.onceki_ciro / max) * 100}%` }} />
                  )}
                  <span className="yoy-bar cur" style={{ height: `${(x.ciro / max) * 100}%` }} />
                </div>
                <span className="yoy-tick">{mon(row.ay)}</span>
              </div>
            );
          })}
        </div>
        {showLead ? (
          <div className="yoy-sub">
            <div className="cl-strip-head">
              <span>
                <span className="sw" /> Gelen lead · aylık (gri: geçen yıl)
              </span>
              <span>en çok {int(leadMax)}</span>
            </div>
            <div className="yoy-bars yoy-lead" role="img" aria-label="Aylık gelen lead, geçen yılla">
              {data.aylar.map((row, i) => (
                <div key={row.ay} className={cellClass("yoy-month", i, row.suruyor)} onMouseEnter={() => setHover(i)}>
                  <div className="yoy-pair">
                    {row.lead.onceki === null ? (
                      <span className="yoy-gap" />
                    ) : (
                      <span className="yoy-bar prev" style={{ height: `${(row.lead.onceki / leadMax) * 100}%` }} />
                    )}
                    <span className="yoy-bar lead" style={{ height: `${(row.lead.sayi / leadMax) * 100}%` }} />
                  </div>
                </div>
              ))}
            </div>
            <div className="cl-strip-head">
              <span>Take rate · edinme satışı / gelen lead (alt satır: geçen yıl)</span>
            </div>
            <div className="yoy-rates">
              {data.aylar.map((row, i) => {
                const r = rate(row.edinme.adet, row.lead.sayi);
                const pr = row.lead.onceki === null ? null : rate(row.edinme.onceki_adet, row.lead.onceki);
                const tone = r === null || pr === null ? "" : r >= pr ? "fin-pos" : "fin-neg";
                return (
                  <div key={row.ay} className={cellClass("yoy-rate", i, row.suruyor)} onMouseEnter={() => setHover(i)}>
                    <b className={tone}>{pctText(r)}</b>
                    <small>{pctText(pr)}</small>
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}
        <span className="cl-max">{tlShort(max / 1.08)}</span>
        <div className="yoy-read">
          <b>
            {monYearFmt.format(utc(m.ay))}
            {m.suruyor ? " · bugüne kadar, geçen yıl aynı güne kadar" : ""}
            {m.kesik ? ` · 1–${utc(m.bit).getUTCDate()}, iki yılda da` : ""}
          </b>
          <span>
            {tl(p.ciro)} · {int(p.adet)} {count}
          </span>
          <span className="muted">
            {p.onceki_ciro === null
              ? "geçen yıl ölçülemedi"
              : `geçen yıl ${tl(p.onceki_ciro)} · ${int(p.onceki_adet)} ${count}`}
            {p.kaynak === "tablo" ? " · satış takip tablosundan" : p.kaynak === "verimor" ? " · Verimor CRM'den" : ""}
          </span>
          <Delta v={p.degisim} />
          {showLead ? (
            <span className="muted">
              {int(m.lead.sayi)} lead{m.lead.onceki === null ? "" : ` (geçen yıl ${int(m.lead.onceki)})`} · take rate{" "}
              {pctText(mRate)}
              {mPrevRate === null ? "" : ` (geçen yıl ${pctText(mPrevRate)})`}
            </span>
          ) : null}
        </div>
      </div>
      <div className="gn-strip four">
        <div>
          <span>Bu yıl · geçen yılı ölçülen {int(tp.ay_sayisi)} ay</span>
          <b>{tlShort(tp.ciro)}</b>
          <small>
            {int(tp.adet)} {count}
            {tp.bas && tp.bit ? ` · ${mon(tp.bas)} – ${dayFmt.format(utc(tp.bit))}` : ""}
          </small>
        </div>
        <div>
          <span>Geçen yıl · aynı dönem</span>
          <b>{tlShort(tp.onceki_ciro)}</b>
          <small>
            {int(tp.onceki_adet)} {count}
          </small>
        </div>
        <div>
          <span>Ciro değişimi</span>
          <b>
            <Delta v={tp.degisim} />
          </b>
          <small>TL, enflasyondan arındırılmamış</small>
        </div>
        <div>
          <span>Adet değişimi</span>
          <b>
            <Delta v={ratio(tp.adet, tp.onceki_adet)} />
          </b>
          <small>
            {tp.kaynak === "gecmis" && data.gecmis_notu
              ? `geçen yıl: ${data.gecmis_notu}`
              : `${monYearFmt.format(utc(data.ilk))} öncesi ölçülemedi`}
          </small>
        </div>
      </div>
      {findings.length ? (
        <div className="yoy-findings">
          <h3>Tespitler</h3>
          <ul className="alerts">
            {findings.map((f) => (
              <li key={f.baslik} className={f.ton === "good" ? "good" : "warning"}>
                <span className="ico" aria-hidden>
                  {f.ton === "good" ? "↑" : "↓"}
                </span>
                <div>
                  <div className="a-title">{f.baslik}</div>
                  <div className="a-text">{f.metin}</div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </>
  );
}
