import { useState } from "react";

import { usePolling } from "../api";
import { day, levelsText, monthName, MonthPicker, rate, ScenarioBar, scenarioAdvice, thisMonth, usd } from "../components/ScenarioBar";
import { StatTile } from "../components/StatTile";
import { int, num } from "../format";
import type { MentorPrimPayload } from "../types";

const DATA_NOTE =
  "Ürün adedi Rexven veritabanından her sabah 09:00'da, bir önceki günün sonuna kadar gelir. Pusula'ya yalnız toplamlar yazılır " +
  "(mentor başına ve Rexven geneli günlük ürün); mağaza ve sipariş ayrıntısı yönetici bilgisayarındaki yerel raporda kalır. " +
  "Her ürün o gün mağaza kimdeyse ona sayılır (Zoho Stores).";

/** Mentorluk · Canlı: Rexven bu ay nerede, mentorların dünü ve son günleri. */
export function MentorLivePage() {
  const { data, error } = usePolling<MentorPrimPayload>(`/api/mentor-prim?month=${thisMonth()}`, 10 * 60_000);
  const t = data?.team;
  const last = data?.gunler[0];
  const week = (name: string) => (data?.gunler ?? []).slice(0, 7).reduce((s, g) => s + (g.mentorlar[name] ?? 0), 0);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Mentor canlı</h1>
          <div className="sub">Mentorların mağazalarından çıkan Rexven ürünü · {data?.veri_sonu ? `${day(data.veri_sonu)} sonuna kadar` : "veri bekleniyor"}</div>
        </div>
      </div>
      {error ? <div className="banner error">Veri alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && t ? (
        <>
          <div className="tiles four">
            <StatTile
              label="Rexven bu ay"
              value={int(t.toplam)}
              unit="ürün"
              expected={t.hedef ? `Kötü ${int(t.hedef.kotu)} · Orta ${int(t.hedef.orta)} · İyi ${int(t.hedef.iyi)}` : "senaryo Ocak 2027'de başlıyor"}
            />
            <StatTile
              label="Ay sonu tahmini"
              value={int(t.tahmin)}
              unit="ürün"
              expected={t.tahmin_kademe !== null ? `${t.adlar[t.tahmin_kademe]} senaryo` : `${data.gecen_gun} / ${data.ay_gunu} gün`}
            />
            <StatTile label="Son gün" value={last ? int(last.rexven) : "—"} unit="ürün" expected={last ? `${day(last.day)} · Rexven geneli` : ""} />
            <StatTile label="Mentorlar bu ay" value={int(t.mentor_urun)} unit="ürün" expected={t.toplam ? `Rexven'in %${num((t.mentor_urun / t.toplam) * 100)}'i` : ""} />
          </div>

          <section className="card mp-board">
            <div className="card-head">
              <h2>Mentorlar</h2>
              <span className="hint">{scenarioAdvice(t, data.kapandi, "ürün", int) || "ay içi ürün ve ay sonu tahmini"}</span>
            </div>
            <div className="card-body">
              <ScenarioBar team={t} closed={data.kapandi} />
              {!data.available ? (
                <div className="empty">Bu ay için ürün verisi henüz yok. Yerel günlük iş her sabah 09:00'da yazar.</div>
              ) : (
                <div className="table-wrap">
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Mentor</th>
                        <th className="num">Mağaza</th>
                        <th className="num">{last ? day(last.day) : "Son gün"}</th>
                        <th className="num">Son 7 gün</th>
                        <th className="num">Bu ay</th>
                        <th className="num">Ay sonu tahmini</th>
                        <th className="num">Pay</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.mentors.map((m) => (
                        <tr key={m.rep_id}>
                          <td className="name">{m.name}</td>
                          <td className="num">{int(m.magaza)}</td>
                          <td className="num">{last ? int(last.mentorlar[m.name] ?? 0) : "—"}</td>
                          <td className="num">{int(week(m.name))}</td>
                          <td className="num cm-prim">{int(m.urun)}</td>
                          <td className="num">{int(m.tahmin_urun)}</td>
                          <td className="num">%{num(m.pay)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>

          {data.gunler.length ? (
            <section className="card">
              <div className="card-head">
                <h2>Gün gün</h2>
                <span className="hint">son {data.gunler.length} gün · ürün</span>
              </div>
              <div className="card-body">
                <div className="table-wrap">
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Gün</th>
                        <th className="num">Rexven</th>
                        {data.mentors.map((m) => (
                          <th key={m.rep_id} className="num">
                            {m.name.split(" ")[0]}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {data.gunler.map((g) => (
                        <tr key={g.day}>
                          <td>{day(g.day)}</td>
                          <td className="num cm-prim">{int(g.rexven)}</td>
                          {data.mentors.map((m) => (
                            <td key={m.rep_id} className="num">
                              {int(g.mentorlar[m.name] ?? 0)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="muted fn-note">{DATA_NOTE}</p>
              </div>
            </section>
          ) : null}
        </>
      ) : null}
    </>
  );
}

/** Mentorluk · Prim: ürün × senaryo oranı, ay sonu tahmini ve her senaryoda ne olurdu. */
export function MentorPrimPage() {
  const [month, setMonth] = useState(thisMonth);
  const { data, error } = usePolling<MentorPrimPayload>(`/api/mentor-prim?month=${month}`, 10 * 60_000);
  const t = data?.team;
  const closed = !!data?.kapandi;
  const showIf = !!t?.hedef && !closed;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Mentor primi</h1>
          <div className="sub">Mentorun mağazalarından çıkan Rexven ürünü × senaryo oranı · senaryo Rexven'in o ayki toplam ürününe göre</div>
        </div>
        <MonthPicker month={month} onChange={setMonth} />
      </div>

      {error ? <div className="banner error">Mentor primi alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && t ? (
        <>
          {t.hedef === null ? (
            <div className="banner">{monthName(month)} için senaryo yok: prim Ocak 2027'de başlıyor. Aşağıda yalnız ürün adetleri var.</div>
          ) : (
            <p className="mp-advice">
              {levelsText(t, data.oranlar, int, rate)}. {scenarioAdvice(t, closed, "ürün", int)}
            </p>
          )}
          <div className="tiles four">
            <StatTile
              label="Rexven ürünü"
              value={int(t.toplam)}
              unit={t.hedef ? `/ ${int(t.hedef.orta)} Orta` : undefined}
              expected={closed ? "ay kapandı" : `ay sonu tahmini ${int(t.tahmin)}`}
              title="Şirketin bu ay gönderdiği toplam ürün; senaryoyu bu belirler"
            />
            <StatTile
              label="Ürün başı prim"
              value={rate(closed ? t.oran : t.tahmin_oran)}
              expected={t.hedef ? (closed ? `${t.adlar[t.kademe ?? 0]} senaryo` : `şu an ${rate(t.oran)} · tahmine göre`) : "senaryo yok"}
            />
            <StatTile
              label={closed ? "Toplam prim" : "Toplam prim (ay sonu tahmini)"}
              value={usd(closed ? t.havuz : t.tahmin_havuz)}
              expected={`mentorlar ${int(t.mentor_urun)} ürün${closed ? "" : ` · bugüne kadar ${usd(t.havuz)}`}`}
            />
            <StatTile label="Veri" value={day(data.veri_sonu)} expected={`${data.gecen_gun} / ${data.ay_gunu} gün`} title="Ürün verisinin olduğu son gün" />
          </div>

          <section className="card mp-board">
            <div className="card-head">
              <h2>Mentorlar</h2>
              <span className="hint">prim = kendi ürünü × senaryo oranı · alt sınır ve tavan yok</span>
            </div>
            <div className="card-body">
              <ScenarioBar team={t} closed={closed} />
              {!data.available ? (
                <div className="empty">Bu ay için ürün verisi henüz yok.</div>
              ) : (
                <div className="table-wrap">
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Mentor</th>
                        <th className="num">Mağaza</th>
                        <th className="num">Ürün</th>
                        <th className="num">Pay</th>
                        <th className="num">Prim</th>
                        {closed ? null : <th className="num">Ay sonu tahmini</th>}
                        {showIf
                          ? t.adlar.map((s) => (
                              <th key={s} className="num">
                                {s} olursa
                              </th>
                            ))
                          : null}
                      </tr>
                    </thead>
                    <tbody>
                      {data.mentors.map((m) => (
                        <tr key={m.rep_id}>
                          <td className="name">{m.name}</td>
                          <td className="num">{int(m.magaza)}</td>
                          <td className="num">{int(m.urun)}</td>
                          <td className="num">%{num(m.pay)}</td>
                          <td className="num cm-prim">{usd(m.prim)}</td>
                          {closed ? null : (
                            <td className="num">
                              {usd(m.tahmin_prim)}
                              <div className="sub">{int(m.tahmin_urun)} ürün</div>
                            </td>
                          )}
                          {showIf
                            ? (m.olursa ?? []).map((v, i) => (
                                <td key={t.adlar[i]} className="num">
                                  {usd(v)}
                                </td>
                              ))
                            : null}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="muted fn-note">
                {DATA_NOTE} Senaryolar Rexven 2027 finansal projeksiyonundan (aylık ürün, Shopify dahil); Kötü'ye ulaşamayan ay Çok kötü sayılır.
                Prim maaşla birlikte ödenir ve Finans → Maaş & prim → Ay ödeme tablosuna buradan geçer. Mentor grubuna özet yalnız yönetici
                isteyince gider.
              </p>
            </div>
          </section>
        </>
      ) : null}
    </>
  );
}
