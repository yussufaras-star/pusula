import { useState } from "react";

import { ChurnBoard } from "../components/ChurnBoard";
import { KampPremium } from "../components/KampPremium";
import { PaketBoard } from "../components/PaketBoard";
import { RecoBoard } from "../components/RecoBoard";

// Müşteriyi elde tutma ekibi (satış sonrası). pusula/paket.py OWNERS ile aynı.
const TEAM = ["Nihat Kemer", "Burcu Özkan"];

/** Müşteriyi elde tutma raporları: mevcut müşterinin yenilemesi, aboneliği, churn'ü ve paketi.
 * Kişi seçimi sayfanın tamamına uygulanır (Kamp → Premium hariç: o ekip geneli). */
export function RetentionPage() {
  const [owner, setOwner] = useState("");

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Raporlar · müşteriyi elde tutma</h1>
          <div className="sub">Nihat Kemer ve Burcu Özkan'ın müşterileri: yenileme, abonelik bitişleri, churn ve paket · bugünkü durum</div>
        </div>
        <div className="chips" role="group" aria-label="Müşteri sahibi">
          {["", ...TEAM].map((o) => (
            <button key={o || "all"} className={`chip${owner === o ? " on" : ""}`} aria-pressed={owner === o} onClick={() => setOwner(o)}>
              {o || "Tüm müşteriler"}
            </button>
          ))}
        </div>
      </div>

      <section className="card">
        <div className="card-head">
          <h2>Churn</h2>
          <span className="hint">ücretli churn ve tam churn · vade ayına göre yenileme kohortu · isme tıkla: CRM kişi kartı</span>
        </div>
        <div className="card-body">
          <ChurnBoard owner={owner} />
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Re-Co · yenileme ve abonelik takibi</h2>
          <span className="hint">mevcut müşteriler satıyor mu, yeniledi mi · abonelik bitişine göre süz · isme tıkla: CRM kişi kartı</span>
        </div>
        <div className="card-body">
          <RecoBoard owner={owner} />
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Paket dağılımı</h2>
          <span className="hint">Zoho müşteri kaydındaki pakete göre müşteriler · bugünkü durum</span>
        </div>
        <div className="card-body">
          <PaketBoard owner={owner} />
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Kamp → Premium dönüşümü</h2>
          <span className="hint">Kamp ile kişiye dönüp sonra Premium alanlar · son 5 ay · tüm ekip · satıra tıkla: kişiler</span>
        </div>
        <div className="card-body">
          <KampPremium />
        </div>
      </section>
    </>
  );
}
