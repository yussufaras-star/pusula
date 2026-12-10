import { useState } from "react";

import { ShareButton } from "../components/ShareButton";
import { day, money } from "./format";
import type { MonthlyResult, Scope } from "./types";
import { useFin } from "./ui";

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

/** Ayın gelen / giden / kabaca kârı (konsolide, dolar). İçinde bulunulan ay "devam ediyor"; önceki aylara ‹ › ile geçilir. */
export function MonthlyCard({ tick, scope }: { tick: number; scope: Scope }) {
  const [pick, setPick] = useState<string | null>(null);
  const { data, error } = useFin<MonthlyResult>(`/api/finance/monthly${pick ? `?month=${pick}` : ""}`, tick);
  if (!data) return error ? <div className="banner error">Aylık sonuç alınamadı: {error.message}</div> : null;
  const h = data.hizmet;
  const p = data.platform;
  const title = `Aylık sonuç · ${month(data.month)}${data.devam ? " (devam ediyor)" : ""}`;
  // aylar yeniden eskiye: önceki ay listede sonraki sırada.
  const at = data.aylar.indexOf(data.month);
  const older = at >= 0 ? data.aylar[at + 1] : undefined;
  const newer = at > 0 ? data.aylar[at - 1] : undefined;

  const name = monthName.format(new Date(`${data.month}-01T00:00:00Z`));
  const margin = data.gelir ? Math.round((data.kar / data.gelir) * 1000) / 10 : null;

  return (
    <div className="gn-month" data-share>
      <div className="gn-kpis">
        <div className="card gn-kpi">
          <div className="gn-label">Gelir · {name}</div>
          <div className="gn-kpi-value">{money(data.gelir)}</div>
          <div className="gn-kpi-foot">
            hizmet {money(h.toplam)} · platform {money(p.toplam)}
          </div>
        </div>
        <div className="card gn-kpi">
          <div className="gn-label">Gider · {name}</div>
          <div className="gn-kpi-value">{money(data.gider)}</div>
          <div className="gn-kpi-foot">bankadan işletme giderleri</div>
        </div>
        <div className="card gn-kpi">
          <div className="gn-label">Kabaca kâr</div>
          <div className={`gn-kpi-value ${data.kar >= 0 ? "" : "fin-neg"}`}>{money(data.kar)}</div>
          <div className={`gn-kpi-foot ${data.kar >= 0 ? "accent" : "fin-neg"}`}>{margin !== null ? `Marj %${margin.toLocaleString("tr-TR")}` : "—"}</div>
        </div>
        <div className="card gn-kpi">
          <div className="gn-label">Ortak ödemesi sonrası</div>
          <div className="gn-kpi-value">{money(data.kar_sonrasi)}</div>
          <div className="gn-kpi-foot">ortaklara {money(data.ortak)}</div>
        </div>
      </div>
      <section className="card">
        <div className="card-head month-head">
          <h2>Aylık sonuç</h2>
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
          <span className="hint">{scope === "all" ? "tüm şirketler · USD" : "şirket seçiminden bağımsız, tüm şirketler · USD"}</span>
          <div className="spacer" />
          <ShareButton finans buyuk kart="aylik-sonuc" baslik={title} />
        </div>
        <div className="card-body">
          <div className="fin-split">
            <div>
              <h3 className="fin-h3">Gelirler</h3>
              <table className="board fin-table">
                <tbody>
                  <tr className="fin-sub">
                    <td>
                      <strong>Hizmet satış gelirleri</strong>
                      <div className="muted">CRM'de kazanılan satış, satış gününe göre</div>
                    </td>
                    <td className="num">
                      <strong>{money(h.toplam)}</strong>
                    </td>
                  </tr>
                  {h.satirlar.map((r) => (
                    <tr key={r.ad}>
                      <td>
                        {r.ad}{" "}
                        <span className="muted">
                          · {r.adet} satış · {money(r.tl, "TRY")}
                        </span>
                      </td>
                      <td className="num">{money(r.usd)}</td>
                    </tr>
                  ))}
                  {h.yurtdisi ? (
                    <tr>
                      <td>Yurt dışı hizmet satışı (banka)</td>
                      <td className="num">{money(h.yurtdisi)}</td>
                    </tr>
                  ) : null}
                  {h.iade ? (
                    <tr>
                      <td>Hizmet satış iadesi (banka)</td>
                      <td className="num">−{money(h.iade)}</td>
                    </tr>
                  ) : null}
                  <tr className="fin-sub">
                    <td>
                      <strong>Platform gelirleri</strong>
                      <div className="muted">Rexven cüzdanları</div>
                    </td>
                    <td className="num">
                      <strong>{money(p.toplam)}</strong>
                    </td>
                  </tr>
                  <tr>
                    <td>
                      Ürün marjı <span className="muted">· satıcıdan alınan − üreticiye yazılan</span>
                    </td>
                    <td className="num">{money(p.urun)}</td>
                  </tr>
                  <tr>
                    <td>
                      Rexven mağazaları kârı <span className="muted">· Trendyol + Amazon hakedişi − üretim − kargo</span>
                    </td>
                    <td className={`num ${p.magaza < 0 ? "neg" : ""}`}>{money(p.magaza)}</td>
                  </tr>
                  <tr>
                    <td>
                      Kargo marjı{" "}
                      <span className="muted">
                        · {money(p.kargo_gelir)} kesilen − {money(p.kargo_maliyet)} etiket
                        {p.kargo_tahmin ? ` (${day(p.dokum_son)} sonrası tahmin)` : ""}
                      </span>
                    </td>
                    <td className="num">{money(p.kargo)}</td>
                  </tr>
                  <tr className="fin-sub">
                    <td>
                      <strong>Affiliate gelirleri</strong> <span className="muted">· Clemta, Mercury referans, Kittl</span>
                    </td>
                    <td className="num">{money(data.affiliate)}</td>
                  </tr>
                  {data.diger_gelir ? (
                    <tr className="fin-sub">
                      <td>
                        <strong>Diğer gelir</strong> <span className="muted">· diğer giriş</span>
                      </td>
                      <td className="num">{money(data.diger_gelir)}</td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
            <div>
              <h3 className="fin-h3">Giderler</h3>
              <table className="board fin-table">
                <tbody>
                  {data.giderler.map((g) => (
                    <tr key={g.ad}>
                      <td>{g.ad}</td>
                      <td className="num">{money(g.usd)}</td>
                    </tr>
                  ))}
                  <tr className="fin-sub">
                    <td>
                      <strong>Toplam</strong>
                    </td>
                    <td className="num">
                      <strong>{money(data.gider)}</strong>
                    </td>
                  </tr>
                </tbody>
              </table>
              {data.kategorisiz.length ? (
                <p className="muted fin-note">
                  Kategorisiz en büyükler: {data.kategorisiz.map((k) => `${k.ad} (${money(k.usd)})`).join(", ")}. İhtiyatlı olarak gider sayılır; Hesaplar
                  sekmesinde sınıflandırılınca doğru satıra geçer.
                </p>
              ) : null}
            </div>
          </div>

          <p className="muted fin-note">
            {day(data.from)} – {day(data.until)} · tutarlar USD, işlem gününün kuruyla. Üretici, tedarikçi ve kargo ödemeleri platform marjının içinde olduğu
            için giderde ayrıca sayılmaz; satıcı cüzdan yüklemesi gelir değildir; şirket içi ve şirketler arası aktarımlar hariç. Üyelik satışının bankaya giren
            TL tahsilatı bu ay {money(h.tr_tahsilat)} (iyzico toplu yatırır; satış günüyle aynı aya düşmeyebilir).
          </p>
        </div>
      </section>
    </div>
  );
}
