import { useState } from "react";

import { ShareButton } from "../components/ShareButton";
import { day, money } from "./format";
import type { MonthlyResult, Scope, StatementLine } from "./types";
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

const ROW_CLASS: Record<StatementLine["tur"], string> = {
  baslik: "fin-st-head",
  satir: "",
  ara: "fin-sub",
  son: "fin-sub fin-st-total",
  bilgi: "fin-st-memo",
};

/** Gelir tablosu: çok adımlı (hasılat → brüt kâr → faaliyet kârı → net kâr), şirket sütunları ve konsolide.
 *  İçinde bulunulan ay "devam ediyor"; önceki aylara ‹ › ile geçilir. */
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
          <ShareButton finans buyuk kart="aylik-sonuc" baslik={title} />
        </div>
        <div className="card-body">
          <p className="muted fin-purpose">Bu ay işimiz kâr etti mi? Satıcı cüzdan parası gelir sayılmaz; ürünlerde yalnız bize kalan marj, mağaza ve kargoda satışın tamamı gelir, maliyeti satışların maliyetinde.</p>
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
                    return (
                      <tr key={i} className={ROW_CLASS.baslik}>
                        <td colSpan={cols.length + 2}>{l.ad}</td>
                      </tr>
                    );
                  }
                  const to = href(l.git);
                  const strong = l.tur === "ara" || l.tur === "son";
                  const cls = [ROW_CLASS[l.tur], l.seviye ? "fin-st-sub" : "", to ? "fin-go" : ""].filter(Boolean).join(" ");
                  return (
                    <tr key={i} className={cls || undefined} onClick={to ? () => (window.location.hash = to) : undefined} title={to ? "Ayrıntıyı aç" : undefined}>
                      <td>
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
          <p className="muted fin-note">
            {data.devam && data.tahakkuk
              ? `Ay sürüyor: maaş ve düzenli giderler henüz ödenmemiş olsa da geçen günlerin payıyla, her şirkette ayrı yazıldı (${money(data.tahakkuk)} tahmini). `
              : ""}
            {data.odenen_vergi ? `Bu ay ödenen ${money(data.odenen_vergi)} kurumlar / geçici vergi gider sayılmadı, tahmini vergiye dahil. ` : ""}
            Konsolide, şirketlerin toplamıdır; şirketler arası para hareketi aktarımdır, gelir ya da gider değildir. Şirketler arası hizmet
            bedeli henüz yazılmıyor: grup için çalışan ekibin maliyeti onu ödeyen şirkette kalır (ör. GmbH'deki destek ekibi), bu yüzden
            şirket kârları gerçek katkıyı tam yansıtmaz. Kargo geliri etiketi ödeyen şirkete (DHL → GmbH) maliyet payıyla bölünür. Giderler
            niteliğine göre sınıflanır. Vergi her şirketin kendi kârına kendi oranıyla tahmindir; zarar eden şirket vergi ödemez, kesin
            vergi beyanda.
          </p>
        </div>
      </section>
    </div>
  );
}
