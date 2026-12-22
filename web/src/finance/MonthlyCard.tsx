import { useState } from "react";

import { usePolling } from "../api";
import { ShareButton } from "../components/ShareButton";
import { day, money } from "./format";
import type { MonthlyResult, Scope, StatementLine } from "./types";
import { linkParams } from "./ui";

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

const monthShort = new Intl.DateTimeFormat("tr-TR", { month: "short", year: "numeric", timeZone: "UTC" });
const short = (ym: string) => monthShort.format(new Date(`${ym}-01T00:00:00Z`));

/** Aylar dahil dönem (YYYY-AA). */
type Period = { first: string; last: string };
const YM = /^\d{4}-\d{2}$/;

function shift(ym: string, n: number): string {
  const [y, m] = ym.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7);
}

const quarter = (ym: string) => Math.floor((Number(ym.slice(5)) - 1) / 3) + 1;
const quarterStart = (ym: string) => `${ym.slice(0, 4)}-${String((quarter(ym) - 1) * 3 + 1).padStart(2, "0")}`;

/** Hazır dönemler; cur sunucunun içinde bulunduğu ay. */
function presets(cur: string): { id: string; label: string; period: Period }[] {
  const y = Number(cur.slice(0, 4));
  const qs = quarterStart(cur);
  const prevQ = shift(qs, -3);
  return [
    { id: "son3", label: "Son 3 ay", period: { first: shift(cur, -2), last: cur } },
    { id: "buQ", label: `Bu çeyrek (Q${quarter(cur)})`, period: { first: qs, last: cur } },
    { id: "gecenQ", label: `Geçen çeyrek (Q${quarter(prevQ)} ${prevQ.slice(0, 4)})`, period: { first: prevQ, last: shift(qs, -1) } },
    { id: "ytd", label: `Yıl başından beri (${y})`, period: { first: `${y}-01`, last: cur } },
    { id: "gecenYil", label: `${y - 1} yılı`, period: { first: `${y - 1}-01`, last: `${y - 1}-12` } },
  ];
}

/** Dönemin adı: tek ay "Aralık 2026", çeyrek "Q4 2026", yıl "2026", diğerleri "Eki 2026 – Ara 2026". */
function periodName(first: string, last: string): string {
  if (first === last) return month(first);
  const same = first.slice(0, 4) === last.slice(0, 4);
  if (same && first.endsWith("-01") && last.endsWith("-12")) return first.slice(0, 4);
  if (same && quarterStart(first) === first && shift(first, 2) === last) return `Q${quarter(first)} ${first.slice(0, 4)}`;
  return `${short(first)} – ${short(last)}`;
}

/** Bağlantıdan dönem: ?ay=YYYY-AA ya da ?bas=…&son=… */
function linkPeriod(): Period | null {
  const p = linkParams();
  const ay = p.get("ay") ?? "";
  if (YM.test(ay)) return { first: ay, last: ay };
  const bas = p.get("bas") ?? "";
  const son = p.get("son") ?? "";
  return YM.test(bas) && YM.test(son) && bas <= son ? { first: bas, last: son } : null;
}

const ROW_CLASS: Record<StatementLine["tur"], string> = {
  baslik: "fin-st-head",
  satir: "",
  ara: "fin-sub",
  son: "fin-sub fin-st-total",
  bilgi: "fin-st-memo",
};

/** Gelir tablosu: çok adımlı (hasılat → brüt kâr → faaliyet kârı → net kâr), şirket sütunları ve konsolide.
 *  Bölümler ve gruplar kapalı açılır, tıklayınca açılır; Cliq'e her zaman kapalı hali gider.
 *  İçinde bulunulan ay "devam ediyor"; tek ayda ‹ › ile geçilir, ayrıca hazır dönemler (çeyrek, yıl başından
 *  beri…) ve iki ay arası özel dönem seçilir. Bağlantı ?ay= ya da ?bas=&son= ile dönemi açar. */
