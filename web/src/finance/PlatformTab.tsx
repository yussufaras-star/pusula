import { useState } from "react";

import { api, ApiError } from "../api";

import { ShareButton } from "../components/ShareButton";
import { StatTile } from "../components/StatTile";
import { day, dayS, money, month } from "./format";
import type { PlatformId, PlatformKey, PlatformMonth, PlatformScreen, PlatformSeller, PlatformSupplier } from "./types";
import { FxNote, linkParams, Loading, useFin, type TabProps } from "./ui";

const LABEL: Record<PlatformId, string> = {
  etsy: "Etsy",
  amazon: "Amazon",
  trendyol: "Trendyol",
  manuel: "Manuel sipariş",
  diger: "Diğer",
};
const ORDER: PlatformId[] = ["etsy", "amazon", "trendyol", "manuel", "diger"];
type Pick = PlatformId | "tumu";
type View = "urun" | "kargo";

function remembered<T extends string>(key: string, fallback: T): T {
  try {
    return (window.localStorage.getItem(`fin.platform.${key}`) as T | null) ?? fallback;
  } catch {
    return fallback;
  }
}

function keep(key: string, value: string) {
  try {
    window.localStorage.setItem(`fin.platform.${key}`, value);
  } catch {
    /* gizli pencere vb. */
  }
}

const pct = (part: number, whole: number) => (whole ? `%${new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 1 }).format((part / whole) * 100)}` : "—");

/** Bir ayın (ya da toplamın) kalemleri; tek platformda kendi para birimi, Tümü'nde dolar. */
interface Sums {
  satis: number;
  maliyet: number;
  marj: number;
  magaza: number;
  duzeltme: number;
  net: number;
  kargoGelir: number;
  kargoMaliyet: number;
}

function sums(rows: PlatformMonth[], inUsd: boolean): Sums {
  const v = (r: PlatformMonth, k: PlatformKey) => (inUsd ? r[`${k}_usd`] : r[k]) ?? 0;
  const s: Sums = { satis: 0, maliyet: 0, marj: 0, magaza: 0, duzeltme: 0, net: 0, kargoGelir: 0, kargoMaliyet: 0 };
  for (const r of rows) {
    s.satis += v(r, "urun_satis") + v(r, "tasarim_satis") + v(r, "hediye_satis");
    s.maliyet += v(r, "urun_maliyet") + v(r, "tasarim_maliyet") + v(r, "hediye_maliyet");
    s.magaza += v(r, "magaza_urun_maliyet") + v(r, "magaza_tasarim_maliyet") + v(r, "magaza_hediye_maliyet") + (r.magaza_kargo_maliyet_usd ?? 0);
    s.duzeltme += v(r, "duzeltme");
    s.kargoGelir += v(r, "kargo_gelir");
    s.kargoMaliyet += r.kargo_maliyet_usd ?? 0;
  }
  s.marj = s.satis - s.maliyet;
  s.net = s.marj - s.magaza + s.duzeltme;
  return s;
}

function byMonth(rows: PlatformMonth[]): [string, PlatformMonth[]][] {
  const m = new Map<string, PlatformMonth[]>();
  for (const r of rows) m.set(r.month, [...(m.get(r.month) ?? []), r]);
  return [...m.entries()].sort((a, b) => b[0].localeCompare(a[0]));
}

