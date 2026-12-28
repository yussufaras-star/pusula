import { useState } from "react";

import { usePolling } from "../api";
import { levelsText, MonthPicker, SCENARIO, ScenarioBar, scenarioAdvice, thisMonth } from "../components/ScenarioBar";
import { StatTile } from "../components/StatTile";
import { int, tl } from "../format";
import type { RecoPrimPayload } from "../types";

const pctRate = (v: number) => `%${String(Math.round(v * 1000) / 10).replace(".", ",")}`;

/** Re-Co · Prim: Re-Co cirosu × senaryo oranı (Nihat). */
export function RecoPrimPage() {
  const [month, setMonth] = useState(thisMonth);
  const { data, error } = usePolling<RecoPrimPayload>(`/api/reco-prim?month=${month}`, 10 * 60_000);
  const t = data?.team;
  const closed = !!data?.kapandi;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Re-Co primi</h1>
          <div className="sub">{data?.kisi ?? "Nihat Kemer"} · o ayki Re-Co cirosu × senaryo oranı · kazanılmış Re-Co-Premium deal'leri, kapanış gününe göre</div>
        </div>
        <MonthPicker month={month} onChange={setMonth} />
      </div>
      {error ? <div className="banner error">Re-Co primi alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && t ? (
        <>
          {t.hedef ? (
            <p className="mp-advice">
              {levelsText(t, data.oranlar, tl, pctRate)}. {scenarioAdvice(t, closed, "", tl).replace(/ {2}/g, " ")}
            </p>
          ) : (
            <div className="banner">Re-Co primi Ocak 2027'de başlıyor; bu ay yalnız ciro gösteriliyor.</div>
          )}
          <div className="tiles four">
            <StatTile
              label={closed ? "Prim" : "Prim (ay sonu tahmini)"}
              value={data.prim === null ? "—" : tl(closed ? data.prim : data.tahmin_prim)}
              expected={data.prim === null ? "senaryo yok" : closed ? "ay kapandı" : `bugüne kadar ${tl(data.prim)}`}
            />
            <StatTile label="Re-Co cirosu" value={tl(t.toplam)} expected={`${int(data.adet)} yenileme · ay sonu tahmini ${tl(t.tahmin)}`} />
            <StatTile
              label="Oran"
              value={pctRate((closed ? t.oran : t.tahmin_oran) ?? data.oranlar[0])}
              expected={t.tahmin_kademe !== null ? `${SCENARIO[closed ? (t.kademe ?? 0) : t.tahmin_kademe]} senaryo` : ""}
            />
            <StatTile label="Gün" value={`${data.gecen_gun} / ${data.ay_gunu}`} expected="ay içi" />
          </div>
          <section className="card mp-board">
            <div className="card-head">
              <h2>Bu ay</h2>
              <span className="hint">Orta ve İyi eşikleri · kesikli çizgi ay sonu tahmini</span>
            </div>
            <div className="card-body">
              <ScenarioBar team={t} closed={closed} fmt={tl} />
              {!closed && data.olursa ? (
                <p className="muted fn-note">Bu hızla: {SCENARIO.map((s, i) => `${s} olursa ${tl(data.olursa?.[i])}`).join(" · ")}.</p>
              ) : null}
              <p className="muted fn-note">
                Eşikler Mehmet Tek'in abonelik senaryosu: 2026 ortalama Re-Co (478 bin TL/ay) × 1,2 Orta, × 1,3 İyi. Alt sınır ve tavan yok.
                Prim maaşla birlikte ödenir ve Finans → Maaş & prim → Ay ödeme tablosuna buradan geçer.
              </p>
            </div>
          </section>
        </>
      ) : null}
    </>
  );
}
