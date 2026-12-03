import { useState } from "react";

import { api, ApiError } from "../api";
import { day, when } from "./format";
import { useFin } from "./ui";

interface SourceStatus {
  ayarli: boolean;
  bagli: boolean;
  faturalar?: number;
  son_senkron?: string | null;
  ilk?: string | null;
  son?: string | null;
}

interface BillSources {
  parasut: SourceStatus;
  qnb: SourceStatus;
}

// Paraşüt dönüşü adrese sonuç bırakır: #/finans/hesaplar?parasut=ok|hata
function returned(): "ok" | "hata" | null {
  const m = window.location.hash.match(/[?&]parasut=(ok|hata)/);
  return m ? (m[1] as "ok" | "hata") : null;
}

/** TR gider faturalarının kaynakları: Paraşüt (bir kez onay) ve QNB e-Fatura (kullanıcı bilgileri Vercel'de). */
export function BillSourcesCard({ tick }: { tick: number }) {
  const { data, error } = useFin<BillSources>("/api/finance/tr-bills/status", tick);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const back = returned();

  async function connect() {
    setBusy(true);
    setFailure(null);
    try {
      const { url } = await api<{ url: string }>("/api/finance/parasut/connect", { method: "POST" });
      window.location.href = url;
    } catch (e) {
      setFailure(e instanceof ApiError ? e.message : "Bağlantı başlatılamadı");
      setBusy(false);
    }
  }

  const stats = (s: SourceStatus) =>
    s.faturalar
      ? `${s.faturalar} fatura · ${day(s.ilk ?? null)} – ${day(s.son ?? null)} · son senkron ${when(s.son_senkron ?? null)}`
      : "henüz fatura alınmadı (bir sonraki senkronda gelir)";

  return (
    <section className="card">
      <div className="card-head">
        <h2>Fatura kaynakları · Türkiye</h2>
        <span className="hint">gider faturaları; her fatura ya Paraşüt'te ya QNB'de</span>
      </div>
      <div className="card-body">
        {back === "ok" ? <div className="banner fin-ok">Paraşüt bağlandı. Faturalar bir sonraki senkronda gelir.</div> : null}
        {back === "hata" ? <div className="banner error">Paraşüt bağlanamadı ya da onay zaman aşımına uğradı; yeniden deneyin.</div> : null}
        {failure ? <div className="banner error">{failure}</div> : null}
        {error ? <div className="banner error">Durum alınamadı: {error.message}</div> : null}
        {data ? (
          <table className="board fin-table">
            <tbody>
              <tr>
                <td>
                  <strong>Paraşüt</strong>
                  <div className="muted">
                    {!data.parasut.ayarli
                      ? "Uygulama bilgileri (PARASUT_CLIENT_ID, _SECRET, _COMPANY_ID, _REDIRECT_URI) Vercel'de yok"
                      : data.parasut.bagli
                        ? stats(data.parasut)
                        : "Ayarlı; bir kez Paraşüt'te onay vermek gerekiyor"}
                  </div>
                </td>
                <td className="num">
                  {data.parasut.ayarli ? (
                    <button className={`btn${data.parasut.bagli ? "" : " primary"}`} disabled={busy} onClick={connect}>
                      {busy ? "Yönlendiriliyor…" : data.parasut.bagli ? "Yeniden bağla" : "Paraşüt'ü bağla"}
                    </button>
                  ) : (
                    <span className="badge neutral">ayarlı değil</span>
                  )}
                </td>
              </tr>
              <tr>
                <td>
                  <strong>QNB e-Fatura</strong>
                  <div className="muted">
                    {data.qnb.ayarli ? stats(data.qnb) : "Web servis bilgileri (QNB_USER, _PASSWORD, _VKN, _ERP_CODE) Vercel'de yok"}
                  </div>
                </td>
                <td className="num">
                  <span className={`badge ${data.qnb.ayarli ? "good" : "neutral"}`}>{data.qnb.ayarli ? "bağlı" : "ayarlı değil"}</span>
                </td>
              </tr>
            </tbody>
          </table>
        ) : null}
      </div>
    </section>
  );
}
