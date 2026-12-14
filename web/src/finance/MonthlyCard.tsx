import { useState } from "react";

import { ShareButton } from "../components/ShareButton";
import { day, money } from "./format";
import type { MonthlyResult, Scope, StatementLine } from "./types";
import { linkParams, useFin } from "./ui";

const monthLong = new Intl.DateTimeFormat("tr-TR", {
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});
const month = (ym: string) => monthLong.format(new Date(`${ym}-01T00:00:00Z`));
const monthName = new Intl.DateTimeFormat("tr-TR", {
  month: "long",
  timeZone: "UTC",
});

const ROW_CLASS: Record<StatementLine["tur"], string> = {
  baslik: "fin-st-head",
  satir: "",
  ara: "fin-sub",
  son: "fin-sub fin-st-total",
  bilgi: "fin-st-memo",
};

/** Gelir tablosu: çok adımlı (hasılat → brüt kâr → faaliyet kârı → net kâr), şirket sütunları ve konsolide.
 *  Bölümler ve gruplar kapalı açılır, tıklayınca açılır; Cliq'e her zaman kapalı hali gider.
 *  İçinde bulunulan ay "devam ediyor"; önceki aylara ‹ › ile geçilir (Cliq bağlantısı ?ay= ile ayı açar). */
export function MonthlyCard({ tick, scope, compact = false }: { tick: number; scope: Scope; compact?: boolean }) {
  const [pick, setPick] = useState<string | null>(() => (/^\d{4}-\d{2}$/.test(linkParams().get("ay") ?? "") ? linkParams().get("ay") : null));
  const [open, setOpen] = useState<Set<number>>(new Set());
  const toggle = (i: number) =>
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  const { data, error } = useFin<MonthlyResult>(`/api/finance/monthly${pick ? `?month=${pick}` : ""}`, tick);
  // compact: Genel'de yalnız üç kutu, tıklanınca Gelir tablosu sekmesi (yetki yoksa hiç görünmez)
  if (!data) return error && !compact ? <div className="banner error">Gelir tablosu alınamadı: {error.message}</div> : null;
  const h = data.hizmet;
  const p = data.platform;
  const title = `Gelir tablosu · ${month(data.month)}${data.devam ? " (devam ediyor)" : ""}`;
  // aylar yeniden eskiye: önceki ay listede sonraki sırada.
  const at = data.aylar.indexOf(data.month);
  const older = at >= 0 ? data.aylar[at + 1] : undefined;
  const newer = at > 0 ? data.aylar[at - 1] : undefined;

  const name = monthName.format(new Date(`${data.month}-01T00:00:00Z`));
  const range = `baslangic=${data.from}&bitis=${data.until}`;
  // Satır tıklanınca ilgili sekmeye o ayın süzgeciyle gider
  const href = (git: string | null) => {
    if (!git) return null;
    if (git === "karlilik") return `#/finans/karlilik?${range}`;
    const [, kategori, tur] = git.split(":");
    return `#/finans/akis?${range}&kategori=${kategori}&tur=${tur}`;
  };
  const pct = (v: number) => (data.net_hasilat ? `%${(Math.round((v / data.net_hasilat) * 1000) / 10).toLocaleString("tr-TR")}` : "—");
  const est = data.devam ? " (tahmini)" : "";
  // Tek şirket seçiliyse o şirketin sütunu ve konsolide; "tümü"nde bütün şirketler
  const cols = data.sirketler.filter((c) => scope === "all" || c.id === scope);
  const cell = (v: number | undefined) => (v ? money(v) : "—");

  const goFull = compact ? { onClick: () => (window.location.hash = `#/finans/gelir?ay=${data.month}`), title: "Gelir tablosunu aç", role: "link" } : {};
  return (
    <div className="gn-month" data-share>
      <div className={`gn-kpis${compact ? " fin-go" : ""}`} {...goFull}>
        <div className="card gn-kpi">
          <div className="gn-label">Net hasılat · {name}</div>
          <div className="gn-kpi-value">{money(data.net_hasilat)}</div>
          <div className="gn-kpi-foot">
            hizmet {money(h.toplam)} · platform {money(p.toplam)}
          </div>
        </div>
        <div className="card gn-kpi">
          <div className="gn-label">Brüt kâr · {name}</div>
          <div className={`gn-kpi-value ${data.brut_kar >= 0 ? "" : "fin-neg"}`}>{money(data.brut_kar)}</div>
          <div className="gn-kpi-foot">
            marj {pct(data.brut_kar)} · FAVÖK {money(data.favok)}
          </div>
        </div>
        <div className="card gn-kpi">
          <div className="gn-label">Net kâr{est}</div>
          <div className={`gn-kpi-value ${data.kar >= 0 ? "" : "fin-neg"}`}>{money(data.kar)}</div>
          <div className={`gn-kpi-foot ${data.kar >= 0 ? "accent" : "fin-neg"}`}>net marj {pct(data.kar)} · vergi sonrası</div>
        </div>
      </div>
      {compact ? null : (
      <section className="card">
        <div className="card-head month-head">
          <h2>Gelir tablosu</h2>
          <div className="month-step" data-share-skip>
            <button className="btn" disabled={!older} onClick={() => older && setPick(older)} aria-label="Önceki ay">
              ‹
            </button>
            <select value={data.month} onChange={(e) => setPick(e.target.value)} aria-label="Ay">
              {data.aylar.map((m) => (
                <option key={m} value={m}>
                  {month(m)}
                </option>
              ))}
            </select>
            <button className="btn" disabled={!newer} onClick={() => newer && setPick(newer)} aria-label="Sonraki ay">
              ›
            </button>
          </div>
          <span className={`badge ${data.devam ? "warning" : "neutral"}`}>{data.devam ? `devam ediyor · ${day(data.until)} itibarıyla` : "ay kapandı"}</span>
          <span className="hint">şirket bazında ve konsolide · USD</span>
          <div className="spacer" />
          <ShareButton finans buyuk kart="aylik-sonuc" baslik={title} link={`#/finans/genel?ay=${data.month}`} />
        </div>
        <div className="card-body">
          <p className="muted fin-purpose">Bu ay işimiz kâr etti mi? Satıcı cüzdan parası gelir sayılmaz; ürün, mağaza ve kargoda satışın tamamı gelir, maliyeti satışların maliyetinde.</p>
          <div className="table-wrap">
            <table className="board fin-table fin-statement">
              <thead>
                <tr>
                  <th>USD</th>
                  {cols.map((c) => (
                    <th key={c.id} className="num">
                      {c.ad}
                    </th>
                  ))}
                  <th className="num fin-st-cons">Konsolide</th>
                </tr>
              </thead>
              <tbody>
                {data.tablo.map((l, i) => {
                  if (l.tur === "baslik") {
                    // Kapalıyken bölümün toplamı başlıkta; Cliq görselinde (share-big) hep kapalı hali
                    const o = l.ozet;
                    return (
                      <tr key={i} className={`${ROW_CLASS.baslik} fin-st-toggle ${open.has(i) ? "fin-st-open" : ""}`} onClick={() => toggle(i)} title={open.has(i) ? "Kapat" : "Aç"}>
                        <td colSpan={o ? 1 : cols.length + 2}>
                          <span className="fin-st-caret" data-share-skip>
                            {open.has(i) ? "▾" : "▸"}
                          </span>
                          {l.ad}
                        </td>
                        {o
                          ? [...cols.map((c) => o.sirket[c.id]), o.toplam].map((v, k) => (
                              <td key={k} className={`num fin-st-sum ${k === cols.length ? "fin-st-cons" : ""}`}>
                                {cell(v)}
                              </td>
                            ))
                          : null}
                      </tr>
                    );
                  }
                  // Kapalı bölümün ya da kapalı grubun satırı gizli; Cliq görseline hiç girmez
                  const hidden = (l.bolum != null && !open.has(l.bolum)) || (l.ust != null && !open.has(l.ust));
                  const detail = l.bolum != null || l.ust != null;
                  const to = l.alt ? null : href(l.git);
                  const strong = l.tur === "ara" || l.tur === "son";
                  const cls = [
                    ROW_CLASS[l.tur],
                    l.seviye ? "fin-st-sub" : "",
                    to || l.alt ? "fin-go" : "",
                    hidden ? "fin-st-hidden" : "",
                    detail ? "fin-st-detail" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");
                  const click = l.alt ? () => toggle(i) : to ? () => (window.location.hash = to) : undefined;
                  return (
                    <tr key={i} className={cls || undefined} onClick={click} title={l.alt ? (open.has(i) ? "Kapat" : "Kırılımı aç") : to ? "Ayrıntıyı aç" : undefined}>
                      <td>
                        {l.alt ? <span className="fin-st-caret">{open.has(i) ? "▾" : "▸"}</span> : null}
                        {strong ? <strong>{l.ad}</strong> : l.ad}
                        {l.not ? <span className="muted"> · {l.not}</span> : null}
                      </td>
                      {cols.map((c) => {
                        const v = l.sirket[c.id];
                        return (
                          <td key={c.id} className={`num ${v && v < 0 && strong ? "neg" : ""}`}>
                            {strong ? <strong>{cell(v)}</strong> : cell(v)}
                          </td>
                        );
                      })}
                      <td className={`num fin-st-cons ${(l.toplam ?? 0) < 0 && strong ? "neg" : ""}`}>
                        {strong ? <strong>{cell(l.toplam ?? 0)}</strong> : cell(l.toplam ?? 0)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </section>
      )}
    </div>
  );
}
