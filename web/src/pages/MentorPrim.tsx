import { Fragment, useState } from "react";

import { usePolling } from "../api";
import { StatTile } from "../components/StatTile";
import { int, num } from "../format";
import type { MentorPrimPayload, MentorPrimTeam } from "../types";

const monthFmt = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" });
const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", timeZone: "UTC" });
const usd = (v: number | null) => (v === null ? "—" : `${int(v)} $`);
const rate = (v: number | null) => (v === null ? "—" : `${v.toFixed(2).replace(".", ",")} $`);
const day = (iso: string | null) => (iso ? dayFmt.format(new Date(`${iso}T00:00:00Z`)) : "—");

function thisMonth(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul" }).format(new Date()).slice(0, 7);
}

function shift(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + by, 1));
  return d.toISOString().slice(0, 7);
}

/** Ekibin hedefe oranı çubuğu: kademe eşikleri (%80 / %100 / %123), gerçekleşen ve ay sonu tahmini. */
function TeamBar({ team, tiers, closed }: { team: MentorPrimTeam; tiers: MentorPrimPayload["tiers"]; closed: boolean }) {
  const now = team.oran_hedef ?? 0;
  const forecast = team.tahmin_oran_hedef ?? 0;
  const max = Math.max(140, now + 5);
  const x = (v: number) => `${Math.min(v / max, 1) * 100}%`;
  return (
    <div className="cm-bar" title={`Hedefe göre %${num(now)}${closed ? "" : ` · ay sonu tahmini %${num(forecast)}`}`}>
      <div className="cm-fill" style={{ width: x(now) }} />
      {tiers
        .filter((t) => t.esik > 0)
        .map((t) => (
          <div key={t.esik} className="cm-tick" style={{ left: x(t.esik) }}>
            <span>
              %{t.esik} → {rate(t.oran)}
            </span>
          </div>
        ))}
      {!closed && forecast > now ? <div className="cm-forecast" style={{ left: x(forecast) }} /> : null}
    </div>
  );
}

/** Yön gösteren tek cümle: ekip nerede bitecek, bir üst kademe için ne gerekiyor. */
function advice(data: MentorPrimPayload): string {
  const t = data.team;
  if (t.hedef === null) return "";
  if (data.kapandi) return `Ay kapandı: ekip hedefe göre %${num(t.oran_hedef)}, sipariş başı ${rate(t.oran)} · toplam prim ${usd(t.havuz)}.`;
  const parts = [`Bu hızla ay sonu: hedefe göre %${num(t.tahmin_oran_hedef)}, sipariş başı ${rate(t.tahmin_oran)}.`];
  if (t.sonraki) {
    parts.push(
      `%${t.sonraki.esik} kademesi (${rate(t.sonraki.oran)}) için ekibe ${int(t.sonraki.kalan)} sipariş kaldı` +
        (t.sonraki.gunluk_gereken ? `, günde ~${int(t.sonraki.gunluk_gereken)}.` : "."),
    );
  }
  const drop = data.mentors
    .map((m) => ({ name: m.name, fark: m.dusen.reduce((s, d) => s + d.gecen_ay - d.bu_ay, 0) }))
    .sort((a, b) => b.fark - a.fark)[0];
  if (drop && drop.fark > 0) parts.push(`En büyük düşüş: ${drop.name} (satıcıları geçen ayın aynı günlerine göre −${int(drop.fark)} sipariş).`);
  return parts.join(" ");
}

