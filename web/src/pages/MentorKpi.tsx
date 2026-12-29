import { Fragment, useState } from "react";

import { usePolling } from "../api";
import { day } from "../components/ScenarioBar";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { int, num } from "../format";
import type { KpiCall, KpiStore, MentorKpiPayload, MentorKpiRow } from "../types";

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

const CALL_TAG: Record<KpiCall["tur"], { label: string; cls: string }> = {
  bitiyor: { label: "Abonelik bitiyor", cls: "warning" },
  dusen: { label: "Ücretsize düştü", cls: "critical" },
  siparissiz: { label: "Siparişsiz", cls: "neutral" },
};

/** Mentor başına bugün aranacak mağazalar: aboneliği bitecek, ücretsize düşen, siparişsiz ücretli. */
function CallList({ mentors, days }: { mentors: MentorKpiRow[]; days: number }) {
  const [rep, setRep] = useState<string | null>(null);
  const chosen = mentors.find((m) => m.rep_id === rep) ?? mentors[0];
  if (!chosen) return null;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Bugün aranacaklar</h2>
        <span className="hint">önem sırasıyla: aboneliği {days} gün içinde biten, ücretsize düşen, hiç sipariş almayan ücretli · her sabah mentora Cliq'ten gider (ilk 8)</span>
      </div>
      <div className="card-body">
        <div className="chips kpi-call-chips" role="group" aria-label="Mentor">
          {mentors.map((m) => (
            <button key={m.rep_id} className={`chip${m.rep_id === chosen.rep_id ? " on" : ""}`} aria-pressed={m.rep_id === chosen.rep_id} onClick={() => setRep(m.rep_id)}>
              {m.name.split(" ")[0]} · {int(m.aranacak.length)}
            </button>
          ))}
        </div>
        {chosen.aranacak.length ? (
          <div className="table-wrap">
            <table className="board">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Mağaza</th>
                  <th>Neden</th>
                  <th>Ayrıntı</th>
                </tr>
              </thead>
              <tbody>
                {chosen.aranacak.map((c, i) => (
                  <tr key={c.store_id}>
                    <td className="num">{i + 1}</td>
                    <td className="name wrap">{c.name ?? c.store_id}</td>
                    <td>
                      <span className={`badge ${CALL_TAG[c.tur].cls}`}>{CALL_TAG[c.tur].label}</span>
                    </td>
                    <td className="wrap">{c.neden}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty">{chosen.name} için bugün aranacak acil mağaza yok.</div>
        )}
      </div>
    </section>
  );
}

function trendChange(t: { ucretli: number }[]): number | null {
  return t.length >= 2 ? t[t.length - 1].ucretli - t[0].ucretli : null;
}

/** Mentorluk · KPI: mağazalar büyüyor mu, ücretli paket kalıyor mu, kim eşiğin altında, bugün kim aranacak. */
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
          <h1>Mentor KPI ve aranacaklar</h1>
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
              label="Paket churn'ü"
              value={pct(e.churn)}
              expected={`${int(e.dusen)} mağaza ücretsize düştü · ${int(e.yukselen)} yükseldi`}
              title="Dönem başında ücretliyken bugün Freemium / Free / boş olan mağaza ÷ dönem başı ücretli"
            />
            <StatTile
              label={esik === 0 ? "Siparişsiz ücretli" : "Eşik altı ücretli"}
              value={int(e.esik_alti)}
              expected={esik === 0 ? "dönemde hiç sipariş yok" : `dönemde < ${num(data.esik_donem ?? esik)} sipariş · ${int(e.siparissiz)} hiç yok`}
            />
            <StatTile
              label="Aboneliği bitecek"
              value={int(e.bitiyor)}
              expected={`${data.yenileme_gun ?? 14} gün içinde · ücretli · toplam ${int(e.aranacak)} aranacak`}
              tone={e.bitiyor ? "warning" : "neutral"}
            />
          </div>

          <CallList mentors={data.mentors} days={data.yenileme_gun ?? 14} />

          <section className="card mp-board">
            <div className="card-head">
              <h2>Mentorlar</h2>
              <span className="hint">sayıya tıkla: mağaza listesi · churn dönem başındaki mentora yazılır</span>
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
                      <th className="num">Ücretsize düşen</th>
                      <th className="num">Churn</th>
                      <th className="num">Yükselen</th>
                      <th className="num">Dönemde sipariş</th>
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
                          <td className="num">
                            <button className="link-btn" onClick={() => toggle(m.rep_id, "dusen")} aria-expanded={open?.rep === m.rep_id && open.list === "dusen"}>
                              {int(m.dusen_sayi)}
                            </button>
                          </td>
                          <td className={`num${m.churn !== null && m.churn > 5 ? " warn-text" : ""}`}>{pct(m.churn)}</td>
                          <td className="num">{int(m.yukselen)}</td>
                          <td className="num">{int(m.siparis)}</td>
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
                            <td colSpan={10}>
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
