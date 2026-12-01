import { usePolling } from "../api";
import { ShareButton } from "./ShareButton";
import type { Praise } from "../types";

/** Haftanın tebrikleri: haftanın her iş günü panele giren temsilciler ve somut gelişimleri
 * (önceki haftaların ortalamasına göre). Girmeyenlerin gün sayısı yalnız yöneticiye, görselde yok.
 * Biten hafta analiz edilince gün içi kart işi kanala bir kez gönderir. Yalnız yönetici. */
export function PraiseCard({ week, weekText }: { week: string; weekText: string }) {
  const { data, error } = usePolling<Praise>(`/api/conversations/praise?week=${week}`, 0);

  if (error) return <div className="banner error">Tebrik kartı alınamadı: {error.message}</div>;
  if (!data || data.week_start !== week) return <div className="skeleton" />;
  const praised = data.temsilciler.filter((r) => r.tebrik);
  const others = data.temsilciler.filter((r) => !r.tebrik);

  return (
    <section className="card" data-share="tebrik">
      <div className="card-head">
        <h2>Haftanın tebrikleri 👏</h2>
        <span className="hint">{weekText} · Pusula'yı her iş günü açanlar</span>
        {praised.length ? <ShareButton kart="tebrik" baslik={`Haftanın tebrikleri · ${weekText}`} donem={week} /> : null}
      </div>
      <div className="card-body">
        {praised.length ? (
          <div className="pr-grid">
            {praised.map((r) => (
              <div key={r.rep_id} className="pr-item">
                <div className="pr-name">Tebrikler {r.name.split(" ")[0]}!</div>
                <div className="muted">
                  Bu hafta {r.is_gunu} iş gününün hepsinde panele girdin
                  {r.analiz_dk ? `, analiz ekranında yaklaşık ${r.analiz_dk} dk geçirdin` : ""}.
                </div>
                {r.maddeler.length ? (
                  <ul className="pr-list">
                    {r.maddeler.map((m) => (
                      <li key={m}>{m}</li>
                    ))}
                  </ul>
                ) : (
                  <div className="muted pr-empty">Bu hafta öne çıkan bir sayı değişimi yok; düzenin için teşekkürler.</div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">Bu hafta her iş günü panele giren olmadı.</div>
        )}
        {others.length ? (
          <p className="muted fn-note" data-share-skip>
            Her gün girmeyenler (yalnız sen görürsün):{" "}
            {others.map((r) => `${r.name} ${r.girdigi_gun}/${r.is_gunu} gün`).join(" · ")}
          </p>
        ) : null}
        <p className="muted fn-note">
          Her iş günü (izin hariç) en az bir kez Pusula'ya girenler tebrik alır. Oklar önceki {data.kiyas_hafta} haftanın
          ortalamasından bu haftaya; yalnız belirgin gelişimler yazılır.
        </p>
      </div>
    </section>
  );
}
