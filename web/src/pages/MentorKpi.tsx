import { Fragment, useState } from "react";

import { usePolling } from "../api";
import { day } from "../components/ScenarioBar";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { int, num, type Tone } from "../format";
import type { KpiStore, MentorKpiPayload } from "../types";

const pct = (v: number | null) => (v === null ? "—" : `%${num(v)}`);

function StoreTable({ rows, empty, showOld }: { rows: KpiStore[]; empty: string; showOld?: boolean }) {
  if (!rows.length) return <div className="empty">{empty}</div>;
  return (
    <table className="board">
      <thead>
        <tr>
          <th>Mağaza</th>
          <th>Paket</th>
          <th className="num">Dönemde sipariş</th>
          <th>Abonelik bitişi</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((s) => (
          <tr key={s.store_id}>
            <td className="name">{s.name ?? s.store_id}</td>
            <td>{showOld ? `${s.eski_paket ?? "—"} → ${s.paket ?? "boş"}` : s.paket}</td>
            <td className="num">{s.siparis === null ? "—" : int(s.siparis)}</td>
            <td>{day(s.abonelik_bit)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function trendChange(t: { ucretli: number }[]): number | null {
  return t.length >= 2 ? t[t.length - 1].ucretli - t[0].ucretli : null;
}

const AY = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];

/** Ölçülen aylar: "Ekim–Kasım 2026". */
function period(d: { bas: string | null; bit: string | null } | undefined): string {
  if (!d?.bas || !d.bit) return "";
  const [ay, am] = d.bas.split("-").map(Number);
  const [by, bm] = d.bit.split("-").map(Number);
  if (ay === by && am === bm) return `${AY[am - 1]} ${ay}`;
  return `${AY[am - 1]}${ay === by ? "" : ` ${ay}`}–${AY[bm - 1]} ${by}`;
}

/** Şirket churn'üne göre sinyal: %50 ve üstü kritik, %30 altı iyi. */
function churnTone(v: number | null): Tone {
  if (v === null) return "neutral";
  return v >= 50 ? "critical" : v < 30 ? "good" : "warning";
}

/** Mentorluk · KPI: mağazalar büyüyor mu, ücretli paket kalıyor mu, müşteriler yeniliyor mu (churn). */
export function MentorKpiPage() {
  const [esik, setEsik] = useState(30);
  const [open, setOpen] = useState<{ rep: string; list: "esik" | "dusen" } | null>(null);
  const { data, error } = usePolling<MentorKpiPayload>(`/api/mentor-kpi?esik=${esik}`, 30 * 60_000);
  const e = data?.ekip;
  const toggle = (rep: string, list: "esik" | "dusen") => setOpen((o) => (o?.rep === rep && o.list === list ? null : { rep, list }));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Mentor KPI</h1>
          <div className="sub">
            {data?.available ? `Son ${data.gun} gün (${day(data.baslangic)} – ${day(data.bitis)}) · Zoho Stores` : "Zoho Stores"} · ücretli: Premium, Elite, Plus
          </div>
        </div>
        <div className="chips" role="group" aria-label="Satış eşiği">
          {(data?.esikler ?? [0, 30, 100]).map((v) => (
            <button key={v} className={`chip${esik === v ? " on" : ""}`} aria-pressed={esik === v} onClick={() => setEsik(v)}>
              {v === 0 ? "Siparişsiz" : `28 günde < ${v}`}
            </button>
          ))}
        </div>
      </div>
      {error ? <div className="banner error">KPI'lar alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && !data.available ? <div className="empty">Zoho Stores günlük kaydı henüz yok.</div> : null}
      {data?.available && e ? (
        <>
          <div className="tiles four">
            <StatTile label="Ücretli mağaza" value={int(e.ucretli)} expected={`${int(e.magaza)} mağazanın · mentorlarda`} />
            <StatTile
              label="Bırakan müşteri"
              value={`${int(e.churn.kaybedildi)} / ${int(e.churn.vadesi_dolan)}`}
              expected={`${period(data.churn_donem)} aboneliği dolan · churn ${pct(e.churn.churn)} · tam ${pct(e.churn.tam_churn)}`}
              tone={churnTone(e.churn.churn)}
              title="Şirketin churn tanımı: vadesine kadar yenilemeyen ÷ vadesi dolan, müşteri bazında"
            />
            <StatTile
              label="Mentorsuz müşteri"
              value={`${int(e.mentorsuz_churn.kaybedildi)} / ${int(e.mentorsuz_churn.vadesi_dolan)}`}
              expected={`bıraktı · churn ${pct(e.mentorsuz_churn.churn)} · mağaza kaydı yok`}
              title="Zoho Stores'ta mağazası olmayan abonelik müşterileri: karşılaştırma için"
            />
            <StatTile
              label={esik === 0 ? "Siparişsiz ücretli" : "Eşik altı ücretli"}
              value={int(e.esik_alti)}
              expected={esik === 0 ? "dönemde hiç sipariş yok" : `dönemde < ${num(data.esik_donem ?? esik)} sipariş · ${int(e.siparissiz)} hiç yok`}
            />
          </div>

          <section className="card mp-board">
            <div className="card-head">
              <h2>Mentorlar</h2>
              <span className="hint">sayıya tıkla: mağaza listesi · churn {period(data.churn_donem)}, müşteri bazında</span>
            </div>
            <div className="card-body">
              <div className="table-wrap">
                <table className="board">
                  <thead>
                    <tr>
                      <th>Mentor</th>
                      <th className="num">Mağaza</th>
                      <th className="num">Ücretli</th>
                      <th className="num">{esik === 0 ? "Siparişsiz" : "Eşik altı"}</th>
                      <th className="num">Bırakan / dolan</th>
                      <th className="num">60 günde vade</th>
                      <th className="num">Ücretsize düşen</th>
                      <th className="num">Bu ay ürün</th>
                      <th>Ücretli gidişat</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.mentors.map((m) => (
                      <Fragment key={m.rep_id}>
                        <tr>
                          <td className="name">{m.name}</td>
                          <td className="num">{int(m.magaza)}</td>
                          <td className="num">{int(m.ucretli)}</td>
                          <td className="num">
                            <button className="link-btn" onClick={() => toggle(m.rep_id, "esik")} aria-expanded={open?.rep === m.rep_id && open.list === "esik"}>
                              {int(m.esik_alti_sayi)}
                            </button>
                            <div className="sub">{m.ucretli ? `%${num((m.esik_alti_sayi / m.ucretli) * 100)}` : ""}</div>
                          </td>
                          <td className="num" title={m.churn.kaybedildi ? `${m.churn.ucretsiz} ücretsize düştü · ${m.churn.tamamen} tamamen gitti` : undefined}>
                            {int(m.churn.kaybedildi)} / {int(m.churn.vadesi_dolan)}
                            <div className={`sub${churnTone(m.churn.churn) === "critical" ? " warn-text" : ""}`}>churn {pct(m.churn.churn)}</div>
                          </td>
                          <td className="num">{int(m.churn.yaklasan)}</td>
                          <td className="num">
                            <button className="link-btn" onClick={() => toggle(m.rep_id, "dusen")} aria-expanded={open?.rep === m.rep_id && open.list === "dusen"}>
                              {int(m.dusen_sayi)}
                            </button>
                            <div className="sub">{m.yukselen ? `${int(m.yukselen)} yükseldi` : ""}</div>
                          </td>
                          <td className="num">
                            {int(m.urun)}
                            <div className="sub">{m.urun_magaza !== null ? `mağaza başı ${num(m.urun_magaza)}` : ""}</div>
                          </td>
                          <td className="kpi-trend">
                            <Sparkline values={m.trend.map((t) => t.ucretli)} label={`${m.name}: haftalık ücretli mağaza`} />
                            {trendChange(m.trend) !== null ? (
                              <div className={`sub ${(trendChange(m.trend) ?? 0) < 0 ? "warn-text" : ""}`}>
                                {(trendChange(m.trend) ?? 0) > 0 ? "+" : ""}
                                {int(trendChange(m.trend))} · {m.trend.length - 1} haftada
                              </div>
                            ) : null}
                          </td>
                        </tr>
                        {open?.rep === m.rep_id ? (
                          <tr>
                            <td colSpan={9}>
                              {open.list === "esik" ? (
                                <StoreTable rows={m.esik_alti} empty="Eşiğin altında ücretli mağaza yok." />
                              ) : (
                                <StoreTable rows={m.dusen} empty="Dönemde ücretsize düşen mağaza yok." showOld />
                              )}
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted fn-note">
                Churn şirketin tanımıyla (Satış → Churn ile aynı): müşteri bazında, aboneliği o dönemde dolanlardan vadesine kadar
                yenilemeyen; tam churn = hesabı kapanan ya da hiç satışı kalmayan. Ölçüm Ekim 2026'dan, kapanmış aylar. Müşteri,
                mağazalarının bugünkü sahibi olan mentora yazılır. Ücretsize düşen mağaza churn değil erken uyarıdır (son {data.gun} gün).
                Mentor arama yapmaz; yenileme Re-Co'nun işi.{" "}
                Zoho'daki sipariş sayısı mağazanın toplamıdır ve haftada bir güncellenir; dönemdeki sipariş iki günün farkıdır. Eşik 28 gün için
                yazılır, kayıt daha kısaysa gün payıyla küçülür (günlük kayıt 9 Aralık 2026'da başladı). Bugün ücretli olup dönem başında kaydı
                olmayan mağaza eşiğe girmez. Ürün sütunu Rexven'den, mentor primiyle aynı kaynak. Ücretli gidişat haftalık örnek günlerde
                ücretli mağaza sayısıdır.
              </p>
            </div>
          </section>
        </>
      ) : null}
    </>
  );
}