export function PlatformTab({ scope, start, end, tick, reload }: TabProps) {
  const [pick, setPick] = useState<Pick>(() => remembered<Pick>("pick", "tumu"));
  // ?gorunum=kargo bağlantısı kargo görünümünü açar (kargo bakiyeleri, mutabakat)
  const [view, setView] = useState<View>(() => (linkParams().get("gorunum") === "kargo" ? "kargo" : remembered<View>("view", "urun")));
  const { data, error } = useFin<PlatformScreen>(`/api/finance/platforms?company=${scope}&start=${start}&end=${end}`, tick);
  if (!data) return <Loading error={error} />;

  const available = ORDER.filter((p) => data.platforms.includes(p));
  const active: Pick = pick === "tumu" || available.includes(pick) ? pick : "tumu";
  const rows = active === "tumu" ? data.months : data.months.filter((r) => r.platform === active);
  // Trendyol tek başına TL; Tümü ve dolar platformları USD
  const inUsd = active === "tumu" || active !== "trendyol";
  const cur = inUsd ? "USD" : "TRY";

  const choose = (p: Pick) => {
    setPick(p);
    keep("pick", p);
  };
  const chooseView = (v: View) => {
    setView(v);
    keep("view", v);
  };

  return (
    <>
      <div className="controls fin-range">
        <div className="chips" role="group" aria-label="Platform">
          {(["tumu", ...available] as Pick[]).map((p) => (
            <button key={p} className={`chip${active === p ? " on" : ""}`} aria-pressed={active === p} onClick={() => choose(p)}>
              {p === "tumu" ? "Tümü" : LABEL[p]}
            </button>
          ))}
        </div>
        <div className="seg" role="tablist" aria-label="Görünüm">
          <button role="tab" aria-selected={view === "urun"} onClick={() => chooseView("urun")}>
            Ürün kârlılığı
          </button>
          <button role="tab" aria-selected={view === "kargo"} onClick={() => chooseView("kargo")}>
            Kargo kârlılığı
          </button>
        </div>
      </div>

      {!data.scanned_until ? (
        <div className="banner">Rexven cüzdan taraması henüz tamamlanmadı; rakamlar tarama ilerledikçe dolar.</div>
      ) : (
        <p className="muted fin-note">
          Rexven cüzdanları {day(data.scanned_from)} – {day(data.scanned_until)} arası tarandı (NetBird'e bağlı bilgisayardaki senkronla, günde
          iki kez).
        </p>
      )}
      <FxNote missing={data.fx_missing} />
      {!available.length ? <div className="empty">Bu şirketin Rexven'de platform satışı yok.</div> : null}

      {view === "urun" ? (
        <>
          <ProductView data={data} rows={rows} active={active} inUsd={inUsd} cur={cur} />
          <ProducerChecks start={start} end={end} tick={tick} />
        </>
      ) : (
        <CargoView data={data} rows={rows} active={active} reload={reload} range={[start, end]} tick={tick} />
      )}
    </>
  );
}

function ProductView({ data, rows, active, inUsd, cur }: { data: PlatformScreen; rows: PlatformMonth[]; active: Pick; inUsd: boolean; cur: string }) {
  const t = sums(rows, inUsd);
  const suppliers = data.suppliers.filter((s) => (active === "tumu" || s.platform === active) && s.kanal === "girisimci");
  const orders = suppliers.reduce((n, s) => n + s.siparis, 0);
  const adjustments = data.adjustments.filter((a) => active === "tumu" || a.platform === active);
  const hasStore = t.magaza !== 0 || t.duzeltme !== 0;
  const months = byMonth(rows);

  return (
    <>
      <div className="tiles fin-tiles">
        <StatTile label="Satıcılardan alınan" value={money(t.satis, cur)} expected="ürün + tasarım + hediye paketi, iptaller düşülü" />
        <StatTile label="Üreticiye yazılan" value={money(t.maliyet, cur)} expected="üretici cüzdanlarına giden" />
        <StatTile
          label="Ürün marjı"
          value={money(t.marj, cur)}
          tone={t.marj >= 0 ? "good" : "critical"}
          expected={`satışın ${pct(t.marj, t.satis)}'i`}
        />
        <StatTile label="Sipariş" value={new Intl.NumberFormat("tr-TR").format(orders)} expected={orders ? `sipariş başı ${money(t.marj / orders, cur, 2)} marj` : "—"} />
        {hasStore ? (
          <StatTile
            label="Net (mağaza + cüzdan dışı kalemlerle)"
            value={money(t.net, cur)}
            tone={t.net >= 0 ? "good" : "critical"}
            expected="Rexven mağazalarının (Trendyol, Amazon) maliyeti, hakedişi ve elle eklenen kalemler dahil"
          />
        ) : null}
      </div>

      {active === "tumu" ? <PlatformCompare data={data} /> : null}

      <section className="card">
        <div className="card-head">
          <h2>Aylık ürün kârlılığı{active === "tumu" ? " · dolar" : ` · ${LABEL[active]}`}</h2>
        </div>
        <div className="card-body">
          {months.length ? (
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Ay</th>
                    <th className="num">Satış</th>
                    <th className="num">Üretici</th>
                    <th className="num">Marj</th>
                    <th className="num">Marj %</th>
                    {hasStore ? (
                      <>
                        <th className="num" title="Rexven mağazalarının (Trendyol, Amazon) siparişlerinde üreticiye yazılan ve kargo etiketi payı">
                          Rexven mağazası maliyeti
                        </th>
                        <th className="num" title="Mağaza hakedişi ve ücreti (bankadan), cüzdan öncesi dönem gibi kalemler">
                          Cüzdan dışı
                        </th>
                        <th className="num">Net</th>
                      </>
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {months.map(([m, rs]) => {
                    const s = sums(rs, inUsd);
                    return (
                      <tr key={m}>
                        <td>{month(m)}</td>
                        <td className="num">{money(s.satis, cur)}</td>
                        <td className="num">{money(s.maliyet, cur)}</td>
                        <td className={`num ${s.marj < 0 ? "neg" : ""}`}>{money(s.marj, cur)}</td>
                        <td className="num">{pct(s.marj, s.satis)}</td>
                        {hasStore ? (
                          <>
                            <td className="num">{s.magaza ? money(-s.magaza, cur) : "—"}</td>
                            <td className="num">{s.duzeltme ? money(s.duzeltme, cur) : "—"}</td>
                            <td className={`num ${s.net < 0 ? "neg" : ""}`}>
                              <strong>{money(s.net, cur)}</strong>
                            </td>
                          </>
                        ) : null}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">Bu dönemde sipariş yok.</div>
          )}
        </div>
      </section>

      <SupplierCard rows={suppliers} inUsd={inUsd} cur={cur} showPlatform={active === "tumu"} />

      <SellerCard rows={(data.sellers ?? []).filter((s) => active === "tumu" || s.platform === active)} showPlatform={active === "tumu"} />

      {adjustments.length ? (
        <section className="card">
          <div className="card-head">
            <h2>Cüzdan dışı kalemler</h2>
          </div>
          <div className="card-body">
            <p className="muted fin-note">
              Cüzdanda görünmeyen gelir ve giderler: Rexven Trendyol ve Amazon mağazalarının hakedişi, Amazon.de ücreti, cüzdan öncesi dönem. Personel maliyeti şimdilik dahil değil. Tek tutarlar
              dönemin bitiş ayına, aylık tutarlar her aya yazılır; yalnız seçili döneme düşenler toplamlara girer.
            </p>
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Kalem</th>
                    <th>Platform</th>
                    <th>Dönem</th>
                    <th className="num">Tutar</th>
                    <th className="num">Seçili dönemde</th>
                  </tr>
                </thead>
                <tbody>
                  {adjustments.map((a) => (
                    <tr key={a.id}>
                      <td title={a.note}>
                        {a.label}
                        {a.note ? <div className="muted">{a.note}</div> : null}
                      </td>
                      <td>{LABEL[a.platform]}</td>
                      <td>
                        {day(a.start)} – {a.end ? day(a.end) : "sürüyor"}
                      </td>
                      <td className="num">
                        {money(a.amount, a.currency)}
                        {a.monthly ? " / ay" : ""}
                      </td>
                      <td className="num">{a.in_range ? money(a.in_range, a.platform === "trendyol" ? "TRY" : "USD") : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      ) : null}
    </>
  );
}

function PlatformCompare({ data }: { data: PlatformScreen }) {
  const list = ORDER.map((p) => ({ p, s: sums(data.months.filter((r) => r.platform === p), true) })).filter((x) => x.s.satis || x.s.maliyet || x.s.duzeltme);
  const orders = (p: PlatformId) => data.suppliers.filter((s) => s.platform === p && s.kanal === "girisimci").reduce((n, s) => n + s.siparis, 0);
  if (!list.length) return null;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Platformlar · dolar</h2>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Platform</th>
                <th className="num">Sipariş</th>
                <th className="num">Satış</th>
                <th className="num">Ürün marjı</th>
                <th className="num">Marj %</th>
                <th className="num">Sipariş başı</th>
                <th className="num">Net</th>
              </tr>
            </thead>
            <tbody>
              {list.map(({ p, s }) => {
                const n = orders(p);
                return (
                  <tr key={p}>
                    <td>{LABEL[p]}</td>
                    <td className="num">{new Intl.NumberFormat("tr-TR").format(n)}</td>
                    <td className="num">{money(s.satis)}</td>
                    <td className={`num ${s.marj < 0 ? "neg" : ""}`}>{money(s.marj)}</td>
                    <td className="num">{pct(s.marj, s.satis)}</td>
                    <td className="num">{n ? money(s.marj / n, "USD", 2) : "—"}</td>
                    <td className={`num ${s.net < 0 ? "neg" : ""}`}>{money(s.net)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function SupplierCard({ rows, inUsd, cur, showPlatform }: { rows: PlatformSupplier[]; inUsd: boolean; cur: string; showPlatform: boolean }) {
  const [all, setAll] = useState(false);
  // Aynı üretici birden fazla platformda: Tümü görünümünde tek satır
  const merged = new Map<string, PlatformSupplier & { platforms: Set<PlatformId> }>();
  for (const s of rows) {
    const key = showPlatform ? String(s.supplier_id) : `${s.platform}:${s.supplier_id}`;
    const m = merged.get(key);
    if (!m) merged.set(key, { ...s, platforms: new Set([s.platform]) });
    else {
      m.satis += s.satis;
      m.maliyet += s.maliyet;
      m.satis_usd += s.satis_usd;
      m.maliyet_usd += s.maliyet_usd;
      m.siparis += s.siparis;
      m.yeniden += s.yeniden;
      m.yeniden_usd += s.yeniden_usd;
      m.yeniden_siparis += s.yeniden_siparis;
      m.platforms.add(s.platform);
      m.ilk = m.ilk < s.ilk ? m.ilk : s.ilk;
      m.son = m.son > s.son ? m.son : s.son;
    }
  }
  // [satış, gerçek siparişlerin üretici maliyeti, yeniden gönderim maliyeti]
  const v = (s: PlatformSupplier) =>
    inUsd ? [s.satis_usd, s.maliyet_usd - s.yeniden_usd, s.yeniden_usd] : [s.satis, s.maliyet - s.yeniden, s.yeniden];
  const list = [...merged.values()].filter((s) => s.supplier_id).sort((a, b) => v(b)[0] - v(b)[1] - (v(a)[0] - v(a)[1]));
  const shown = all ? list : list.slice(0, 12);
  if (!list.length) return null;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Üreticiye göre · {list.length}</h2>
      </div>
      <div className="card-body">
        <p className="muted fin-note">Girişimci siparişleri; satış, siparişin üreticilerine üretici payları oranında dağıtılır. Rexven marjı gerçek siparişlerden: satıcıdan ürün bedeli
          alınmadan üreticiye ödenen yeniden gönderimler (kargoda kayıp, üretim hatası) ayrı sütunda. Rexven'e en çok marj bırakan önce.</p>
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Üretici</th>
                {showPlatform ? <th>Platform</th> : null}
                <th>İlk – son sipariş</th>
                <th className="num">Sipariş</th>
                <th className="num">Satış</th>
                <th className="num">Üretici</th>
                <th className="num">Rexven marjı</th>
                <th className="num">Rexven marjı %</th>
                <th className="num" title="Satıcıdan ürün bedeli alınmadan üreticiye ödenen siparişler">
                  Yeniden gönderim
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((s) => {
                const [sat, mal, yen] = v(s);
                return (
                  <tr key={`${s.platform}:${s.supplier_id}`}>
                    <td>{s.name}</td>
                    {showPlatform ? <td>{[...s.platforms].map((p) => LABEL[p]).join(", ")}</td> : null}
                    <td>
                      {day(s.ilk)} – {day(s.son)}
                    </td>
                    <td className="num">{new Intl.NumberFormat("tr-TR").format(s.siparis - s.yeniden_siparis)}</td>
                    <td className="num">{money(sat, cur)}</td>
                    <td className="num">{money(mal, cur)}</td>
                    <td className={`num ${sat - mal < 0 ? "neg" : ""}`}>{money(sat - mal, cur)}</td>
                    <td className="num">{pct(sat - mal, sat)}</td>
                    <td className="num">
                      {s.yeniden_siparis ? `${new Intl.NumberFormat("tr-TR").format(s.yeniden_siparis)} · ${money(yen, cur)}` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {list.length > 12 ? (
          <button className="btn" onClick={() => setAll(!all)}>
            {all ? "İlk 12" : `Tümünü göster (${list.length})`}
          </button>
        ) : null}
      </div>
    </section>
  );
}

const SELLER_MIN = [30, 100, 300] as const;

/** Girişimci başına Rexven'in kazancı (USD): ürün marjı gerçek siparişlerden, kargo marjı etiketi
 * eşleşen siparişlerden, yeniden gönderim (satıcıdan ürün bedeli alınmadan üreticiye ödenen) düşülür. */
function SellerCard({ rows, showPlatform }: { rows: PlatformSeller[]; showPlatform: boolean }) {
  const [all, setAll] = useState(false);
  const [min, setMin] = useState<(typeof SELLER_MIN)[number]>(100);
  const merged = new Map<string, PlatformSeller & { platforms: Set<PlatformId> }>();
  for (const s of rows) {
    const key = showPlatform ? String(s.seller_id) : `${s.platform}:${s.seller_id}`;
    const m = merged.get(key);
    if (!m) merged.set(key, { ...s, platforms: new Set([s.platform]) });
    else {
      for (const k of ["siparis", "satis_usd", "maliyet_usd", "yeniden_usd", "yeniden_siparis", "kargo_gelir_usd", "etiket_usd", "etiketli"] as const) m[k] += s[k];
      m.platforms.add(s.platform);
    }
  }
  const calc = (s: PlatformSeller) => {
    const urun = s.satis_usd - (s.maliyet_usd - s.yeniden_usd);
    const kargo = s.kargo_gelir_usd - s.etiket_usd;
    const net = urun + kargo - s.yeniden_usd;
    return { urun, kargo, net, pct: s.satis_usd + s.kargo_gelir_usd ? net / (s.satis_usd + s.kargo_gelir_usd) : 0 };
  };
  const list = [...merged.values()].filter((s) => s.siparis >= min).sort((a, b) => calc(a).pct - calc(b).pct);
  const shown = all ? list : list.slice(0, 15);
  if (!rows.length) return null;
  const nf = new Intl.NumberFormat("tr-TR");
  return (
    <section className="card">
      <div className="card-head">
        <h2>Girişimciye göre · {list.length}</h2>
        <div className="spacer" />
        <label className="field">
          En az sipariş
          <select className="f-input" value={min} onChange={(e) => setMin(Number(e.target.value) as (typeof SELLER_MIN)[number])}>
            {SELLER_MIN.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="card-body">
        <p className="muted fin-note">
          Rexven'in girişimci başına kazancı, USD. Ürün marjı gerçek siparişlerden (satıcıdan alınan − üreticiye ödenen); kargo marjı etiketi eşleşen siparişlerden
          (satıcıdan alınan kargo − Rexven etiket kaydı, firma faturası değil); yeniden gönderim maliyeti düşülür. En az kazandıran önce.
        </p>
        {list.length ? (
          <div className="table-wrap">
            <table className="board fin-table">
              <thead>
                <tr>
                  <th>Girişimci</th>
                  {showPlatform ? <th>Platform</th> : null}
                  <th className="num">Sipariş</th>
                  <th className="num">Ürün satışı</th>
                  <th className="num">Ürün marjı</th>
                  <th className="num">Kargo marjı</th>
                  <th className="num">Yeniden gönderim</th>
                  <th className="num">Net Rexven kârı</th>
                  <th className="num">Net %</th>
                  <th className="num">Sipariş başı</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((s) => {
                  const c = calc(s);
                  return (
                    <tr key={`${s.platform}:${s.seller_id}`}>
                      <td>{s.name}</td>
                      {showPlatform ? <td>{[...s.platforms].map((p) => LABEL[p]).join(", ")}</td> : null}
                      <td className="num">{nf.format(s.siparis)}</td>
                      <td className="num">{money(s.satis_usd)}</td>
                      <td className={`num ${c.urun < 0 ? "neg" : ""}`} title={pct(c.urun, s.satis_usd)}>
                        {money(c.urun)}
                      </td>
                      <td className={`num ${c.kargo < 0 ? "neg" : ""}`} title={`${nf.format(s.etiketli)} etiketli sipariş`}>
                        {s.etiketli ? money(c.kargo) : "—"}
                      </td>
                      <td className="num">{s.yeniden_siparis ? `${nf.format(s.yeniden_siparis)} · ${money(s.yeniden_usd)}` : "—"}</td>
                      <td className={`num ${c.net < 0 ? "neg" : ""}`}>{money(c.net)}</td>
                      <td className="num">{pct(c.net, s.satis_usd + s.kargo_gelir_usd)}</td>
                      <td className="num">{money(c.net / s.siparis, "USD", 2)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty">{min} siparişin üstünde girişimci yok.</div>
        )}
        {list.length > 15 ? (
          <button className="btn" onClick={() => setAll(!all)}>
            {all ? "İlk 15" : `Tümünü göster (${list.length})`}
          </button>
        ) : null}
      </div>
    </section>
  );
}

function CargoView({
  data,
  rows,
  active,
  reload,
  range,
  tick,
}: {
  data: PlatformScreen;
  rows: PlatformMonth[];
  active: Pick;
  reload: () => void;
  range: [string, string];
  tick: number;
}) {
  if (active === "trendyol")
    return (
      <div className="empty">
        Trendyol siparişlerinde kargoyu Trendyol taşıyor: alıcının ödediği kargo satıcıya geçer, bize maliyet yazılmaz. Kargo kârlılığı Etsy, Amazon
        ve diğer dolar platformları için.
      </div>
    );
  const usdRows = rows.filter((r) => r.platform !== "trendyol");
  const t = sums(usdRows, true);
  const share = data.kargo_gelir_all_usd ? t.kargoGelir / data.kargo_gelir_all_usd : 0;
  const k = active === "tumu" ? 1 : share;
  // Bankaya çıkan ≠ kullanılan: yüklenip harcanmayan avans düşülür, kullanılıp ödenmeyen borç eklenir
  const avans = data.carriers.reduce((n, c) => n + c.avans, 0);
  const borc = data.carriers.reduce((n, c) => n + c.borc, 0);
  const fark = data.carriers.reduce((n, c) => n + (c.kullanilan - c.usd), 0) * k;
  const used = t.kargoMaliyet + fark;
  const months = byMonth(usdRows).reverse();
  let running = 0;
  const table = months.map(([m, rs]) => {
    const s = sums(rs, true);
    running += s.kargoGelir - s.kargoMaliyet;
    return { m, s, running };
  });

  return (
    <>
      <RealMarginCard data={data} />

      <div className="tiles fin-tiles">
        <StatTile label="Kargo geliri" value={money(t.kargoGelir)} expected="satıcı cüzdanlarından alınan kargo, iptaller düşülü" />
        <StatTile
          label="Bankadan ödenen"
          value={money(t.kargoMaliyet)}
          expected={active === "tumu" ? "kargo firmalarına giden" : `banka kargo ödemelerinin ${pct(share, 1)}'i (kargo geliri payı)`}
        />
        <StatTile
          label="Kullanılmamış avans"
          value={money(avans)}
          expected={`bugün kargo hesaplarında duran · ödenmemiş borç ${money(borc)}`}
          title="Firmanın son bakiyesi: Drive Kargo klasörüne bırakılan panel dökümünden, Rexven admin ekranından ya da elle kayıttan"
        />
        <StatTile
          label="Kargo marjı"
          value={money(t.kargoGelir - used)}
          tone={t.kargoGelir - used >= 0 ? "good" : "critical"}
          expected={`gerçek kullanım ${money(used)} ile · gelirin ${pct(t.kargoGelir - used, t.kargoGelir)}'i`}
        />
      </div>
      {(avans || borc) && data.carriers.length ? (
        <div className="banner">
          Dönem başındaki avans ve borç bakiyesi kayıtlı değil; bugünkü bakiyelerin tamamı bu döneme yazıldı. Bu yalnız başlangıçtan bugüne bakışta
          tam doğrudur.
        </div>
      ) : null}

      <section className="card">
        <div className="card-head">
          <h2>Aylık kargo · dolar</h2>
        </div>
        <div className="card-body">
          <p className="muted fin-note">
            Aylık tabloda maliyet bankadan ödenendir (Kargo / Lojistik kategorisi); avans ve borç düzeltmesi yukarıdaki kutularda. Stamps.com ve ShipStation'a ödemeler peşin bakiye yüklemesi olduğu için ay ay dalgalanır;
            birikimli fark daha doğru okunur. Banka ödemesi platforma ayrılmadığından platformlara kargo geliri oranında dağıtılır. FedEx'in Kuveyt kartından
            ödenen kısmı kart ekstresi yüklendikçe gelir.
          </p>
          {table.length ? (
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Ay</th>
                    <th className="num">Kargo geliri</th>
                    <th className="num">Kargo maliyeti</th>
                    <th className="num">Fark</th>
                    <th className="num">Birikimli</th>
                  </tr>
                </thead>
                <tbody>
                  {[...table].reverse().map(({ m, s, running: r }) => (
                    <tr key={m}>
                      <td>{month(m)}</td>
                      <td className="num">{money(s.kargoGelir)}</td>
                      <td className="num">{money(s.kargoMaliyet)}</td>
                      <td className={`num ${s.kargoGelir - s.kargoMaliyet < 0 ? "neg" : ""}`}>{money(s.kargoGelir - s.kargoMaliyet)}</td>
                      <td className={`num ${r < 0 ? "neg" : ""}`}>{money(r)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">Bu dönemde kargo hareketi yok.</div>
          )}
        </div>
      </section>

      <KargoChecks start={range[0]} end={range[1]} tick={tick} />

      <LabelCard data={data} active={active} />

      <ReconCard data={data} reload={reload} />

      {data.carriers.length ? (
        <section className="card">
          <div className="card-head">
            <h2>Kargo firmasına göre (tüm dolar platformları)</h2>
          </div>
          <div className="card-body">
            <p className="muted fin-note">
              Kullanılan = dönemde ödenen − avans artışı + borç artışı. Avans ve borç firmanın son bakiyesi (Drive Kargo klasöründeki
              panel dökümü ya da elle kayıt; dönem başı kaydı yok, sıfır sayıldı). Kargo geliri cüzdanda firmaya göre
              ayrılmıyor: Rexven sipariş kaydında taşıyıcı yok, bu yüzden firma başına kâr değil, firma başına maliyet gösterilir.
            </p>
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Firma</th>
                    <th className="num">Dönemde ödenen</th>
                    <th className="num">Avans (bugün)</th>
                    <th className="num">Borç (bugün)</th>
                    <th className="num">Kullanılan</th>
                    <th className="num">Pay</th>
                  </tr>
                </thead>
                <tbody>
                  {data.carriers.map((c) => (
                    <tr key={c.name}>
                      <td>{c.name}</td>
                      <td className="num">{c.usd ? money(c.usd) : "—"}</td>
                      <td className="num">{c.avans ? money(c.avans) : "—"}</td>
                      <td className="num">{c.borc ? money(c.borc) : "—"}</td>
                      <td className="num">
                        <strong>{money(c.kullanilan)}</strong>
                      </td>
                      <td className="num">{pct(c.kullanilan, data.carriers.reduce((n, x) => n + x.kullanilan, 0))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      ) : null}
    </>
  );
}

/** Sipariş başı: cüzdandan alınan kargo − Rexven'in satın aldığı etiket (firma bazında kâr). */
function LabelCard({ data, active }: { data: PlatformScreen; active: Pick }) {
  const lb = data.labels;
  if (!lb.from) return null;
  const by = new Map<string, { carrier: string; siparis: number; gelir: number; maliyet: number }>();
  for (const r of lb.rows) {
    if (active !== "tumu" && r.platform !== active) continue;
    const m = by.get(r.carrier) ?? { carrier: r.carrier, siparis: 0, gelir: 0, maliyet: 0 };
    m.siparis += r.siparis;
    m.gelir += r.gelir;
    m.maliyet += r.maliyet;
    by.set(r.carrier, m);
  }
  const list = [...by.values()].sort((a, b) => b.gelir - b.maliyet - (a.gelir - a.maliyet));
  const tot = list.reduce((t, r) => ({ siparis: t.siparis + r.siparis, gelir: t.gelir + r.gelir, maliyet: t.maliyet + r.maliyet }), { siparis: 0, gelir: 0, maliyet: 0 });
  const n = (v: number) => new Intl.NumberFormat("tr-TR").format(v);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Kargo firmasına göre kâr · sipariş eşleşmeli</h2>
      </div>
      <div className="card-body">
        <p className="muted fin-note">
          Her sipariş için satıcının cüzdanından alınan kargo ücreti, Rexven'in o sipariş için satın aldığı etiketin maliyetiyle eşleştirilir ({day(lb.from)} –{" "}
          {day(lb.until)}, Rexven etiket dökümü). Bankaya giden avans yüklemelerinden bağımsız, gerçekleşen kullanım.
          {lb.no_label?.siparis ? ` Etiketi dökümde bulunmayan ${n(lb.no_label.siparis)} sipariş (${money(lb.no_label.gelir)} kargo geliri) hesaba girmedi.` : ""}
          {lb.no_wallet?.siparis ? ` Cüzdanda kargo ödemesi görünmeyen ${n(lb.no_wallet.siparis)} etiket (${money(lb.no_wallet.maliyet)}) var.` : ""}
        </p>
        {list.length ? (
          <div className="table-wrap">
            <table className="board fin-table">
              <thead>
                <tr>
                  <th>Firma</th>
                  <th className="num">Sipariş</th>
                  <th className="num">Kargo geliri</th>
                  <th className="num">Etiket maliyeti</th>
                  <th className="num">Kâr</th>
                  <th className="num">Sipariş başı</th>
                  <th className="num">Marj %</th>
                </tr>
              </thead>
              <tbody>
                {list.map((r) => (
                  <tr key={r.carrier}>
                    <td>{r.carrier}</td>
                    <td className="num">{n(r.siparis)}</td>
                    <td className="num">{money(r.gelir)}</td>
                    <td className="num">{money(r.maliyet)}</td>
                    <td className={`num ${r.gelir - r.maliyet < 0 ? "neg" : ""}`}>
                      <strong>{money(r.gelir - r.maliyet)}</strong>
                    </td>
                    <td className="num">{money((r.gelir - r.maliyet) / r.siparis, "USD", 2)}</td>
                    <td className="num">{pct(r.gelir - r.maliyet, r.gelir)}</td>
                  </tr>
                ))}
                <tr className="pay-total">
                  <td>Toplam</td>
                  <td className="num">{n(tot.siparis)}</td>
                  <td className="num">{money(tot.gelir)}</td>
                  <td className="num">{money(tot.maliyet)}</td>
                  <td className="num">{money(tot.gelir - tot.maliyet)}</td>
                  <td className="num">{tot.siparis ? money((tot.gelir - tot.maliyet) / tot.siparis, "USD", 2) : "—"}</td>
                  <td className="num">{pct(tot.gelir - tot.maliyet, tot.gelir)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty">Bu dönemde eşleşen sipariş yok (cüzdan sipariş ayrıntısı 1 Temmuz 2026'dan itibaren tutulur).</div>
        )}
      </div>
    </section>
  );
}

/** Kargo mutabakatı: bankadan giden para, Rexven etiket kullanımı ve firmadaki bakiye birbirini tutuyor mu. */
function ReconCard({ data, reload }: { data: PlatformScreen; reload: () => void }) {
  const mt = data.mutabakat;
  const [form, setForm] = useState({ carrier: "FedEx", kind: "odeme", day: mt.until ?? "", amount: "", currency: "USD", note: "" });
  const [err, setErr] = useState<string | null>(null);
  if (!mt.from) return null;
  const names = Array.from(new Set([...mt.rows.map((r) => r.carrier), "FedEx"])).sort();
  // Lexware'den otomatik gelen faturalar listede tek tek durmaz (silinse de senkronda geri gelir)
  const lexware = mt.manual.filter((m) => m.note.startsWith("Lexware "));
  const own = mt.manual.filter((m) => !m.note.startsWith("Lexware "));

  async function save() {
    setErr(null);
    try {
      await api("/api/finance/platforms/kargo-manual", { method: "POST", body: JSON.stringify({ ...form, amount: form.amount.replace(",", ".") }) });
      setForm({ ...form, amount: "", note: "" });
      reload();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
    }
  }

  async function remove(id: number) {
    try {
      await api(`/api/finance/platforms/kargo-manual/${id}`, { method: "DELETE" });
      reload();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Silinemedi");
    }
  }

  // Açılış: dönem başında hesapta olması gereken avans; dönem içinde başlayan firmada ~0 olmalı
  const ok = (r: (typeof mt.rows)[number]) => Math.abs(r.acilis) / Math.max(r.kullanilan, r.odenen, 1) <= 0.15;

  return (
    <section className="card">
      <div className="card-head">
        <h2>Kargo mutabakatı · firmaya ödenen ↔ Rexven kullanımı</h2>
      </div>
      <div className="card-body">
        <p className="muted fin-note">
          {day(mt.from)} – {day(mt.until)}. Kullanılan: Rexven etiket dökümü. Ödenen: bankadaki kargo ödemeleri (aracı şirketler firmasına bağlı: UNA TX →
          Nestshipper, Yelmer → Mysys, Lorenda → ShipHunt) ve elle girilenler. Bakiye: firmanın son bakiyesi; Drive'da Pusula Okuma Klasörü → Kargo → firmanın klasörüne (ör. Kargo/Shipentegra) Excel, CSV ya da ekran görüntüsü
          bırakılınca kendiliğinden güncellenir; Rexven admin ekranının görüntüsü Kargo/Rexven admin klasörüne (sağ tık kaynağı ve günü gösterir). Açılış = bakiye
          − ödenen + kullanılan, yani dönem başında hesapta olması gereken avans. Dönem içinde başlayan bir firmada sıfıra yakın olmalı: büyük artı bulunamayan
          bir ödemeye, eksi etiket dökümünde olmayan bir kullanıma işaret eder.
        </p>
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Firma</th>
                <th className="num">Kullanılan</th>
                <th className="num">Ödenen</th>
                <th className="num">Fark</th>
                <th className="num">Bugünkü bakiye</th>
                <th className="num">Açılış (hesaplanan)</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {mt.rows.map((r) => (
                <tr key={r.carrier}>
                  <td>{r.carrier}</td>
                  <td className="num">{money(r.kullanilan)}</td>
                  <td className="num">{r.odenen ? money(r.odenen) : "—"}</td>
                  <td className={`num ${r.odenen - r.kullanilan < 0 ? "neg" : ""}`}>{money(r.odenen - r.kullanilan)}</td>
                  <td className="num" data-kaynak={r.bakiye_kaynak ?? "Bakiye kaydı yok"}>
                    {r.bakiye === null ? "—" : money(r.bakiye)}
                    {r.bakiye_kaynak ? (
                      <span className="muted">
                        {" "}
                        · {kargoTag(r.bakiye_kaynak)} {r.bakiye_gun ? dayS(r.bakiye_gun) : ""}
                      </span>
                    ) : null}
                  </td>
                  <td className="num">
                    <strong>{money(r.acilis)}</strong>
                  </td>
                  <td>
                    <span className={`badge ${ok(r) ? "good" : "warning"}`}>{ok(r) ? "tutarlı" : "bakılmalı"}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {mt.bills.length ? (
          <>
            <h3 className="fin-h3">Firma faturası ↔ Rexven kaydı</h3>
            <p className="muted fin-note">
              Firmanın kendi gönderi dökümünde kestiği etiketler, Rexven'in aynı günlerdeki etiket kaydıyla. Rexven sipariş gününü, firma etiket gününü yazdığı
              için gün gün değil, dökümün tamamı karşılaştırılır; %1 ve 500 $ üstü fazla kesim uyarı üretir.
            </p>
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Firma</th>
                    <th>Dönem</th>
                    <th className="num">Firmanın kestiği</th>
                    <th className="num">Rexven kaydı</th>
                    <th className="num">Fark</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {mt.bills.map((b) => (
                    <tr key={b.carrier}>
                      <td>{b.carrier}</td>
                      <td>
                        {day(b.from)} – {day(b.until)}
                      </td>
                      <td className="num">
                        {money(b.fatura)} <span className="muted">· {b.fatura_adet.toLocaleString("tr-TR")} etiket</span>
                      </td>
                      <td className="num">
                        {money(b.rexven)} <span className="muted">· {b.rexven_adet.toLocaleString("tr-TR")} etiket</span>
                      </td>
                      <td className={`num ${b.fark > 0 ? "neg" : ""}`}>
                        {money(b.fark)} <span className="muted">· {pct(b.fark, b.rexven)}</span>
                      </td>
                      <td>
                        {b.eksik?.length ? (
                          <span className="badge warning">eksik hesap: {b.eksik.join(", ")}</span>
                        ) : (
                          <span className={`badge ${b.uyari ? "warning" : "good"}`}>{b.uyari ? "fazla kesim" : "tutarlı"}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : null}

        <h3 className="fin-h3">Elle kayıt</h3>
        <p className="muted fin-note">
          Pusula'ya bağlı olmayan ödemeler (ör. FedEx, Kuveyt kartı) ve dökümü olmayan firmaların bakiyesi (Rexven "Kargo Wallet Bakiyeleri" ekranındaki
          InkTeo, Shipentegra, Shipink, ShipStation). Parknes, Nestshipper, ShipHunt, Mysys, ShipStation, FedEx dökümleri Drive Kargo klasöründen okunur.
          Aynı günün bakiyeleri toplanır (ShipStation ABD + DE + UK gibi).
        </p>
        <div className="controls">
          <select aria-label="Firma" value={form.carrier} onChange={(e) => setForm({ ...form, carrier: e.target.value })}>
            {names.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
          <select aria-label="Tür" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            <option value="odeme">Ödeme</option>
            <option value="bakiye">Bakiye</option>
          </select>
          <input type="date" aria-label="Tarih" value={form.day} onChange={(e) => setForm({ ...form, day: e.target.value })} />
          <input inputMode="decimal" placeholder="Tutar" aria-label="Tutar" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
          <select aria-label="Para birimi" value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })}>
            {["USD", "TRY", "EUR", "GBP"].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
          <input placeholder="Not (ör. FedEx paneli Kasım toplamı)" aria-label="Not" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
          <button className="btn primary" disabled={!form.amount || !form.day} onClick={save}>
            Ekle
          </button>
        </div>
        {err ? <div className="banner error">{err}</div> : null}
        {lexware.length ? (
          <p className="muted fin-note">
            Lexware'den otomatik: {lexware.length} ödenmiş fatura ({Array.from(new Set(lexware.map((m) => m.carrier))).join(", ")}), son{" "}
            {day(lexware[0].day)}. Her senkronda yenilenir; elle girmeye gerek yok.
          </p>
        ) : null}
        {own.length ? (
          <div className="table-wrap">
            <table className="board fin-table">
              <thead>
                <tr>
                  <th>Tarih</th>
                  <th>Firma</th>
                  <th>Tür</th>
                  <th className="num">Tutar</th>
                  <th>Not</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {own.map((m) => (
                  <tr key={m.id}>
                    <td>{day(m.day)}</td>
                    <td>{m.carrier}</td>
                    <td>{m.kind === "odeme" ? "Ödeme" : "Bakiye"}</td>
                    <td className="num">{money(m.amount, m.currency, 2)}</td>
                    <td className="muted">{m.note}</td>
                    <td>
                      <button className="btn" onClick={() => remove(m.id)}>
                        Sil
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </section>
  );
}

interface KargoChecksData {
  samples: { carrier: string; day: string; order_id: string; platform: PlatformId; kesilen: number; etiket: number; firma: number; fark: number; marj: number; durum: "ok" | "dusuk" | "zarar" }[];
  weeks: {
    carrier: string;
    from: string;
    until: string;
    firma_adet: number;
    rexven_adet: number;
    firma: number;
    rexven: number;
    satici: number;
    kayit_marj: number;
    gercek_marj: number;
  }[];
  dokum_yok: string[];
  from: string | null;
  until: string | null;
  alerts: { carrier: string; kind: "zarar" | "fiyat" | "marj" | "fatura"; text: string; orders: { day: string; order_id: string; kesilen: number; etiket: number }[] }[];
}

const CHECK_LABEL = { ok: "doğru", dusuk: "marj düşük", zarar: "zararına" } as const;
const pct1 = (v: number) => `%${v.toLocaleString("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`;
const CHECK_TONE = { ok: "good", dusuk: "warning", zarar: "critical" } as const;
const ALERT_LABEL = { zarar: "Zararına etiket", fiyat: "Fiyat artışı", marj: "Marj düşüşü", fatura: "Firma faturası fazla" } as const;

/** Firma başına dönemin beş diliminden rastgele birer sipariş ve son haftanın kargo uyarıları. */
function KargoChecks({ start, end, tick }: { start: string; end: string; tick: number }) {
  const [seed, setSeed] = useState(() => new Date().toISOString().slice(0, 10));
  const { data, error } = useFin<KargoChecksData>(`/api/finance/platforms/kargo-checks?start=${start}&end=${end}&seed=${seed}`, tick);
  if (!data) return error ? <div className="banner error">Kargo kontrolleri alınamadı: {error.message}</div> : null;
  const carriers = Array.from(new Set(data.samples.map((s) => s.carrier)));

  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Kargo uyarıları · {data.until ? `${day(data.from)} – ${day(data.until)}` : "döküm yok"}</h2>
        </div>
        <div className="card-body">
          <p className="muted fin-note">
            Etiket dökümünün son haftası, önceki dört haftayla karşılaştırılır: zararına etiket (etiket, satıcıdan kesilen kargodan pahalı), etiket başı
            maliyette %15 üstü artış, marjda 5 puandan fazla düşüş. Satıcıdan kesilen de neredeyse aynı oranda arttıysa (5 puan içinde) fiyat uyarısı
            çıkmaz: gönderi karışımı değişmiştir (ör. küçükler InkTeo'ya, büyükler Nestshipper'a geçti). Firmanın kendi gönderi dökümü yüklüyse (Parknes) firmanın kestiği Rexven kaydıyla da karşılaştırılır. Uyarılar yeni
            döküm yüklendikçe güncellenir ve yeni olanlar Cliq'ten kişisel mesajla gelir.
          </p>
          {data.alerts.length ? (
            data.alerts.map((a) => (
              <div key={`${a.carrier}-${a.kind}`} className="banner" style={{ marginBottom: 8 }}>
                <strong>
                  {a.carrier} · {ALERT_LABEL[a.kind]}
                </strong>
                : {a.text}
                {a.orders.length ? (
                  <div className="muted" style={{ marginTop: 4 }}>
                    En kötü siparişler:{" "}
                    {a.orders.map((o) => `${o.order_id} (${dayS(o.day)}: kesilen ${money(o.kesilen, "USD", 2)}, etiket ${money(o.etiket, "USD", 2)})`).join(" · ")}
                  </div>
                ) : null}
              </div>
            ))
          ) : (
            <div className="empty">Son haftada kargo uyarısı yok.</div>
          )}
        </div>
      </section>

      <section className="card" data-share>
        <div className="card-head">
          <h2>Rastgele kontrol · kargo firmasının kendi dökümüne göre · {day(start)} – {day(end)}</h2>
          <button className="btn" data-share-skip onClick={() => setSeed(Math.random().toString(36).slice(2, 8))}>
            Yeni örnek
          </button>
          {carriers.length || data.weeks.length ? (
            <ShareButton finans buyuk kart="kargo-kontrol" baslik={`Rastgele kargo kontrolü · ${day(start)} – ${day(end)}`} />
          ) : null}
        </div>
        <div className="card-body">
          <p className="muted fin-note">
            Örnekler yalnız kargo firmasının kendi panel dökümünden seçilir (Rexven'in iki kaydını birbiriyle kıyaslamaz). Döküm etiket numarası veriyorsa
            (ShipHunt) sipariş sipariş: satıcıdan kesilen ↔ firmanın aynı gönderi için kestiği (etiket − iade + ek ücret) ↔ Rexven kaydı. Vermiyorsa
            (Parknes, Nestshipper) rastgele haftalar, etiket başına; Rexven sipariş gününü firma etiket gününü yazdığı için Rexven haftası 1 gün geriden
            alınır, hafta sınırında yine birkaç puan oynama olur.
          </p>
          {carriers.length ? (
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Firma</th>
                    <th>Tarih</th>
                    <th>Sipariş</th>
                    <th>Platform</th>
                    <th className="num">Satıcıdan kesilen</th>
                    <th className="num">Firmanın kestiği</th>
                    <th className="num">Rexven kaydı</th>
                    <th className="num">Fark</th>
                    <th className="num">Gerçek marj</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.samples.map((s, i) => (
                    <tr key={`${s.carrier}-${s.order_id}`} className={i > 0 && data.samples[i - 1].carrier !== s.carrier ? "fin-sub" : undefined}>
                      <td>{i === 0 || data.samples[i - 1].carrier !== s.carrier ? <strong>{s.carrier}</strong> : ""}</td>
                      <td>{day(s.day)}</td>
                      <td className="tabular">{s.order_id}</td>
                      <td>{LABEL[s.platform] ?? s.platform}</td>
                      <td className="num">{money(s.kesilen, "USD", 2)}</td>
                      <td className="num">
                        <strong>{money(s.firma, "USD", 2)}</strong>
                      </td>
                      <td className={`num ${s.etiket !== s.firma ? "neg" : "muted"}`}>{money(s.etiket, "USD", 2)}</td>
                      <td className={`num ${s.fark < 0 ? "neg" : ""}`}>{money(s.fark, "USD", 2)}</td>
                      <td className={`num ${s.marj < 0 ? "neg" : ""}`}>%{s.marj.toLocaleString("tr-TR")}</td>
                      <td>
                        <span className={`badge ${CHECK_TONE[s.durum]}`}>{CHECK_LABEL[s.durum]}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {data.weeks.length ? (
            <>
              <h3 className="fin-h3">Rastgele haftalar · etiket başına</h3>
              <div className="table-wrap">
                <table className="board fin-table">
                  <thead>
                    <tr>
                      <th>Firma</th>
                      <th>Hafta</th>
                      <th className="num">Etiket (firma / Rexven)</th>
                      <th className="num">Satıcıdan kesilen</th>
                      <th className="num">Firmanın kestiği</th>
                      <th className="num">Rexven kaydı</th>
                      <th className="num">Kayda göre marj</th>
                      <th className="num">Gerçek marj</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.weeks.map((w, i) => (
                      <tr key={`${w.carrier}-${w.from}`} className={i > 0 && data.weeks[i - 1].carrier !== w.carrier ? "fin-sub" : undefined}>
                        <td>{i === 0 || data.weeks[i - 1].carrier !== w.carrier ? <strong>{w.carrier}</strong> : ""}</td>
                        <td>
                          {day(w.from)} – {day(w.until)}
                        </td>
                        <td className="num">
                          {w.firma_adet.toLocaleString("tr-TR")} / {w.rexven_adet.toLocaleString("tr-TR")}
                        </td>
                        <td className="num">{money(w.satici, "USD", 2)}</td>
                        <td className="num">
                          <strong>{money(w.firma, "USD", 2)}</strong>
                        </td>
                        <td className="num">{money(w.rexven, "USD", 2)}</td>
                        <td className="num">{pct1(w.kayit_marj)}</td>
                        <td className={`num ${w.gercek_marj < w.kayit_marj - 2 ? "neg" : ""}`}>
                          <strong>{pct1(w.gercek_marj)}</strong>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : null}
          {!carriers.length && !data.weeks.length ? <div className="empty">Bu dönemde firma dökümü yok.</div> : null}
          {data.dokum_yok.length ? (
            <p className="muted fin-note">
              Kendi dökümü yüklenmemiş, kontrol edilemeyen: {data.dokum_yok.join(", ")}. Panellerinden işlem dökümü gelince eklenir.
            </p>
          ) : null}
        </div>
      </section>
    </>
  );
}

interface ProducerChecksData {
  denge: {
    from: string;
    until: string;
    yazilan: number;
    odenen: number;
    bakiye_bas: number;
    bakiye_son: number;
    artis: number;
    fark: number;
    kisa: boolean;
    uyari: boolean;
  } | null;
  odemeler: {
    from: string | null;
    until: string | null;
    rows: {
      day: string;
      sirket: string;
      alici: string;
      tutar: number;
      currency: string;
      rexven_gun: string | null;
      rexven_tutar: number | null;
      uretici: string;
      karar: string;
    }[];
  };
}

const KARAR: Record<string, string> = { guven: "güvenilir işaretli", riskli: "riskli işaretli", acik: "uyarı açık", kapandi: "kapandı" };

/** Ürün tarafı bağımsız kontrol: üreticiye giden para bankadan izlenir (ürün maliyeti dışarıdan faturalanmaz). */
function ProducerChecks({ start, end, tick }: { start: string; end: string; tick: number }) {
  const [seed, setSeed] = useState(() => new Date().toISOString().slice(0, 10));
  const { data, error } = useFin<ProducerChecksData>(`/api/finance/platforms/product-checks?start=${start}&end=${end}&seed=${seed}`, tick);
  if (!data) return error ? <div className="banner error">Üretici kontrolü alınamadı: {error.message}</div> : null;
  const d = data.denge;
  const rows = data.odemeler.rows;

  return (
    <section className="card" data-share>
      <div className="card-head">
        <h2>Üreticiye giden para · banka ↔ Rexven</h2>
        <button className="btn" data-share-skip onClick={() => setSeed(Math.random().toString(36).slice(2, 8))}>
          Yeni örnek
        </button>
        {d || rows.length ? <ShareButton finans buyuk kart="uretici-kontrol" baslik={`Üreticiye giden para · ${day(start)} – ${day(end)}`} /> : null}
      </div>
      <div className="card-body">
        <p className="muted fin-note">
          Ürün maliyetinin dışarıda bağımsız bir izi yok; tek iz bankadan üreticiye giden ödeme. Denge: Rexven'in üreticilere yazdığı = bankadan ödenen +
          üretici cüzdanlarındaki bakiye artışı (LLC, dolar; dönem uçları bakiye kayıt günlerine hizalanır). Açıklanmayan fark yazılanın %2'sini aşarsa
          uyarı. Altta rastgele beş banka ödemesi: Rexven'de aynı tutarlı üretici cüzdan çekimi var mı.
        </p>
        {d?.kisa ? (
          <p className="muted fin-note">
            Dönem 60 günden kısa: bankadan çıkış ile Rexven'deki çekim arasında birkaç gün olduğundan dönem ucundaki tek büyük ödeme farkı ±%10
            oynatabilir; uyarı uzun dönemde verilir.
          </p>
        ) : null}
        {d ? (
          <div className="tiles fin-tiles">
            <StatTile label="Rexven'in üreticiye yazdığı" value={money(d.yazilan)} expected={`${day(d.from)} – ${day(d.until)}`} />
            <StatTile label="Bankadan üreticiye giden" value={money(d.odenen)} expected="Tedarikçi + Üretici ödemesi" />
            <StatTile label="Üretici bakiyesi artışı" value={money(d.artis)} expected={`${money(d.bakiye_bas)} → ${money(d.bakiye_son)}`} />
            <StatTile
              label="Açıklanmayan"
              value={money(d.fark)}
              tone={d.uyari ? "critical" : d.kisa ? undefined : "good"}
              expected={`yazılanın ${pct(d.fark, d.yazilan)}'i · eksi: bankadan fazla gitmiş`}
            />
          </div>
        ) : (
          <div className="empty">Dönem için üretici bakiyesi kaydı yok.</div>
        )}
        {rows.length ? (
          <>
            <h3 className="fin-h3">
              Rastgele banka ödemeleri · {day(data.odemeler.from)} – {day(data.odemeler.until)}
            </h3>
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Tarih</th>
                    <th>Alıcı (banka)</th>
                    <th className="num">Bankadan giden</th>
                    <th>Rexven çekimi</th>
                    <th className="num">Rexven tutarı</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={`${r.day}-${r.alici}-${r.tutar}`}>
                      <td>{day(r.day)}</td>
                      <td>
                        {r.alici}
                        <div className="muted">{r.sirket === "tr" ? "Rexven TR" : "Rexven LLC"}</div>
                      </td>
                      <td className="num">{money(r.tutar, r.currency, 2)}</td>
                      <td>{r.rexven_gun ? `${day(r.rexven_gun)} · ${r.uretici || "—"}` : <span className="muted">bulunamadı</span>}</td>
                      <td className="num">{r.rexven_tutar === null ? "—" : money(r.rexven_tutar, r.currency, 2)}</td>
                      <td>
                        {r.rexven_gun ? (
                          <span className="badge good">eşleşti</span>
                        ) : (
                          <span className={`badge ${r.karar === "guven" ? "good" : "warning"}`}>{KARAR[r.karar] ?? "karşılığı yok"}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : null}
      </div>
    </section>
  );
}

/** Kargo firmasının kendi kaydına göre gerçek marj: Rexven'in etiket kaydından bağımsız. */
function RealMarginCard({ data }: { data: PlatformScreen }) {
  const g = data.gercek;
  if (!g || (!g.rows.length && !g.bekleyen.length && !g.eksik?.length)) return null;
  const f1 = (v: number | null) => (v === null ? "—" : `%${v.toLocaleString("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`);
  return (
    <section className="card" data-share>
      <div className="card-head">
        <h2>Gerçek kargo marjı · kargo firmasının kendi kaydına göre</h2>
        {g.rows.length ? <ShareButton finans buyuk kart="gercek-kargo-marji" baslik="Gerçek kargo marjı" /> : null}
      </div>
      <div className="card-body">
        <p className="muted fin-note">
          Rexven'in etiket kaydı da satıcıdan kesilen de Rexven'in kaydıdır; asıl soru kargo firmasının gerçekte ne kestiği. Firmanın kendi kaydı üç yoldan
          gelir: gönderi dökümü (Parknes defteri), faturası (DHL Almanya, Lexware) ya da firma panelinden girilen iki tarihli avans bakiyesi ve bankadan
          giden yüklemeler (kullanım = açılış + yükleme − kapanış). Firmanın birden çok hesabı varsa (Nestshipper: Aspol, Atölye) Rexven'deki etiketler
          siparişin üreticisine göre hesaplara ayrılır; ayrım sipariş bazlı cüzdan taramasının geldiği güne kadardır. Gerçek marj kayıttakinden 2 puan
          düşükse uyarı çıkar ve Cliq'e gelir.
        </p>
        {g.rows.length ? (
          <div className="table-wrap">
            <table className="board fin-table">
              <thead>
                <tr>
                  <th>Firma</th>
                  <th>Kaynak</th>
                  <th>Dönem</th>
                  <th className="num">Satıcıdan kesilen</th>
                  <th className="num">Firmanın kestiği</th>
                  <th className="num">Rexven kaydı</th>
                  <th className="num">Fark</th>
                  <th className="num">Kayda göre marj</th>
                  <th className="num">Gerçek marj</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {g.rows.map((r) => (
                  <tr key={r.carrier}>
                    <td>
                      <strong>{r.carrier}</strong>
                    </td>
                    <td className="muted">{r.kaynak}</td>
                    <td>
                      {day(r.from)} – {day(r.until)}
                    </td>
                    <td className="num">{money(r.satici)}</td>
                    <td className="num">{money(r.firma)}</td>
                    <td className="num">{money(r.rexven)}</td>
                    <td className={`num ${r.fark > 0 ? "neg" : ""}`}>{money(r.fark)}</td>
                    <td className="num">{f1(r.kayit_marj)}</td>
                    <td className="num">
                      <strong>{f1(r.gercek_marj)}</strong>
                    </td>
                    <td>
                      <span className={`badge ${r.uyari ? "warning" : "good"}`}>{r.uyari ? "marj korunmuyor" : "marj korunuyor"}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {g.eksik?.length ? (
          <p className="muted fin-note">
            Eksik hesap: {g.eksik.map((e) => `${e.carrier} (${e.hesap.join(", ")} dökümü yüklenmedi)`).join(", ")}. Rexven tek satırda tutuyor; tüm
            hesaplar gelmeden karşılaştırılmaz, yoksa marj yanlış yüksek çıkar.
          </p>
        ) : null}
        {g.bekleyen.length ? (
          <p className="muted fin-note">
            İkinci bakiye bekleniyor: {g.bekleyen.map((b) => `${b.carrier} (${day(b.day)})`).join(", ")}. Firmanın güncel panel dökümü Drive Kargo klasörüne bırakılınca
            (ya da bakiye aşağıdaki elle kayıt formundan girilince) aradaki gerçek kullanım hesaplanır.
          </p>
        ) : null}
      </div>
    </section>
  );
}

/** Kargo bakiyesinin kaynağının kısa adı; tam not sağ tıkta. */
function kargoTag(source: string): string {
  if (/dökümü|ledger/i.test(source)) return "döküm";
  if (/panel ekranı/i.test(source)) return "ekran";
  if (/rexven admin/i.test(source)) return "admin";
  return "elle";
}