export function MonthlyCard({ tick, scope, compact = false }: { tick: number; scope: Scope; compact?: boolean }) {
  const [period, setPeriod] = useState<Period | null>(linkPeriod);
  const [custom, setCustom] = useState(false);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const toggle = (i: number) =>
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  const query = !period ? "" : period.first === period.last ? `?month=${period.first}` : `?start=${period.first}&end=${period.last}`;
  // Dönem değişince eski tablo yeni gelene kadar ekranda kalır (uzun dönem birkaç saniye sürer)
  const { data, error, loading } = usePolling<MonthlyResult>(`/api/finance/monthly${query}${query ? "&" : "?"}_=${tick}`, 0, "gelir-tablosu");
  // compact: Genel'de yalnız üç kutu, tıklanınca Gelir tablosu sekmesi (yetki yoksa hiç görünmez)
  if (!data) return error && !compact ? <div className="banner error">Gelir tablosu alınamadı: {error.message}</div> : null;
  const h = data.hizmet;
  const p = data.platform;
  const first = data.first_month ?? data.month;
  const single = first === data.month;
  const label = periodName(first, data.month);
  const title = `Gelir tablosu · ${label}${data.devam ? " (devam ediyor)" : ""}`;
  // aylar yeniden eskiye: önceki ay listede sonraki sırada.
  const at = data.aylar.indexOf(data.month);
  const older = single && at >= 0 ? data.aylar[at + 1] : undefined;
  const newer = single && at > 0 ? data.aylar[at - 1] : undefined;
  const options = presets(data.aylar[0]).filter((o) => data.aylar.includes(o.period.first));
  const active = custom ? "ozel" : single ? "ay" : (options.find((o) => o.period.first === first && o.period.last === data.month)?.id ?? "ozel");
  const pickMode = (id: string) => {
    setCustom(id === "ozel");
    if (id === "ay") setPeriod({ first: data.month, last: data.month });
    else if (id !== "ozel") setPeriod(options.find((o) => o.id === id)?.period ?? null);
  };
  const setRange = (a: string, b: string) => setPeriod(a <= b ? { first: a, last: b } : { first: b, last: a });
  const linkQuery = single ? `ay=${data.month}` : `bas=${first}&son=${data.month}`;

  const name = single ? monthName.format(new Date(`${data.month}-01T00:00:00Z`)) : label;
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

  const goFull = compact ? { onClick: () => (window.location.hash = `#/finans/gelir?${linkQuery}`), title: "Gelir tablosunu aç", role: "link" } : {};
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
          <div className="gn-label">
            Net kâr{single ? "" : ` · ${name}`}
            {est}
          </div>
          <div className={`gn-kpi-value ${data.kar >= 0 ? "" : "fin-neg"}`}>{money(data.kar)}</div>
          <div className={`gn-kpi-foot ${data.kar >= 0 ? "accent" : "fin-neg"}`}>net marj {pct(data.kar)} · vergi sonrası</div>
        </div>
      </div>
      {compact ? null : (
      <section className="card">
        <div className="card-head month-head">
          <h2>Gelir tablosu</h2>
          <div className="month-step" data-share-skip>
            <select value={active} onChange={(e) => pickMode(e.target.value)} aria-label="Dönem">
              <option value="ay">Tek ay</option>
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
              <option value="ozel">Özel aralık</option>
            </select>
            {active === "ay" ? (
              <>
                <button className="btn" disabled={!older} onClick={() => older && setPeriod({ first: older, last: older })} aria-label="Önceki ay">
                  ‹
                </button>
                <select value={data.month} onChange={(e) => setPeriod({ first: e.target.value, last: e.target.value })} aria-label="Ay">
                  {data.aylar.map((m) => (
                    <option key={m} value={m}>
                      {month(m)}
                    </option>
                  ))}
                </select>
                <button className="btn" disabled={!newer} onClick={() => newer && setPeriod({ first: newer, last: newer })} aria-label="Sonraki ay">
                  ›
                </button>
              </>
            ) : active === "ozel" ? (
              <>
                <select value={first} onChange={(e) => setRange(e.target.value, data.month)} aria-label="Başlangıç ayı">
                  {data.aylar.map((m) => (
                    <option key={m} value={m}>
                      {short(m)}
                    </option>
                  ))}
                </select>
                <span className="muted">–</span>
                <select value={data.month} onChange={(e) => setRange(first, e.target.value)} aria-label="Bitiş ayı">
                  {data.aylar.map((m) => (
                    <option key={m} value={m}>
                      {short(m)}
                    </option>
                  ))}
                </select>
              </>
            ) : null}
          </div>
          {loading ? <span className="badge neutral" data-share-skip>yükleniyor…</span> : null}
          <span className={`badge ${data.devam ? "warning" : "neutral"}`}>
            {single ? "" : `${label} · `}
            {data.devam ? `devam ediyor · ${day(data.until)} itibarıyla` : single ? "ay kapandı" : "dönem kapandı"}
          </span>
          <span className="hint">şirket bazında ve konsolide · USD</span>
          <div className="spacer" />
          <ShareButton finans buyuk kart="aylik-sonuc" baslik={title} link={`#/finans/gelir?${linkQuery}`} />
        </div>
        <div className="card-body">
          <p className="muted fin-purpose">{single ? "Bu ay" : "Bu dönemde"} işimiz kâr etti mi? Satıcı cüzdan parası gelir sayılmaz; ürün, mağaza ve kargoda satışın tamamı gelir, maliyeti satışların maliyetinde.</p>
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
                    <tr key={i} className={cls || undefined} onClick={click} data-kaynak={l.kaynak || undefined} title={l.alt ? (open.has(i) ? "Kapat" : "Kırılımı aç") : to ? "Ayrıntıyı aç" : undefined}>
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