export function MentorPrimPage() {
  const [month, setMonth] = useState(thisMonth);
  const { data, error } = usePolling<MentorPrimPayload>(`/api/mentor-prim?month=${month}`, 10 * 60_000);
  const [open, setOpen] = useState<string | null>(null);
  const t = data?.team;
  const closed = !!data?.kapandi;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Mentor primi</h1>
          <div className="sub">
            Mentorların mağazalarından çıkan Rexven siparişi × ekip kademesi · ekip hedefi 2027 projeksiyonunun Orta senaryosu
          </div>
        </div>
        <div className="chips" role="group" aria-label="Ay">
          <button className="chip" onClick={() => setMonth((m) => shift(m, -1))} aria-label="Önceki ay">
            ‹
          </button>
          <button className={`chip${month === thisMonth() ? " on" : ""}`} onClick={() => setMonth(thisMonth())}>
            {monthFmt.format(new Date(`${month}-01T00:00:00Z`))}
          </button>
          <button className="chip" onClick={() => setMonth((m) => shift(m, 1))} aria-label="Sonraki ay">
            ›
          </button>
        </div>
      </div>

      {error ? <div className="banner error">Mentor primi alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && t ? (
        <>
          {t.hedef === null ? (
            <div className="banner">Bu ay için ekip hedefi yok: prim Ocak 2027'de başlıyor. Aşağıda yalnız sipariş adetleri var.</div>
          ) : (
            <p className="mp-advice">{advice(data)}</p>
          )}
          <div className="tiles four">
            <StatTile
              label="Ekip siparişi"
              value={int(t.siparis)}
              unit={t.hedef ? `/ ${int(t.hedef)}` : undefined}
              expected={t.hedef ? `hedefe göre %${num(t.oran_hedef)}${closed ? "" : ` · tahmin ${int(t.tahmin_siparis)}`}` : `tahmin ${int(t.tahmin_siparis)}`}
              title="Mentorların mağazalarından bu ay Rexven'e düşen sipariş (verinin tam olduğu güne kadar)"
            />
            <StatTile
              label="Sipariş başı prim"
              value={rate(closed ? t.oran : t.tahmin_oran)}
              expected={closed ? "ay kapandı" : `şu an ${rate(t.oran)} · tahmine göre`}
              title="Ekibin hedefe oranına göre: %80 altı 0,02 $ · %80–100 0,03 $ · %100+ 0,04 $ · %123+ 0,05 $"
            />
            <StatTile
              label={closed ? "Toplam prim" : "Toplam prim (ay sonu tahmini)"}
              value={usd(closed ? t.havuz : t.tahmin_havuz)}
              expected={closed ? "ödenecek" : `bugüne kadar ${usd(t.havuz)}`}
              title="Havuz = ekip siparişi × sipariş başı prim; her mentor sipariş payı kadar alır"
            />
            <StatTile
              label="Veri"
              value={day(data.veri_sonu)}
              expected={`${data.gecen_gun} / ${data.ay_gunu} gün · atama ${day(data.atama_gunu)}`}
              title="Rexven sipariş verisinin tam olduğu son gün. Mağaza ataması ay başındaki kayıttan; ay ortasındaki devir o ayı değiştirmez."
            />
          </div>

          <section className="card mp-board">
            <div className="card-head">
              <h2>Mentorlar</h2>
              <span className="hint">prim = kendi siparişi × ekibin sipariş başı primi · satıra tıkla: en çok düşen satıcılar</span>
            </div>
            <div className="card-body">
              {t.hedef !== null ? <TeamBar team={t} tiers={data.tiers} closed={closed} /> : null}
              {!data.available ? (
                <div className="empty">Bu ay için sipariş verisi henüz yok.</div>
              ) : (
                <div className="table-wrap">
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Mentor</th>
                        <th className="num">Mağaza</th>
                        <th className="num">Sipariş veren satıcı</th>
                        <th className="num">Sipariş</th>
                        <th className="num">Pay</th>
                        <th className="num">Prim</th>
                        {closed ? null : <th className="num">Ay sonu tahmini</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {data.mentors.map((m) => (
                        <Fragment key={m.rep_id}>
                          <tr className="clickable" onClick={() => setOpen((o) => (o === m.rep_id ? null : m.rep_id))} aria-expanded={open === m.rep_id}>
                            <td className="name">{m.name}</td>
                            <td className="num">{int(m.magaza)}</td>
                            <td className="num">{int(m.satici)}</td>
                            <td className="num">{int(m.siparis)}</td>
                            <td className="num">%{num(m.pay)}</td>
                            <td className="num cm-prim">{usd(m.prim)}</td>
                            {closed ? null : (
                              <td className="num wrap">
                                {usd(m.tahmin_prim)}
                                <div className="sub">{int(m.tahmin_siparis)} sipariş</div>
                              </td>
                            )}
                          </tr>
                          {open === m.rep_id ? (
                            <tr>
                              <td colSpan={closed ? 6 : 7}>
                                {m.dusen.length ? (
                                  <table className="board">
                                    <thead>
                                      <tr>
                                        <th>Satıcı</th>
                                        <th className="num">Geçen ay (aynı günler)</th>
                                        <th className="num">Bu ay</th>
                                        <th className="num">Fark</th>
                                      </tr>
                                    </thead>
                                    <tbody>
                                      {m.dusen.map((d) => (
                                        <tr key={d.satici}>
                                          <td className="name">{d.satici}</td>
                                          <td className="num">{int(d.gecen_ay)}</td>
                                          <td className="num">{int(d.bu_ay)}</td>
                                          <td className="num warn-text">−{int(d.gecen_ay - d.bu_ay)}</td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                ) : (
                                  <div className="empty">Geçen ayın aynı günlerine göre düşen satıcı yok.</div>
                                )}
                              </td>
                            </tr>
                          ) : null}
                        </Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="muted fn-note">
                Sayılan: mentorun mağazalarının satıcılarından ay içinde Rexven'e düşen siparişler. Satıcı, mağazalarının çoğu
                kimdeyse onun. Ekip hedefi 2027 finansal projeksiyonundan (Orta senaryo) aylık tek rakam. Sipariş başı prim
                ekibin hedefe oranına göre (%80 altı 0,02 $ · %80–100 0,03 $ · %100 ve üstü 0,04 $ · %123 ve üstü, İyi senaryo,
                0,05 $) ve mentorun o ayki tüm siparişine uygulanır. Mentorlar pazartesi gidişatı, ay kapanınca kesin primi Cliq'ten
                alır.
              </p>
            </div>
          </section>
        </>
      ) : null}
    </>
  );
}
