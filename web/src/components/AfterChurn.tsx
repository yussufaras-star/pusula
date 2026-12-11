import { useState } from "react";

import { crmContact, int, num, tlShort } from "../format";
import { StatTile } from "./StatTile";
import type { AfterChurnPayload } from "../types";

const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "short", timeZone: "UTC" });
const day = (iso: string) => dayFmt.format(new Date(`${iso}T00:00:00Z`));
const rate = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `%${num(v)}`);
const perMonth = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${tlShort(v)}/ay`);

const LIST_SHOWN = 10;

/** Ücretsize düşen müşteri abonelik ödemiyor ama ürün gönderiyorsa daha yüksek marj bırakıyor:
 * kayıptan sonraki fazla ürün marjı kaybedilen aboneliği karşılıyor mu. Tutarlar TL/ay. */
export function AfterChurn({ data }: { data: AfterChurnPayload }) {
  const [all, setAll] = useState(false);
  const rows = data.satirlar.filter((r) => r.eslesti);
  const gain = data.net_ay >= 0;

  return (
    <>
      <div className="tiles four">
        <StatTile
          label="Kaybedilen abonelik"
          value={perMonth(data.abonelik_ay)}
          expected={`${int(data.olculen)} müşterinin yıllık paketinin aylığı`}
          title="Yenilenmeyen son abonelik satışının tutarı / 12"
        />
        <StatTile
          label="Fazla ürün marjı"
          value={perMonth(data.fazla_ay)}
          expected={`aboneliğin ${rate(data.karsilama)}'i karşılanıyor`}
          title={`Kayıptan sonraki siparişlerde premium fiyatının (maliyet + %${data.premium_marj}) üstünde kalan marj`}
        />
        <StatTile
          label="Net etki"
          value={perMonth(data.net_ay)}
          tone={gain ? "good" : "warning"}
          expected={`${int(data.kazandiran)} müşteri tek başına kazandırıyor`}
          title="Fazla ürün marjı − kaybedilen abonelik"
        />
        <StatTile
          label="Hâlâ premium fiyatında"
          value={int(data.premium_fiyat)}
          tone={data.premium_fiyat ? "warning" : "neutral"}
          expected="müşteri · Rexven'de paketi düşürülmeli"
          title="Kayıptan sonraki son 30 günde ürünü %15'in altında marjla alıyor: Rexven'de paketi hâlâ Premium görünüyor olabilir"
        />
      </div>
      <p className="muted fn-note">
        Ücretsize düşen {int(data.musteri)} müşterinin {int(data.eslesen)}'i Rexven satıcısıyla adından eşleşti,{" "}
        <b>{int(data.gonderen)}'i kayıptan sonra ürün gönderdi</b>. Aylık rakamlar kayıptan sonra en az 14 gün geçen{" "}
        {int(data.olculen)} müşteriden; kur 1 $ = {num(data.kur)} TL, sipariş verisi {day(data.veri_son)}'e kadar.
      </p>
      <div className="table-wrap">
        <table className="board churn-list">
          <thead>
            <tr>
              <th>Müşteri</th>
              <th>Sahip</th>
              <th className="num">Kayıp</th>
              <th className="num" title="Kayıptan önceki 90 gün → kayıptan sonra">Sipariş önce → sonra</th>
              <th className="num" title="Ürün marjı: (satış − üretici maliyeti) / üretici maliyeti">Marj önce → sonra</th>
              <th className="num">Fazla marj</th>
              <th className="num">Abonelik</th>
              <th className="num">Net</th>
            </tr>
          </thead>
          <tbody>
            {(all ? rows : rows.slice(0, LIST_SHOWN)).map((r) => (
              <tr key={`${r.contact_id}-${r.vade}`}>
                <td className="name">
                  <a href={crmContact(r.contact_id)} target="_blank" rel="noreferrer" title="Zoho CRM'de kişi kartını aç">
                    {r.musteri}
                  </a>
                  {r.premium_fiyat ? <span className="sub warn-text">hâlâ premium fiyatında</span> : null}
                </td>
                <td>{r.sahip ?? <span className="muted">—</span>}</td>
                <td className="num muted">
                  {day(r.vade)} · {int(r.gun)} gün
                </td>
                <td className="num">
                  {int(r.siparis_once ?? 0)} → <b>{int(r.siparis ?? 0)}</b>
                </td>
                <td className="num">
                  {rate(r.marj_once)} → <b>{rate(r.marj_orani)}</b>
                </td>
                <td className="num">{perMonth(r.fazla_ay)}</td>
                <td className="num muted">{perMonth(r.abonelik_ay)}</td>
                <td className="num">
                  {r.net_ay === null || r.net_ay === undefined ? (
                    <span className="muted" title="Kayıptan sonra 14 günden az geçti">yeni</span>
                  ) : (
                    <span className={`badge ${r.net_ay > 0 ? "good" : "critical"}`}>{perMonth(r.net_ay)}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length > LIST_SHOWN ? (
          <button className="link-btn" onClick={() => setAll((v) => !v)}>
            {all ? "Daha az göster" : `Tümünü göster (${int(rows.length)})`}
          </button>
        ) : null}
      </div>
    </>
  );
}
