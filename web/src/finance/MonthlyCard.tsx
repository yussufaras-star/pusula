import { Fragment, useState } from "react";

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

/** Satır tıklanınca ilgili sekmeye o ayın süzgeciyle gider. */
function go(href: string | null) {
  return href ? { onClick: () => (window.location.hash = href), className: "fin-go", title: "Ayrıntıyı aç" } : {};
}

/** Gelir tablosu: net hasılattan net kâra (konsolide, dolar). İçinde bulunulan ay "devam ediyor"; önceki aylara ‹ › ile geçilir. */
export function MonthlyCard({ tick, scope }: { tick: number; scope: Scope }) {
  const [pick, setPick] = useState<string | null>(null);
  const { data, error } = useFin<MonthlyResult>(`/api/finance/monthly${pick ? `?month=${pick}` : ""}`, tick);
  if (!data) return error ? <div className="banner error">Gelir tablosu alınamadı: {error.message}</div> : null;
  const h = data.hizmet;
  const p = data.platform;
  const title = `Gelir tablosu · ${month(data.month)}${data.devam ? " (devam ediyor)" : ""}`;
  // aylar yeniden eskiye: önceki ay listede sonraki sırada.
  const at = data.aylar.indexOf(data.month);
  const older = at >= 0 ? data.aylar[at + 1] : undefined;
  const newer = at > 0 ? data.aylar[at - 1] : undefined;

  const name = monthName.format(new Date(`${data.month}-01T00:00:00Z`));
  const range = `baslangic=${data.from}&bitis=${data.until}`;
  const flows = (kategori: string | null, tur: "in" | "out") => (kategori ? `#/finans/akis?${range}&kategori=${kategori}&tur=${tur}` : `#/finans/akis?${range}&tur=${tur}`);
  const platform = `#/finans/karlilik?${range}`;
  const pct = (v: number) => (data.net_hasilat ? `%${(Math.round((v / data.net_hasilat) * 1000) / 10).toLocaleString("tr-TR")}` : "—");
  const est = data.devam ? " (tahmini)" : "";
  // Kârın basamakları: [etiket, tutar, ara toplam mı, not]
  const ladder: [string, number, boolean, string][] = [
    ["Net hasılat", data.net_hasilat, true, ""],
    ["− Faaliyet giderleri", -data.faaliyet_gider, false, ""],
    ["= FAVÖK", data.favok, true, `marj ${pct(data.favok)}`],
    ["− Amortisman", -data.amortisman, false, "demirbaş alımları 3 yıla yayılır"],
    ["= Faaliyet kârı", data.faaliyet_kari, true, ""],
    ["− Finansman giderleri", -data.finansman, false, "banka komisyonu"],
    ["= Vergi öncesi kâr", data.vergi_oncesi, true, ""],
    ["− Tahmini gelir vergisi", -data.vergi, false, `${data.vergi_yapisi} etkin oranı %${Math.round(data.vergi_orani * 1000) / 10}`],
    [`= Net kâr${est}`, data.kar, true, `net marj ${pct(data.kar)}`],
  ];

  return (
    <div className="gn-month" data-share>
      <div className="gn-kpis">
        <div className="card gn-kpi">
          <div className="gn-label">Net hasılat · {name}</div>
          <div className="gn-kpi-value">{money(data.net_hasilat)}</div>
          <div className="gn-kpi-foot">
            hizmet {money(h.toplam)} · platform {money(p.toplam)}
          </div>
        </div>
        <div className="card gn-kpi">
          <div className="gn-label">FAVÖK · {name}</div>
          <div className={`gn-kpi-value ${data.favok >= 0 ? "" : "fin-neg"}`}>{money(data.favok)}</div>
          <div className="gn-kpi-foot">faaliyet kârı, amortisman ve vergi öncesi · marj {pct(data.favok)}</div>
        </div>
        <div className="card gn-kpi">
          <div className="gn-label">Net kâr{est}</div>
          <div className={`gn-kpi-value ${data.kar >= 0 ? "" : "fin-neg"}`}>{money(data.kar)}</div>
          <div className={`gn-kpi-foot ${data.kar >= 0 ? "accent" : "fin-neg"}`}>net marj {pct(data.kar)} · vergi sonrası</div>
        </div>
      </div>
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
          <span className="hint">{scope === "all" ? "tüm şirketler · USD" : "şirket seçiminden bağımsız, tüm şirketler · USD"}</span>
          <div className="spacer" />
          <ShareButton finans buyuk kart="aylik-sonuc" baslik={title} />
        </div>
        <div className="card-body">
          <p className="muted fin-purpose">Hız göstergesi: bu ay işimiz kâr etti mi? Satıcı cüzdan parası gelir sayılmaz, platformdan yalnız bize kalan marj.</p>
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
                    <tr {...go(flows("satis", "in"))}>
                      <td>Yurt dışı hizmet satışı (banka)</td>
                      <td className="num">{money(h.yurtdisi)}</td>
                    </tr>
                  ) : null}
                  {h.iade ? (
                    <tr {...go(flows("hizmet_iade", "out"))}>
                      <td>Hizmet satış iadesi (banka)</td>
                      <td className="num">−{money(h.iade)}</td>
                    </tr>
                  ) : null}
                  <tr className="fin-sub fin-go" onClick={() => (window.location.hash = platform)} title="Ayrıntıyı aç">
                    <td>
                      <strong>Platform gelirleri</strong>
                      <div className="muted">Rexven cüzdanları</div>
                    </td>
                    <td className="num">
                      <strong>{money(p.toplam)}</strong>
                    </td>
                  </tr>
                  <tr {...go(platform)}>
                    <td>
                      Ürün marjı <span className="muted">· satıcıdan alınan − üreticiye yazılan</span>
                    </td>
                    <td className="num">{money(p.urun)}</td>
                  </tr>
                  <tr {...go(platform)}>
                    <td>
                      Rexven mağazaları kârı <span className="muted">· Trendyol + Amazon hakedişi − üretim − kargo</span>
                    </td>
                    <td className={`num ${p.magaza < 0 ? "neg" : ""}`}>{money(p.magaza)}</td>
                  </tr>
                  <tr {...go(platform)}>
                    <td>
                      Kargo marjı{" "}
                      <span className="muted">
                        · {money(p.kargo_gelir)} kesilen − {money(p.kargo_maliyet)} etiket
                        {p.kargo_tahmin ? ` (${day(p.dokum_son)} sonrası tahmin)` : ""}
                      </span>
                    </td>
                    <td className="num">{money(p.kargo)}</td>
                  </tr>
                  <tr className="fin-sub fin-go" onClick={() => (window.location.hash = flows("affiliate", "in"))} title="Ayrıntıyı aç">
                    <td>
                      <strong>Affiliate gelirleri</strong> <span className="muted">· Clemta, Mercury referans, Kittl</span>
                    </td>
                    <td className="num">{money(data.affiliate)}</td>
                  </tr>
                  {data.diger_gelir ? (
                    <tr className="fin-sub fin-go" onClick={() => (window.location.hash = flows("diger_gir", "in"))} title="Ayrıntıyı aç">
                      <td>
                        <strong>Diğer gelir</strong> <span className="muted">· diğer giriş</span>
                      </td>
                      <td className="num">{money(data.diger_gelir)}</td>
                    </tr>
                  ) : null}
                  <tr className="fin-sub">
                    <td>
                      <strong>Brüt hasılat</strong>
                    </td>
                    <td className="num">
                      <strong>{money(data.gelir)}</strong>
                    </td>
                  </tr>
                  {data.indirimler.map((r) => (
                    <tr key={r.ad}>
                      <td>− {r.ad}</td>
                      <td className="num">−{money(r.usd)}</td>
                    </tr>
                  ))}
                  <tr className="fin-sub">
                    <td>
                      <strong>Net hasılat</strong>
                    </td>
                    <td className="num">
                      <strong>{money(data.net_hasilat)}</strong>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div>
              <h3 className="fin-h3">Faaliyet giderleri</h3>
              <table className="board fin-table">
                <tbody>
                  {data.gruplar.map((g) => (
                    <Fragment key={g.ad}>
                      <tr className="fin-sub">
                        <td>
                          <strong>{g.ad}</strong>
                        </td>
                        <td className="num">
                          <strong>{money(g.usd)}</strong>
                        </td>
                      </tr>
                      {g.satirlar.map((r) => (
                        <tr key={r.ad} {...go(r.id ? flows(r.id, "out") : null)}>
                          <td>
                            {r.ad}
                            {r.tahmini ? <span className="muted"> · {r.tahmini === r.usd ? "tahmini" : `${money(r.tahmini)} tahmini`}</span> : null}
                          </td>
                          <td className="num">{money(r.usd)}</td>
                        </tr>
                      ))}
                    </Fragment>
                  ))}
                  <tr className="fin-sub">
                    <td>
                      <strong>Toplam faaliyet giderleri</strong>
                    </td>
                    <td className="num">
                      <strong>{money(data.faaliyet_gider)}</strong>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
          <h3 className="fin-h3">Kârın basamakları</h3>
          <table className="board fin-table fin-ladder">
            <tbody>
              {ladder.map(([label, v, strong, note]) => (
                <tr key={label} className={strong ? "fin-sub" : ""}>
                  <td>
                    {strong ? <strong>{label}</strong> : label}
                    {note ? <span className="muted"> · {note}</span> : null}
                  </td>
                  <td className={`num ${v < 0 && strong ? "neg" : ""}`}>{strong ? <strong>{money(v)}</strong> : v ? `−${money(-v)}` : money(0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted fin-note">
            {data.devam && data.tahakkuk
              ? `Ay sürüyor: maaş ve düzenli giderler henüz ödenmemiş olsa da geçen günlerin payıyla yazıldı (${money(data.tahakkuk)} tahmini). `
              : ""}
            {data.odenen_vergi ? `Bu ay ödenen ${money(data.odenen_vergi)} kurumlar / geçici vergi gider sayılmadı, tahmini vergiye dahil. ` : ""}
            Vergi tahmini tüm şirketlerin kârına LLC'nin oranıyla; kesin vergi beyanda.
          </p>
        </div>
      </section>
    </div>
  );
}
