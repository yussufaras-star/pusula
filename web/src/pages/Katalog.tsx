import { useState } from "react";

import { api, ApiError, usePolling } from "../api";
import { day, levelsText, monthName, MonthPicker, rate, ScenarioBar, scenarioAdvice, thisMonth, usd } from "../components/ScenarioBar";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { int, num, type Tone } from "../format";
import type { CompanyLive, KatalogNew, KatalogPayload, KatalogProduct } from "../types";

const DURUM: Record<KatalogNew["durum"], string> = { aday: "Onay bekliyor", onayli: "Sayılıyor", red: "Sayılmaz" };
const TUR: Record<string, string> = { tip: "Yeni ürün tipi", ulke: "Yeni ülkede yeni üretici" };

function NewRow({ r, rate: perUnit, canDecide, onDone }: { r: KatalogNew; rate: number; canDecide: boolean; onDone: () => void }) {
  const [tur, setTur] = useState<string>(r.tur ?? "tip");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const decide = async (durum: KatalogNew["durum"]) => {
    setBusy(true);
    setErr(null);
    try {
      await api(`/api/katalog/yeni/${r.product_id}`, { method: "POST", body: JSON.stringify({ durum, tur: durum === "onayli" ? tur : null }) });
      onDone();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
    } finally {
      setBusy(false);
    }
  };
  return (
    <tr>
      <td className="name wrap">
        {r.name ?? `Ürün ${r.product_id}`}
        {err ? <div className="sub warn-text">{err}</div> : null}
      </td>
      <td>{day(r.ilk_gun)}</td>
      <td>
        {DURUM[r.durum]}
        <div className="sub">{r.durum === "onayli" ? `${r.tur ? TUR[r.tur] : ""} · ${day(r.bitis)}'e kadar` : ""}</div>
      </td>
      <td className="num">{int(r.bu_ay)}</td>
      <td className="num">{r.sayilir ? usd(r.bu_ay * perUnit) : "—"}</td>
      {canDecide ? (
        <td>
          {r.durum === "aday" ? (
            <div className="controls">
              <select className="f-input" value={tur} onChange={(e) => setTur(e.target.value)} aria-label="Neden yeni">
                <option value="tip">{TUR.tip}</option>
                <option value="ulke">{TUR.ulke}</option>
              </select>
              <button className="btn sm primary" disabled={busy} onClick={() => decide("onayli")}>
                Onayla
              </button>
              <button className="btn sm" disabled={busy} onClick={() => decide("red")}>
                Sayılmaz
              </button>
            </div>
          ) : (
            <button className="btn sm" disabled={busy} onClick={() => decide("aday")}>
              Geri al
            </button>
          )}
        </td>
      ) : null}
    </tr>
  );
}

const MAX_HITS = 30;
const fold = (s: string) => s.toLocaleLowerCase("tr-TR");

