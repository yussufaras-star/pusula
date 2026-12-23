import { useState } from "react";

import { usePolling } from "../api";
import { crmContact, int, num, tl } from "../format";
import type { RecoPayload } from "../types";
import { RecoPricing } from "./RecoPricing";

const LIST_SHOWN = 10;
const day = new Intl.DateTimeFormat("tr-TR", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" });

// Abonelik bitiş aralığı: hazır seçenekler bugüne göre gün farkı [başlangıç, bitiş].
type Range = "hepsi" | "bitmis" | "30" | "90" | "ozel";
const RANGES: { key: Range; label: string; days?: [number, number] }[] = [
  { key: "hepsi", label: "Tüm tarihler" },
  { key: "bitmis", label: "Son 30 günde bitti", days: [-30, -1] },
  { key: "30", label: "30 gün içinde bitecek", days: [0, 30] },
  { key: "90", label: "31–90 gün", days: [31, 90] },
  { key: "ozel", label: "Tarih seç" },
];

const LIST_TITLE: Record<string, string> = {
  satiyor_yenilememis: "Re-Co fırsatları: satıyor ama yenilememiş",
  satiyor_yenilemis: "Satıyor · yenilemiş müşteriler",
  satmiyor: "Satmayan müşteriler",
};

function isoIn(days: number): string {
  const d = new Date(new Date().toLocaleDateString("en-CA", { timeZone: "Europe/Istanbul" }));
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

function when(gun: number | null): { text: string; cls: string } {
  if (gun === null) return { text: "tarih yok", cls: "muted" };
  if (gun < 0) return { text: `${int(-gun)} gün önce bitti`, cls: gun >= -30 ? "warn-text" : "muted" };
  if (gun <= 30) return { text: `${int(gun)} gün kaldı`, cls: "warn-text" };
  return { text: `${int(gun)} gün kaldı`, cls: "muted" };
}

/** Re-Co yenileme ve abonelik takibi: gruplar, bu ayın Re-Co satışları ve seçilen grubun listesi.
 * owner verilirse kişi sayfa düzeyinde seçilmiştir; pano kendi seçimini göstermez. */
export function RecoBoard({ owner: fixed }: { owner?: string } = {}) {
  const [picked, setOwner] = useState<string>("");
  const owner = fixed ?? picked;
  const [mentor, setMentor] = useState("");
  const [pricing, setPricing] = useState(false);
  const [segment, setSegment] = useState("satiyor_yenilememis");
  const [range, setRange] = useState<Range>("hepsi");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [showAll, setShowAll] = useState(false);

  const preset = RANGES.find((r) => r.key === range)?.days;
  const bitFrom = preset ? isoIn(preset[0]) : range === "ozel" ? from : "";
  const bitTo = preset ? isoIn(preset[1]) : range === "ozel" ? to : "";
  const query = new URLSearchParams();
  if (owner) query.set("owner", owner);
  if (mentor) query.set("mentor", mentor);
  query.set("segment", segment);
  if (bitFrom) query.set("bit_from", bitFrom);
  if (bitTo) query.set("bit_to", bitTo);
  const { data, error, refresh } = usePolling<RecoPayload>(`/api/reco?${query.toString()}`, 0);

  if (error) return <div className="banner error">Re-Co verisi alınamadı: {error.message}</div>;
  if (!data) return <div className="skeleton" />;
  if (!data.available) return <div className="empty">Müşteri profilleri ilk saatlik güncellemeyle gelecek.</div>;

  const segments = data.segments ?? [];
  const list = data.liste ?? [];
  const shown = showAll ? list : list.slice(0, LIST_SHOWN);
  const owners = (data.owners ?? []).slice(0, 5);
  const dated = Boolean(bitFrom || bitTo);

  return (
    <>
      <div className="ss-controls">
        {fixed === undefined ? (
          <div className="chips" role="group" aria-label="Müşteri sahibi">
            <button className={`chip${owner === "" ? " on" : ""}`} onClick={() => setOwner("")} aria-pressed={owner === ""}>
              Tüm müşteriler
            </button>
            {owners.map(([name, n]) => (
              <button
                key={name}
                className={`chip${owner === name ? " on" : ""}`}
                onClick={() => setOwner(name)}
                aria-pressed={owner === name}
              >
                {name} <span className="muted">{int(n)}</span>
              </button>
            ))}
          </div>
        ) : null}
        {data.bu_ay?.length ? (
          <span className="muted">
            Bu ay Re-Co:{" "}
            {data.bu_ay.map((m) => `${m.owner} ${int(m.satis)} satış · ${tl(m.ciro)}`).join(" · ")}
          </span>
        ) : null}
      </div>

      <div className="table-wrap">
        <table className="board reco-table">
          <thead>
            <tr>
              <th>Grup</th>
              <th className="num">Müşteri</th>
              <th className="num" title="Abonelik bitiş tarihi geçmiş">Aboneliği bitmiş</th>
              <th className="num">30 gün içinde bitecek</th>
              <th className="num">31–90 gün</th>
              <th className="num">Abonelik tarihi yok</th>
              <th className="num">Re-Co satış</th>
              <th className="num">Re-Co ciro</th>
              <th className="num" title="Müşterinin kendi mağazasında son 1 yıllık satış adedi, medyan">Medyan son 1 yıl satış</th>
            </tr>
          </thead>
          <tbody>
            {segments.map((s) => (
              <tr key={s.key} className={`reco-row${s.key === segment ? " reco-focus" : ""}`}>
                <td className="name">
                  <button
                    className="link-btn"
                    aria-pressed={s.key === segment}
                    title="Listede bu grubu göster"
                    onClick={() => {
                      setSegment(s.key);
                      setShowAll(false);
                    }}
                  >
                    {s.label}
                  </button>
                </td>
                <td className="num">
                  <b>{int(s.musteri)}</b>
                  {data.toplam ? <div className="sub">%{num((100 * s.musteri) / data.toplam)}</div> : null}
                </td>
                <td className="num">{int(s.abonelik_bitmis)}</td>
                <td className="num">{s.bitis_30 ? <b className="warn-text">{int(s.bitis_30)}</b> : "—"}</td>
                <td className="num">{int(s.bitis_90)}</td>
                <td className="num muted">{int(s.abonelik_yok)}</td>
                <td className="num">{int(s.reco_satis)}</td>
                <td className="num">{tl(s.reco_ciro)}</td>
                <td className="num">{s.medyan_son1 === null ? "—" : int(s.medyan_son1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted fn-note">
        Müşteri: en az bir kazanılmış satışı olan kişi. Satıyor: Zoho'da "Son 1 Yıllık Satış" &gt; 0. Yenilemiş: en az bir
        kazanılmış Re-Co-Premium satışı var. Grup adına tıklayınca aşağıdaki liste o grubu gösterir.
      </p>

      <h3 className="reco-h3">
        {LIST_TITLE[segment] ?? "Müşteriler"} ({int(data.liste_toplam ?? 0)})
        <span className="muted">
          {dated ? " · aboneliği seçilen aralıkta bitenler, bitiş tarihine göre" : " · aboneliği 30 gün önce bitmiş ile 60 gün sonra bitecek arası üstte"}
        </span>
      </h3>
      {data.mentors?.length ? (
        <div className="ss-controls">
          <span className="muted">Mentor:</span>
          <div className="chips" role="group" aria-label="Mentor">
            {[["", 0] as [string, number], ...data.mentors].map(([name, n]) => (
              <button
                key={name || "all"}
                className={`chip${mentor === name ? " on" : ""}`}
                aria-pressed={mentor === name}
                onClick={() => {
                  setMentor(name);
                  setShowAll(false);
                }}
              >
                {name || "Tüm mentorlar"} {name ? <span className="muted">{int(n)}</span> : null}
              </button>
            ))}
          </div>
        </div>
      ) : null}
      <div className="ss-controls">
        <span className="muted">Abonelik bitişi:</span>
        <div className="chips" role="group" aria-label="Abonelik bitiş aralığı">
          {RANGES.map((r) => (
            <button
              key={r.key}
              className={`chip${range === r.key ? " on" : ""}`}
              aria-pressed={range === r.key}
              onClick={() => {
                setRange(r.key);
                setShowAll(false);
                if (r.key === "ozel" && !from && !to) {
                  setFrom(isoIn(0));
                  setTo(isoIn(30));
                }
              }}
            >
              {r.label}
            </button>
          ))}
        </div>
        {range === "ozel" ? (
          <span className="range">
            <input type="date" aria-label="Başlangıç" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
            <span className="muted">–</span>
            <input type="date" aria-label="Bitiş" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
          </span>
        ) : null}
      </div>
      {list.length ? (
        <div className="table-wrap">
          <table className="board">
            <thead>
              <tr>
                <th>Müşteri</th>
                <th>Sahibi</th>
                <th>Paket</th>
                <th>Abonelik bitiş</th>
                <th className="num">Son 1 yıl satış</th>
                <th className="num">Toplam satış</th>
                <th className="num" title="Son 1 yıllık satışa göre yenileme kademesi (2026 fiyatı)">Yenileme teklifi</th>
                <th className="num" title="Premium fiyatıyla Freemium fiyatı arasındaki yıllık üretim farkı. Altında Plus'a göre fark ve yıllık üretim. Kargo dahil değil.">
                  Premium avantajı / yıl
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => {
                const w = when(r.gun);
                return (
                  <tr key={r.contact_id}>
                    <td className="name">
                      <a href={crmContact(r.contact_id)} target="_blank" rel="noreferrer" title="Zoho CRM'de kişi kartını aç">
                        {r.name ?? "İsimsiz"}
                      </a>
                    </td>
                    <td>
                      {r.owner ?? "—"}
                      {r.mentor ? <div className="sub">mentor: {r.mentor}</div> : null}
                    </td>
                    <td>{r.paket ?? "—"}</td>
                    <td>
                      {r.abonelik_bit ? day.format(new Date(`${r.abonelik_bit}T00:00:00Z`)) : "—"}
                      <span className={`sub ${w.cls}`}> · {w.text}</span>
                    </td>
                    <td className="num">{int(r.son1_satis)}</td>
                    <td className="num">{int(r.toplam_satis)}</td>
                    <td className="num">
                      {r.teklif ? (
                        <>
                          {tl(r.teklif.tutar)}
                          <div className="sub">%{int(r.teklif.indirim)} indirim</div>
                        </>
                      ) : (
                        <span className="muted" title="10.000 satış üstü tabloda yok">özel</span>
                      )}
                    </td>
                    <td className="num">
                      {r.avantaj ? (
                        <>
                          <b>{tl(r.avantaj.freemium_fark)}</b>
                          <div className="sub">
                            Plus'a göre {tl(r.avantaj.plus_fark)} · üretim {tl(r.avantaj.uretim)}
                          </div>
                        </>
                      ) : (
                        <span className="muted" title="Rexven siparişi eşleşmedi">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="empty">{dated ? "Bu aralıkta aboneliği biten müşteri yok." : "Bu grupta müşteri yok."}</div>
      )}
      {list.length ? (
        <p className="muted fn-note">
          Premium avantajı: üye ürünü üretici maliyetinin üstüne pakete göre bir payla alır (yenileme fiyatlarında); fark
          müşterinin Rexven siparişlerinden
          {data.uretim_gun && data.uretim_gun < 365 ? ` (son ${int(data.uretim_gun)} gün, yıllığa çevrildi)` : " (son 12 ay)"}{" "}
          hesaplanır, güncel kurla TL. Kargo farkı dahil değil. Mentor: Zoho mağaza kaydının sahibi.
        </p>
      ) : null}
      <div className="ss-controls">
        <button className="btn sm" onClick={() => setPricing(true)}>
          Yenileme fiyatları
        </button>
        {data.fiyat_var ? null : <span className="warn-text">Fiyat girilmedi: teklif ve Premium avantajı boş görünür.</span>}
      </div>
      {pricing ? <RecoPricing onClose={() => setPricing(false)} onSaved={refresh} /> : null}
      {list.length > LIST_SHOWN ? (
        <button className="link-btn" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Daha az göster" : `Tümünü göster (${int(list.length)})`}
        </button>
      ) : null}
    </>
  );
}
