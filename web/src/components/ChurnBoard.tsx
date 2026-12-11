import { useState } from "react";

import { usePolling } from "../api";
import { crmContact, int, num, tl, tlShort } from "../format";
import { AfterChurn } from "./AfterChurn";
import { StatTile } from "./StatTile";
import type { ChurnItem, ChurnMonth, ChurnPayload, ChurnPeriod } from "../types";

const monthFmt = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" });
const shortMonth = new Intl.DateTimeFormat("tr-TR", { month: "short", timeZone: "UTC" });
const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const day = (iso: string) => dayFmt.format(new Date(`${iso}T00:00:00Z`));
const OWNERS = ["Nihat Kemer", "Burcu Özkan"];

type View = "yaklasan" | "kaybedilen" | "aylik";

/** Liste ilk bu kadar satırla açılır; en acil olanlar üstte. */
const LIST_SHOWN = 10;

const rate = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `%${num(v)}`);
const share = (n: number, of: number) => (of ? `vadesi dolanın %${num(Math.round((1000 * n) / of) / 10)}'i` : "—");

/** Vade ayındaki sonuçlar: grafik dilimleri, lejant ve tablo aynı sırayı kullanır. */
const OUTCOMES = [
  { key: "yeniledi", label: "Yeniledi", cls: "co-renewed" },
  { key: "geri_kazanildi", label: "Geri kazanıldı", cls: "co-won" },
  { key: "ucretsiz", label: "Ücretsize düştü, satışa devam", cls: "co-free" },
  { key: "tamamen", label: "Tamamen gitti", cls: "co-gone" },
  { key: "bekliyor", label: "Vadesi gelmedi", cls: "co-wait" },
] as const;

const STATE_LABEL: Record<string, string> = {
  ucretsiz: "Ücretsizde, satışa devam",
  tamamen: "Tamamen gitti",
  geri_kazanildi: "Geri kazanıldı",
};

function dueTone(days: number): string {
  if (days <= 7) return "critical";
  if (days <= 30) return "warning";
  return "neutral";
}

/** Vade ayına göre yenileme kohortu: her sütun o ay aboneliği dolan müşteriler. */
function ChurnChart({ months, thisMonth }: { months: ChurnMonth[]; thisMonth: string }) {
  const max = Math.max(1, ...months.map((m) => m.vadesi_gelen));
  return (
    <figure className="churn-chart" aria-label="Aylık yenileme ve churn">
      <div className="cc-plot">
        {months.map((m) => {
          const future = m.ay > thisMonth;
          const tip = [
            monthFmt.format(new Date(`${m.ay}T00:00:00Z`)),
            `${int(m.vadesi_gelen)} müşterinin vadesi`,
            ...OUTCOMES.filter((o) => m[o.key] > 0).map((o) => `${o.label}: ${int(m[o.key])}`),
            m.churn === null ? "" : `Ücretli churn %${num(m.churn)} · tam churn %${num(m.tam_churn)}`,
          ]
            .filter(Boolean)
            .join("\n");
          return (
            <div key={m.ay} className={`cc-col${future ? " future" : ""}`} title={tip}>
              <div className="cc-rate">{m.churn === null ? "" : `%${num(m.churn)}`}</div>
              <div className="cc-bar" style={{ height: `${(100 * m.vadesi_gelen) / max}%` }}>
                {OUTCOMES.map((o) =>
                  m[o.key] > 0 ? <div key={o.key} className={`cc-seg ${o.cls}`} style={{ flexGrow: m[o.key] }} /> : null,
                )}
              </div>
              <div className="cc-label">{shortMonth.format(new Date(`${m.ay}T00:00:00Z`))}</div>
            </div>
          );
        })}
      </div>
      <figcaption className="cc-legend">
        {OUTCOMES.map((o) => (
          <span key={o.key}>
            <i className={`cc-swatch ${o.cls}`} aria-hidden />
            {o.label}
          </span>
        ))}
        <span className="muted">· sütunun üstü: ücretli churn</span>
      </figcaption>
    </figure>
  );
}