/** En çok satanlar; aramada ayın bütün ürünleri. Yönetici bir ürünü seçili aydan itibaren yeni ürün sayabilir. */
function TopProducts({ all, top, added, canAdd, month, onDone }: {
  all: KatalogProduct[];
  top: KatalogProduct[];
  added: Map<number, KatalogNew["durum"]>;
  canAdd: boolean;
  month: string;
  onDone: () => void;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [tur, setTur] = useState("tip");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const query = fold(q.trim());
  const rows = query ? all.filter((p) => fold(p.name ?? String(p.product_id)).includes(query) || String(p.product_id) === query).slice(0, MAX_HITS) : top;
  const add = async (id: number) => {
    setBusy(true);
    setErr(null);
    try {
      await api(`/api/katalog/ekle/${id}`, { method: "POST", body: JSON.stringify({ month, tur }) });
      setOpen(null);
      onDone();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Eklenemedi");
    } finally {
      setBusy(false);
    }
  };
  if (!all.length) return <div className="empty">Bu ay için ürün verisi yok.</div>;
  return (
    <>
      <input
        className="f-input kt-search"
        type="search"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder={`${int(all.length)} ürün içinde ara`}
        aria-label="Ürün ara"
      />
      {rows.length ? (
        <table className="board">
          <tbody>
            {rows.map((p) => {
              const state = added.get(p.product_id);
              return (
                <tr key={p.product_id}>
                  <td className="name wrap">
                    {p.name ?? `Ürün ${p.product_id}`}
                    {open === p.product_id ? (
                      <div className="controls kt-add">
                        <select className="f-input" value={tur} onChange={(e) => setTur(e.target.value)} aria-label="Neden yeni">
                          <option value="tip">{TUR.tip}</option>
                          <option value="ulke">{TUR.ulke}</option>
                        </select>
                        <button className="btn sm primary" disabled={busy} onClick={() => add(p.product_id)}>
                          {monthName(month)} itibarıyla say
                        </button>
                        <button className="btn sm" disabled={busy} onClick={() => setOpen(null)}>
                          Vazgeç
                        </button>
                        {err ? <div className="sub warn-text">{err}</div> : null}
                      </div>
                    ) : null}
                  </td>
                  <td className="num">{int(p.urun)}</td>
                  {canAdd ? (
                    <td className="kt-act">
                      {state === "onayli" ? (
                        <span className="sub">yeni ürün</span>
                      ) : open !== p.product_id ? (
                        <button className="btn sm" onClick={() => { setOpen(p.product_id); setErr(null); }}>
                          Yeni ürün olarak ekle
                        </button>
                      ) : null}
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <div className="empty">"{q}" ile eşleşen ürün yok.</div>
      )}
    </>
  );
}

const clockFmt = new Intl.DateTimeFormat("tr-TR", { hour: "2-digit", minute: "2-digit" });
const signed = (v: number | null) => (v === null ? "—" : `%${v > 0 ? "+" : ""}${num(v)}`);
const toneOf = (v: number | null): Tone => (v === null ? "neutral" : v > 0 ? "good" : v < 0 ? "critical" : "neutral");
const pctOf = (a: number | null, b: number | null) => (a !== null && b ? Math.round(((a - b) / b) * 1000) / 10 : null);

/** Bu ayın canlı satırı: bugün şu ana kadar, bugün dahil ay, bir üst senaryoya kalan, son 14 gün. */
function LiveTiles({ c }: { c: CompanyLive }) {
  const vsYesterday = pctOf(c.bugun, c.dun_ayni);
  return (
    <div className="tiles four">
      <StatTile
        label="Bugün şu ana kadar"
        value={c.bugun !== null ? int(c.bugun) : "—"}
        unit="ürün"
        expected={c.asof ? (c.dun_ayni !== null ? `${clockFmt.format(new Date(c.asof))} · dün bu saatte ${int(c.dun_ayni)}` : clockFmt.format(new Date(c.asof))) : "saat başı gelir"}
        tone={toneOf(vsYesterday)}
        badge={vsYesterday !== null ? signed(vsYesterday) : undefined}
      />
      <StatTile
        label="Rexven bu ay"
        value={int(c.toplam)}
        unit="ürün"
        expected={c.gecen_ay ? `geçen ay aynı güne kadar ${int(c.gecen_ay.rexven)}` : c.bugun_dahil ? "bugün dahil" : "kapanmış günler"}
        tone={toneOf(c.gecen_ay?.degisim ?? null)}
        badge={c.gecen_ay?.degisim != null ? signed(c.gecen_ay.degisim) : undefined}
      />
      {c.kalan !== null ? (
        <StatTile
          label={`${c.hedef_ad} senaryoya kalan`}
          value={int(c.kalan)}
          unit="ürün"
          expected={c.gunluk_gereken !== null ? `günde ${int(c.gunluk_gereken)} gerekiyor · son 7 gün ort. ${int(c.hiz7)}` : ""}
          tone={c.yetisir === null ? "neutral" : c.yetisir ? "good" : "warning"}
          badge={c.yetisir === null ? undefined : c.yetisir ? "hız yetiyor" : "hız yetmiyor"}
        />
      ) : (
        <StatTile label="Günlük hız" value={int(c.hiz7)} unit="ürün" expected="son 7 günün ortalaması" />
      )}
      <div className="card tile">
        <div className="label">Son {c.egri.length} gün</div>
        <Sparkline values={c.egri} label={`Rexven son ${c.egri.length} gün ürün`} />
        <div className="foot">
          <span>dün {c.dun !== null ? int(c.dun) : "—"} ürün</span>
        </div>
      </div>
    </div>
  );
}

/** İş geliştirme: unvan, prim (Rexven ürünü + yeni ürünler), katalog ve yeni ürün adayları. */
export function KatalogPage() {
  const [month, setMonth] = useState(thisMonth);
  const { data, error, refresh } = usePolling<KatalogPayload>(`/api/katalog?month=${month}`, 10 * 60_000);
  const t = data?.team;
  const closed = !!data?.kapandi;
  const pending = data?.yeni.filter((r) => r.durum === "aday").length ?? 0;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>
            İş geliştirme{" "}
            {data?.canli?.asof && Date.now() - new Date(data.canli.asof).getTime() < 90 * 60_000 ? (
              <span className="ml-pulse" title="Son saatin verisi" aria-label="canlı" />
            ) : null}
          </h1>
          <div className="sub">
            {data?.kisi ?? "Talha Kuz"} · {data?.unvan ?? "İş geliştirme"} · prim = Rexven'in toplam ürünü × senaryo oranı + yeni ürünlerin satışı ×
            0,09 $
          </div>
        </div>
        <MonthPicker month={month} onChange={setMonth} />
      </div>
      {error ? <div className="banner error">Katalog alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && t ? (
        <>
          {t.hedef === null ? (
            <div className="banner">{monthName(month)} için senaryo yok: prim Ocak 2027'de başlıyor.</div>
          ) : (
            <p className="mp-advice">
              {levelsText(t, data.oranlar, int, rate)}. {scenarioAdvice(t, closed, "ürün", int)}
            </p>
          )}
          {data.canli ? <LiveTiles c={data.canli} /> : null}
          <div className="tiles four">
            <StatTile
              label={closed ? "Prim" : "Prim (ay sonu tahmini)"}
              value={usd(closed ? data.prim : data.tahmin_prim)}
              expected={closed ? "ay kapandı" : `bugüne kadar ${usd(data.prim)}`}
            />
            <StatTile
              label="1 · Tüm katalog"
              value={usd(closed ? data.parca1.prim : data.parca1.tahmin_prim)}
              expected={`Rexven ${int(t.toplam)} ürün × ${rate(closed ? t.oran : t.tahmin_oran)}`}
              title="Rexven'in o ay gönderdiği bütün ürünler × senaryo oranı (mentor oranının üçte biri)"
            />
            <StatTile
              label="2 · Yeni ürünler"
              value={usd(closed ? data.parca2.prim : data.parca2.tahmin_prim)}
              expected={`${int(data.parca2.urun)} satış × ${rate(data.yeni_oran)}`}
              title="Onaylı yeni ürünlerin satışı, kataloğa girdiği yılın sonuna kadar; 1. parçada da sayılır, bu ek"
            />
            <StatTile label="Satılan ürün çeşidi" value={int(data.urunler.cesit)} expected={`veri ${day(data.veri_sonu)} sonuna kadar`} />
          </div>

          <section className="card mp-board">
            <div className="card-head">
              <h2>Rexven bu ay</h2>
              <span className="hint">{t.hedef ? `ürün başı ${data.oranlar.map(rate).join(" / ")} (${t.adlar.join(" / ")})` : "ürün"}</span>
            </div>
            <div className="card-body">
              <ScenarioBar team={t} closed={closed} />
              {t.hedef && data.parca1.olursa && !closed ? (
                <p className="muted fn-note">
                  Bu hızla 1. parça: {t.adlar.map((s, i) => `${s} olursa ${usd(data.parca1.olursa?.[i])}`).join(" · ")}.
                </p>
              ) : null}
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>Yeni ürünler</h2>
              <span className="hint">
                2027'de ilk kez satılan ürünler aday olarak düşer; en çok satanlardan da eklenebilir{pending ? ` · ${pending} onay bekliyor` : ""} · sayılan: yeni ürün tipi ya da yeni
                ülkede yeni üretici; renk, beden, desen ya da başka üretici sayılmaz
              </span>
            </div>
            <div className="card-body">
              {data.yeni.length ? (
                <div className="table-wrap">
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Ürün</th>
                        <th>Başlangıç</th>
                        <th>Durum</th>
                        <th className="num">Bu ay satış</th>
                        <th className="num">Prim</th>
                        {data.karar_verebilir ? <th>Karar</th> : null}
                      </tr>
                    </thead>
                    <tbody>
                      {data.yeni.map((r) => (
                        <NewRow key={r.product_id} r={r} rate={data.yeni_oran} canDecide={data.karar_verebilir} onDone={refresh} />
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="empty">Henüz yeni ürün yok. 1 Ocak 2027'den sonra kataloğa giren ilk ürün satılınca burada görünür; aşağıdaki listeden de ekleyebilirsin.</div>
              )}
            </div>
          </section>

          <div className="grid-2 kt-grid">
            <section className="card">
              <div className="card-head">
                <h2>En çok satan ürünler</h2>
                <span className="hint">{monthName(month)} · adet</span>
              </div>
              <div className="card-body">
                <TopProducts
                  all={data.urunler.tum ?? data.urunler.top}
                  top={data.urunler.top}
                  added={new Map(data.yeni.map((r) => [r.product_id, r.durum]))}
                  canAdd={data.karar_verebilir && month >= "2027-01"}
                  month={month}
                  onDone={refresh}
                />
              </div>
            </section>
            <section className="card">
              <div className="card-head">
                <h2>Aylık</h2>
                <span className="hint">Rexven toplam ürün ve satılan ürün çeşidi</span>
              </div>
              <div className="card-body">
                {data.trend.length ? (
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Ay</th>
                        <th className="num">Ürün</th>
                        <th className="num">Çeşit</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.trend.map((r) => (
                        <tr key={r.month}>
                          <td>{monthName(r.month)}</td>
                          <td className="num">{int(r.urun)}</td>
                          <td className="num">{r.cesit ? int(r.cesit) : "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <div className="empty">Henüz veri yok.</div>
                )}
              </div>
            </section>
          </div>
          <p className="muted fn-note">
            Ürün adetleri Rexven veritabanından her sabah 09:00'da gelir; Pusula'ya yalnız toplamlar yazılır (gün gün Rexven geneli, ay ay ürün
            başına adet). Yeni ürünün sayılması için yönetici onayı gerekir; onaylanan ürün başladığı aydan o yılın sonuna kadar sayılır. Listeden eklenen ürün seçili aydan başlar. Prim
            ödemeyle birlikte yapılır ve Finans → Maaş & prim → Ay ödeme tablosuna buradan geçer.
          </p>
        </>
      ) : null}
    </>
  );
}
