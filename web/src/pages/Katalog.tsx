import { useState } from "react";

import { api, ApiError, usePolling } from "../api";
import { day, levelsText, monthName, MonthPicker, rate, SCENARIO, ScenarioBar, scenarioAdvice, thisMonth, usd } from "../components/ScenarioBar";
import { StatTile } from "../components/StatTile";
import { int } from "../format";
import type { KatalogNew, KatalogPayload } from "../types";

const DURUM: Record<KatalogNew["durum"], string> = { aday: "Onay bekliyor", onayli: "Sayılıyor", red: "Sayılmaz" };
const TUR: Record<string, string> = { tip: "Yeni ürün tipi", ulke: "Yeni ülkede yeni üretici" };

function NewRow({ r, canDecide, onDone }: { r: KatalogNew; canDecide: boolean; onDone: () => void }) {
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
      <td className="num">{r.sayilir ? usd(r.bu_ay * 0.1) : "—"}</td>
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

/** Mentorluk · Katalog ve tedarik geliştirme: unvan, prim (Rexven ürünü + yeni ürünler), katalog ve yeni ürün adayları. */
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
          <h1>Katalog ve tedarik geliştirme</h1>
          <div className="sub">
            {data?.kisi ?? "Talha Kuz"} · {data?.unvan ?? "Katalog ve tedarik geliştirme"} · prim = Rexven'in toplam ürünü × senaryo oranı + yeni ürünlerin satışı ×
            0,10 $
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
              title="Onaylı yeni ürünlerin satışı, kataloğa girdiği günden 12 ay"
            />
            <StatTile label="Satılan ürün çeşidi" value={int(data.urunler.cesit)} expected={`veri ${day(data.veri_sonu)} sonuna kadar`} />
          </div>

          <section className="card mp-board">
            <div className="card-head">
              <h2>Rexven bu ay</h2>
              <span className="hint">{t.hedef ? `ürün başı ${data.oranlar.map(rate).join(" / ")} (Kötü / Orta / İyi)` : "ürün"}</span>
            </div>
            <div className="card-body">
              <ScenarioBar team={t} closed={closed} />
              {t.hedef && data.parca1.olursa && !closed ? (
                <p className="muted fn-note">
                  Bu hızla 1. parça: {SCENARIO.map((s, i) => `${s} olursa ${usd(data.parca1.olursa?.[i])}`).join(" · ")}.
                </p>
              ) : null}
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>Yeni ürünler</h2>
              <span className="hint">
                2027'de ilk kez satılan ürünler aday olarak düşer{pending ? ` · ${pending} onay bekliyor` : ""} · sayılan: yeni ürün tipi ya da yeni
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
                        <th>İlk satış</th>
                        <th>Durum</th>
                        <th className="num">Bu ay satış</th>
                        <th className="num">Prim</th>
                        {data.karar_verebilir ? <th>Karar</th> : null}
                      </tr>
                    </thead>
                    <tbody>
                      {data.yeni.map((r) => (
                        <NewRow key={r.product_id} r={r} canDecide={data.karar_verebilir} onDone={refresh} />
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="empty">Henüz yeni ürün yok. 1 Ocak 2027'den sonra kataloğa giren ilk ürün satılınca burada görünür.</div>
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
                {data.urunler.top.length ? (
                  <table className="board">
                    <tbody>
                      {data.urunler.top.map((p) => (
                        <tr key={p.product_id}>
                          <td className="name wrap">{p.name ?? `Ürün ${p.product_id}`}</td>
                          <td className="num">{int(p.urun)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <div className="empty">Bu ay için ürün verisi yok.</div>
                )}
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
            başına adet). Yeni ürünün sayılması için yönetici onayı gerekir; onaylanan ürün kataloğa girdiği aydan itibaren 12 ay sayılır. Prim
            ödemeyle birlikte yapılır ve Finans → Maaş & prim → Ay ödeme tablosuna buradan geçer.
          </p>
        </>
      ) : null}
    </>
  );
}
