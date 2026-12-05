import { useState } from "react";

import { usePolling } from "../api";
import { tl } from "../format";
import { Compare } from "./CiroTrend";
import { CiroLeadChart } from "./CiroLeadChart";
import { LeadCiro } from "./LeadCiro";
import type { CiroLeadPayload, CiroTrend, OverviewSpan } from "../types";

const SPANS: { key: OverviewSpan; label: string }[] = [
  { key: "3", label: "3 ay" },
  { key: "6", label: "6 ay" },
  { key: "12", label: "12 ay" },
  { key: "yil", label: "Bu yıl" },
];

/** Raporlar · edinme: aynı güne kadar ciro kıyası, ciro + gelen lead grafiği, korelasyon ayrıntısı (açılır). */
export function CiroLeadCard({ trend }: { trend: CiroTrend | null | undefined }) {
  const [span, setSpan] = useState<OverviewSpan>("6");
  const { data, error } = usePolling<CiroLeadPayload>(`/api/ciro-lead?span=${span}`, 0);

  return (
    <>
      {trend ? (
        <div className="trend-cmps">
          <Compare label="Bu hafta · geçen haftanın aynı gününe kadar" t={trend.ayni_gune.hafta} />
          <Compare label="Bu ay · geçen ayın aynı gününe kadar" t={trend.ayni_gune.ay} />
        </div>
      ) : null}
      <div className="chips trend-chips" role="group" aria-label="Dönem">
        {SPANS.map((s) => (
          <button key={s.key} className={`chip${span === s.key ? " on" : ""}`} onClick={() => setSpan(s.key)} aria-pressed={span === s.key}>
            {s.label}
          </button>
        ))}
      </div>
      {error ? (
        <div className="banner error">Ciro ve lead serisi alınamadı: {error.message}</div>
      ) : !data || data.span !== span ? (
        <div className="skeleton" />
      ) : !data.available || !data.seri ? (
        <div className="empty">Lead oluşma zamanları ilk saatlik güncellemeyle gelecek.</div>
      ) : (
        <CiroLeadChart weeks={data.seri} pick="edinme" />
      )}
      <p className="muted fn-note">
        Ciro: kazanılan satışlar, Re-Co yenilemeleri hariç (onlar elde tutmada). Gelen lead: Zoho'da oluşturulduğu gün; toplu
        aktarım günleri sayılmaz. Kesik çizgi süren hafta; onu üstteki "aynı güne kadar" kıyasıyla değerlendir. Hafta
        pazartesi başlar.
        {data?.lead_basi_ciro ? ` Tamamlanmış haftalarda lead başı ciro ${tl(data.lead_basi_ciro)}.` : ""}
      </p>
      <details className="cl-detail">
        <summary>Lead ↔ ciro korelasyonu</summary>
        <LeadCiro compact />
      </details>
    </>
  );
}