/** Müşteri iş listesi: yaklaşan vadeler (yenileme araması) veya kaybedilenler (geri kazanma). */
function ItemTable({ items, kind }: { items: ChurnItem[]; kind: "yaklasan" | "kaybedilen" }) {
  const [all, setAll] = useState(false);
  if (!items.length) {
    return (
      <div className="empty">
        {kind === "yaklasan" ? "Önümüzdeki günlerde vadesi dolan müşteri yok." : "Bu dönemde kaybedilen müşteri yok."}
      </div>
    );
  }
  return (
    <div className="table-wrap">
      <table className="board churn-list">
        <thead>
          <tr>
            <th>Müşteri</th>
            <th>Sahip</th>
            <th>Son paket</th>
            {kind === "kaybedilen" ? <th>Bugün</th> : null}
            <th className="num" title="Müşterinin kendi mağazasında son 1 yıldaki satış adedi">Mağaza satışı</th>
            <th className="num">Son satış</th>
            <th className="num" title="Dönemi açan son abonelik satışının tutarı">Tutar</th>
            <th className="num">Vade</th>
            <th className="num">{kind === "yaklasan" ? "Kalan" : "Geçen"}</th>
          </tr>
        </thead>
        <tbody>
          {(all ? items : items.slice(0, LIST_SHOWN)).map((r) => (
            <tr key={r.contact_id}>
              <td className="name">
                <a href={crmContact(r.contact_id)} target="_blank" rel="noreferrer" title="Zoho CRM'de kişi kartını aç">
                  {r.musteri}
                </a>
                {r.crm_oncesi ? <span className="sub">CRM öncesi müşteri</span> : null}
                {r.free ? <span className="sub">Zoho paketi: {r.paket_zoho ?? "boşaltıldı"}</span> : null}
              </td>
              <td>{r.sahip ?? <span className="muted">—</span>}</td>
              <td>{r.paket ?? "—"}</td>
              {kind === "kaybedilen" ? (
                <td>
                  <span className={`badge ${r.durum === "tamamen" ? "critical" : r.durum === "ucretsiz" ? "warning" : "good"}`}>
                    {STATE_LABEL[r.durum ?? ""] ?? "—"}
                  </span>
                </td>
              ) : null}
              <td className="num">{r.son1 ? int(r.son1) : <span className="muted">0</span>}</td>
              <td className="num muted">{day(r.son_satis)}</td>
              <td className="num">{r.tutar ? tl(r.tutar) : <span className="muted">—</span>}</td>
              <td className="num">{day(r.vade)}</td>
              <td className="num">
                {kind === "yaklasan" ? (
                  <span className={`badge ${dueTone(r.kalan_gun ?? 0)}`}>
                    {r.kalan_gun === 0 ? "bugün" : `${int(r.kalan_gun)} gün`}
                  </span>
                ) : (r.gecen_gun ?? 0) < 0 ? (
                  <span className="badge critical" title="Vadesi gelmeden ücretli paketten çıktı">erken çıkış</span>
                ) : (
                  <span className="badge critical">{int(r.gecen_gun)} gün</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {items.length > LIST_SHOWN ? (
        <button className="link-btn" onClick={() => setAll((v) => !v)}>
          {all ? "Daha az göster" : `Tümünü göster (${int(items.length)})`}
        </button>
      ) : null}
    </div>
  );
}

const decided = (p: ChurnPeriod | undefined) => (p ? p.yeniledi + p.kaybedildi : 0);

/** Churn: yenileme kohortu (vade ayı), ücretli / tam churn ayrımı, iş listeleri.
 * owner verilirse kişi sayfa düzeyinde seçilmiştir; pano kendi seçimini göstermez. */
export function ChurnBoard({ owner: fixed }: { owner?: string } = {}) {
  const [picked, setOwner] = useState("");
  const owner = fixed ?? picked;
  const [view, setView] = useState<View>("yaklasan");
  const { data, error } = usePolling<ChurnPayload>(`/api/churn${owner ? `?owner=${encodeURIComponent(owner)}` : ""}`, 0);
  if (error) return <div className="banner error">Churn verisi alınamadı: {error.message}</div>;
  if (!data) return <div className="skeleton" />;
  if (!data.available) return <div className="empty">Müşteri profilleri ilk saatlik güncellemeyle gelecek.</div>;

  const months = data.aylar ?? [];
  const thisMonth = `${new Date().toISOString().slice(0, 7)}-01`;
  // Veri olmayan aylar (CRM öncesi vadeler) tabloyu boş satırla doldurmasın.
  const shown = months.filter((m) => m.satis > 0 || m.vadesi_gelen > 0);
  const charted = months.filter((m) => m.vadesi_gelen > 0);
  const refunds = months.reduce((a, m) => (m.ay <= thisMonth ? [a[0] + m.iade, a[1] + m.satis] : a), [0, 0]);
  const upcoming = data.yaklasan ?? [];
  const lost = data.kaybedilen ?? [];
  const due30 = upcoming.filter((r) => (r.kalan_gun ?? 0) <= 30).length;
  const year = data.son_12_ay;
  const total = decided(year);
  // Oran yalnız kapanmış ve vadesi dolanların tamamı görünen aylardan (ör. "Eki–Kas").
  const span = (() => {
    const { bas, bit } = data.olcum ?? { bas: null, bit: null };
    if (!bas || !bit) return "";
    const f = (d: string) => shortMonth.format(new Date(`${d}T00:00:00Z`));
    return bas === bit ? f(bas) : `${f(bas)}–${f(bit)}`;
  })();
  const first = data.yenileme_sirasi?.ilk;
  const later = data.yenileme_sirasi?.sonraki;
  const views: [View, string][] = [
    ["yaklasan", `Yaklaşan vadeler · ${upcoming.length}`],
    ["kaybedilen", `Kaybedilenler · ${lost.length}`],
    ["aylik", "Aylık tablo"],
  ];

  return (
    <>
      {fixed === undefined ? (
        <div className="ss-controls">
          <div className="chips" role="group" aria-label="Müşteri sahibi">
            {["", ...OWNERS].map((o) => (
              <button key={o || "all"} className={`chip${owner === o ? " on" : ""}`} onClick={() => setOwner(o)} aria-pressed={owner === o}>
                {o || "Tüm müşteriler"}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {/* Kutularda büyük rakam hep müşteri adedi; yüzde altta, hep "vadesi dolanın payı". */}
      <div className="tiles">
        <StatTile
          label={`Vadesi dolan${span ? ` · ${span}` : ""}`}
          value={int(total)}
          expected={year ? `${int(year.kaybedildi)} yenilemedi · ücretli churn ${rate(year.churn)}` : ""}
          title="Bu aylarda aboneliği biten müşteriler. Aşağıdaki dört kutu bunları bölüşür (toplamı bu sayı)."
        />
        <StatTile
          label="Yeniledi"
          value={int(year?.yeniledi ?? 0)}
          expected={share(year?.yeniledi ?? 0, total)}
          title="Vadesine kadar yeni abonelik (Re-Co dahil) aldı ya da Zoho'da paketi hâlâ Premium / Plus / Elite"
        />
        <StatTile
          label="Ücretsize düştü"
          value={int(year?.ucretsiz ?? 0)}
          expected={`${share(year?.ucretsiz ?? 0, total)} · satışa devam`}
          title="Ücretli paketi bıraktı ama mağazasında satış var: abonelik yok, ürünü daha yüksek marjla gönderiyor (aşağıda)"
        />
        <StatTile
          label="Tamamen gitti"
          value={int(year?.tamamen ?? 0)}
          expected={`${share(year?.tamamen ?? 0, total)} · tam churn`}
          tone={year?.tamamen ? "warning" : "neutral"}
          title="Hesabı Inactive ya da son 1 yılda mağazasında hiç satış yok: gerçek kayıp"
        />
        <StatTile
          label="Geri kazanıldı"
          value={int(year?.geri_kazanildi ?? 0)}
          expected={share(year?.geri_kazanildi ?? 0, total)}
          title="Vadeden sonra yeniden abonelik aldı"
        />
        <StatTile
          label="30 günde vadesi dolacak"
          value={int(due30)}
          expected={`${int(upcoming.length)} müşteri ${int(data.yaklasan_gun ?? 60)} günde`}
          tone={due30 ? "warning" : "neutral"}
        />
      </div>

      {charted.length ? <ChurnChart months={charted} thisMonth={thisMonth} /> : null}
      <p className="muted fn-note">
        Kaybedilen abonelik cirosu {tlShort(year?.kayip_ciro ?? 0)} · ilk yenilemede churn {rate(first?.churn)}, sonrakilerde{" "}
        {rate(later?.churn)} · iade oranı{" "}
        {refunds[1] ? `%${num((100 * refunds[0]) / refunds[1])}` : "—"} ({int(refunds[0])} iade / {int(refunds[1])} abonelik
        satışı; iadeler churn'e girmez) · süren ay orana girmez · sütunun üzerine gel: ayın ayrıntısı
      </p>

      {data.kayip_sonrasi ? (
        <>
          <h3 className="churn-sub">Ücretsize düşenler bize kazandırıyor mu?</h3>
          <p className="muted fn-note">
            Premium ve Re-Co üye ürünü maliyetin %{int(data.kayip_sonrasi.premium_marj)} fazlasına alır; ücretsize düşen abonelik
            ödemez ama ürünü daha yüksek marjla alır. Fazla marj aboneliği karşılıyorsa bu müşteri kayıp değil.
          </p>
          <AfterChurn data={data.kayip_sonrasi} />
        </>
      ) : null}

      <div className="chips churn-views" role="tablist" aria-label="Görünüm">
        {views.map(([k, label]) => (
          <button key={k} role="tab" className={`chip${view === k ? " on" : ""}`} onClick={() => setView(k)} aria-selected={view === k}>
            {label}
          </button>
        ))}
      </div>

      {view === "yaklasan" ? (
        <>
          <p className="muted fn-note">
            Önümüzdeki {int(data.yaklasan_gun ?? 60)} günde aboneliği dolacak ve henüz yenilemeyen müşteriler, vade sırasıyla:
            vadeden önce yenileme araması için.
          </p>
          <ItemTable items={upcoming} kind="yaklasan" />
        </>
      ) : view === "kaybedilen" ? (
        <>
          <p className="muted fn-note">
            Son {int(data.kaybedilen_gun ?? 120)} günde yenilemeyen ve geri dönmeyen müşteriler, en yeni kayıp önce. "Ücretsizde,
            satışa devam" edenler geri kazanma için önce aranmalı: e-ticarete devam ediyorlar, yalnız ücretli paketi bıraktılar.
          </p>
          <ItemTable items={lost} kind="kaybedilen" />
        </>
      ) : (
        <div className="table-wrap">
          <table className="board churn-table">
            <thead>
              <tr>
                <th>Vade ayı</th>
                <th className="num">Vadesi dolan</th>
                <th className="num">Yeniledi</th>
                <th className="num">Kaybedildi</th>
                <th className="num" title="Ücretli paketi bıraktı, satışa devam ediyor">Ücretsize düştü</th>
                <th className="num">Tamamen gitti</th>
                <th className="num">Ücretli churn</th>
                <th className="num">Tam churn</th>
                <th className="num">Kaybedilen ciro</th>
                <th className="num" title="Vade günü henüz gelmedi">Bekliyor</th>
                <th className="num">Satış</th>
                <th className="num">İade</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((m) => {
                const future = m.ay > thisMonth;
                return (
                  <tr key={m.ay} className={future ? "churn-future" : undefined}>
                    <td className="name">
                      {monthFmt.format(new Date(`${m.ay}T00:00:00Z`))}
                      {future ? <span className="sub"> önümüzdeki</span> : null}
                    </td>
                    <td className="num">{m.vadesi_gelen ? int(m.vadesi_gelen) : <span className="muted">—</span>}</td>
                    <td className="num">{m.yeniledi ? int(m.yeniledi) : "—"}</td>
                    <td className="num">{m.kaybedildi ? <b className="warn-text">{int(m.kaybedildi)}</b> : "—"}</td>
                    <td className="num">{m.ucretsiz ? int(m.ucretsiz) : "—"}</td>
                    <td className="num">{m.tamamen ? int(m.tamamen) : "—"}</td>
                    <td className="num">{m.churn === null ? <span className="muted">—</span> : <b>{rate(m.churn)}</b>}</td>
                    <td className="num">{rate(m.tam_churn)}</td>
                    <td className="num">{m.kayip_ciro ? tlShort(m.kayip_ciro) : "—"}</td>
                    <td className="num muted">{m.bekliyor ? int(m.bekliyor) : "—"}</td>
                    <td className="num">{m.satis ? int(m.satis) : "—"}</td>
                    <td className="num">{m.iade ? `${int(m.iade)} · ${rate(m.iade_orani)}` : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <details className="fn-note muted churn-how">
        <summary>Nasıl hesaplanır</summary>
        <p>
          Yenileme kohortu: her abonelik satıştan 12 ay sürer; kayıp aboneliğin bittiği aya yazılır (vadeden önce ücretli
          paketten çıkan, çıktığı güne). Ek süre yok; oran yalnız vadesi geçmişler üzerinden. Ücretli churn = yenilemeyen /
          vadesi dolan. Kaybedilen müşteri bugünkü durumuna göre ayrılır: <b>ücretsize düştü</b> (paket free / Freemium /
          boş, son 1 yılda mağazasında satış var), <b>tamamen gitti</b> (hesap Inactive ya da son 1 yılda hiç satış yok),{" "}
          <b>geri kazanıldı</b> (sonradan yeniden abonelik aldı). Tam churn = tamamen gidenler / vadesi dolan. İlk yenileme:
          CRM'de satışı görülen müşterinin ilk yılının sonu. Deals'teki her Re-Co satışı yenilemedir; Zoho'da paketi Premium /
          Plus / Elite olan da yenilemiş sayılır ({int(year?.yeniledi_paket ?? 0)} yenileme yalnız bu alandan görünüyor).
          CRM öncesi müşteriler ({int(data.crm_oncesi ?? 0)}) Zoho'daki abonelik bitişinden kurulur. Abonelik satışı:{" "}
          {data.packages?.join(", ")}. Ölçüm Ekim 2026'dan başlar: CRM Ekim 2025'te açıldı, CRM'de satışı görülen ilk
          abonelikler Ekim 2026'da doldu. Öncesindeki aylarda yenileyenler Re-Co satışından görünüyor ama yenilemeyen CRM öncesi
          müşteriler görünmüyordu; o aylar churn'ü olduğundan düşük gösterirdi. CRM öncesi müşterinin ilk CRM satışı da aynı
          nedenle orana girmez. Süren ay oran dışıdır.
        </p>
      </details>
    </>
  );
}
