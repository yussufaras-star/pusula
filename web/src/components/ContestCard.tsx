import { Fragment, useEffect, useState } from "react";

import { usePolling } from "../api";
import { ContestAdmin } from "./ContestAdmin";
import { ShareButton } from "./ShareButton";
import { int, num } from "../format";
import type { ContestPayload, ContestTarget, ContestTeam } from "../types";

const monthFmt = new Intl.DateTimeFormat("tr-TR", {
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});
const dayFmt = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});
const shortDay = (iso: string) => dayFmt.format(new Date(`${iso}T00:00:00Z`));

const dayCount = (a: string, b: string) =>
  Math.round(
    (Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86_400_000,
  ) + 1;

/** Kartın büyük cümlesi: durumu tek bakışta heyecanla söyler. */
function headline(d: ContestPayload, teams: ContestTeam[]): string {
  const byKey = (k: string | null | undefined) =>
    teams.find((t) => t.key === k);
  const winner = byKey(d.kazanan);
  if (d.bitti && winner)
    return `👑 ${winner.ad} şampiyon! ${d.contest?.odul} onların.`;
  if (d.bitti) return "🤝 Düdük çaldı, berabere bitti!";
  const leader = byKey(d.lider);
  const chaser = byKey(d.takipci);
  if (!leader) {
    const [first, second] = [...teams].sort((x, y) => y.puan - x.puan);
    return teams.every((t) => t.puan === 0)
      ? "⚔️ Arena hazır. İlk satışı getiren öne geçer!"
      : `⚔️ Başa baş! ${int(first.puan)}–${int(second.puan)}. Sıradaki satış dengeyi bozar.`;
  }
  const gap = d.fark ?? 0;
  const lead = `${leader.ikon} ${leader.ad} ${int(gap)} satış önde.`;
  if (chaser && d.yetisme !== null && d.yetisme !== undefined) {
    return `${lead} ${chaser.ad} öne geçmek için iş günü başına ${num(d.yetisme)} fazla satış yapmalı.`;
  }
  return lead;
}

const tlFmt = new Intl.NumberFormat("tr-TR");

/** Ekip eşiği: ekip toplamı Orta'yı geçerse kazanan takıma bonus, İyi'yi geçerse iki katı. */
function TargetBar({ h, over }: { h: ContestTarget; over: boolean }) {
  const max = Math.max(h.iyi, h.ekip, over ? 0 : h.ekip_tahmin) * 1.08;
  const at = (v: number) => `${Math.min((v / max) * 100, 100)}%`;
  const [mid, high] = h.bonus_tl;
  const status = h.bonus
    ? `${over ? "Kazanan takıma" : "Şu an kazanan takıma"} kişi başı ${tlFmt.format(h.bonus)} TL`
    : `Orta eşiğe ${h.orta - h.ekip} satış kaldı`;
  return (
    <div className="ct-target">
      <div className="ct-target-head">
        <b>Ekip {h.ekip}</b>
        {!over ? (
          <span className="muted"> · ay sonu ~{Math.round(h.ekip_tahmin)}</span>
        ) : null}
        <span className="spacer" />
        <span>{status}</span>
      </div>
      <div
        className="ct-target-bar"
        role="img"
        aria-label={`Ekip ${h.ekip}, Orta ${h.orta}, İyi ${h.iyi}`}
      >
        <span className="ct-target-fill" style={{ width: at(h.ekip) }} />
        {!over ? (
          <span
            className="ct-target-proj"
            style={{ left: at(h.ekip_tahmin) }}
          />
        ) : null}
        <span className="ct-target-mark" style={{ left: at(h.orta) }} />
        <span className="ct-target-mark" style={{ left: at(h.iyi) }} />
      </div>
      <div className="ct-target-legend muted">
        Orta {h.orta} → kazanan takıma kişi başı {tlFmt.format(mid)} TL · İyi{" "}
        {h.iyi} → {tlFmt.format(high)} TL · yalnız kazanan takım alır
      </div>
    </div>
  );
}

/** Kümülatif yarış eğrisi: ay boyunca takımların puanı, kesikli çizgi ay sonu tahmini. */
function RaceChart({ d, teams }: { d: ContestPayload; teams: ContestTeam[] }) {
  const days = dayCount(d.ilk_gun!, d.son_gun!);
  const top = Math.max(
    1,
    ...teams.map((t) => Math.max(t.puan, d.bitti ? 0 : t.tahmin)),
  );
  const W = 600;
  const H = 130;
  const pad = { l: 26, r: 10, t: 10, b: 20 };
  const x = (i: number) =>
    pad.l + (i / Math.max(days - 1, 1)) * (W - pad.l - pad.r);
  const y = (v: number) => H - pad.b - (v / top) * (H - pad.t - pad.b);
  const ticks = [0, Math.round(top / 2), Math.round(top)].filter(
    (v, i, a) => a.indexOf(v) === i,
  );
  return (
    <svg
      className="ct-race"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Takımların ay boyunca kümülatif satışı"
    >
      {ticks.map((v) => (
        <g key={v}>
          <line
            x1={pad.l}
            x2={W - pad.r}
            y1={y(v)}
            y2={y(v)}
            className="ct-grid"
          />
          <text x={pad.l - 6} y={y(v) + 3} textAnchor="end" className="ct-axis">
            {v}
          </text>
        </g>
      ))}
      {[1, 8, 15, 22, days].map((dd) => (
        <text
          key={dd}
          x={x(dd - 1)}
          y={H - 4}
          textAnchor="middle"
          className="ct-axis"
        >
          {dd}
        </text>
      ))}
      {teams.map((t) => {
        const pts = t.seri.map((v, i) => `${x(i)},${y(v)}`);
        const last = t.seri.length - 1;
        return (
          <g key={t.key} className={`ct-line ct-team-${t.renk}`}>
            <polyline points={pts.join(" ")} fill="none" />
            {!d.bitti && last < days - 1 ? (
              <line
                x1={x(last)}
                y1={y(t.puan)}
                x2={x(days - 1)}
                y2={y(t.tahmin)}
                className="ct-proj"
              />
            ) : null}
            <circle cx={x(last)} cy={y(t.puan)} r={4.5} />
          </g>
        );
      })}
    </svg>
  );
}

function TeamPanel({ t, d }: { t: ContestTeam; d: ContestPayload }) {
  const leads = d.lider === t.key;
  const champ = d.kazanan === t.key;
  const best = Math.max(1, ...t.uyeler.map((m) => m.puan));
  return (
    <div
      className={`ct-team ct-team-${t.renk}${leads ? " ct-leads" : ""}${champ ? " ct-champ" : ""}`}
    >
      {leads ? <div className="ct-crown">{champ ? "🏆" : "👑"}</div> : null}
      <div className="ct-badge">{t.ikon}</div>
      <div className="ct-name">{t.ad}</div>
      {t.slogan ? <div className="ct-slogan">{t.slogan}</div> : null}
      <div className="ct-score" key={t.puan}>
        {int(t.puan)}
      </div>
      <div className="ct-sub">
        {t.bugun > 0 ? (
          <span className="ct-today">bugün +{int(t.bugun)} 🔥</span>
        ) : null}
        {!d.bitti ? (
          <span className="ct-proj-text">ay sonu ~{int(t.tahmin)}</span>
        ) : null}
      </div>
      <ul className="ct-members">
        {t.uyeler.map((m) => (
          <li key={m.rep_id}>
            <span className="ct-m-name">
              {m.ad}
              {d.mvp?.includes(m.ad) ? (
                <span title="Şu an en çok satış yapan"> ⭐</span>
              ) : null}
            </span>
            <span className="ct-m-bar">
              <span style={{ width: `${(m.puan / best) * 100}%` }} />
            </span>
            <span className="ct-m-n">
              {int(m.puan)}
              {m.bugun > 0 ? <small> +{int(m.bugun)}</small> : null}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Aylık satış yarışması. Ay tanımı yoksa temsilciye görünmez; yöneticiye "kur" çağrısı çıkar.
 *  Temsilci de yönetici de tüm takımları görür. day: paneldeki geçmiş gün; skor o güne kadar. */
export function ContestCard({
  isAdmin,
  syncTick = 0,
  day = null,
}: {
  isAdmin: boolean;
  syncTick?: number;
  day?: string | null;
}) {
  const path = day ? `/api/contest?day=${day}` : "/api/contest";
  const { data, refresh } = usePolling<ContestPayload>(
    path,
    day ? 0 : 5 * 60_000,
  );
  const [managing, setManaging] = useState(false);
  useEffect(() => {
    if (syncTick > 0) refresh();
  }, [syncTick, refresh]);

  const admin = managing ? (
    <ContestAdmin
      initialMonth={data?.month.slice(0, 7)}
      onClose={() => setManaging(false)}
      onSaved={refresh}
    />
  ) : null;

  // Veri gelene kadar yer tutucu: kart sonradan belirip sayfayı kaydırmasın.
  if (!data) return <div className="skeleton ct-skeleton" />;
  if (!data.contest || !data.takimlar || data.takimlar.length < 2) {
    if (!isAdmin || day) return null;
    return (
      <section className="card ct-none">
        <div className="card-head">
          <h2>🏆 Aylık satış yarışması</h2>
          <span className="hint">
            bu ay kurulu yarışma yok · temsilciler kartı görmüyor
          </span>
          <button className="btn primary" onClick={() => setManaging(true)}>
            Yarışma kur
          </button>
        </div>
        {admin}
      </section>
    );
  }
  const teams = data.takimlar;
  const total = teams.reduce((s, t) => s + t.puan, 0);
  const duel = teams.length === 2;
  const month = monthFmt.format(new Date(`${data.month}T00:00:00Z`));
  const title = `${data.contest.ad} · ${month}`;

  return (
    <section
      className={`card ct-card${data.bitti ? " ct-over" : ""}`}
      data-share="yarisma"
    >
      <div className="ct-glow" aria-hidden />
      <div className="ct-head">
        <div>
          <div className="ct-kicker">Satış arenası · {month}</div>
          <h2>{data.contest.ad}</h2>
          <div className="ct-rule">
            Premium · Plus · Premium-Kamp satış adedi · takım toplamı (yalnız
            Kamp sayılmaz)
          </div>
        </div>
        <div className="ct-chips">
          <span className="ct-prize">🏆 {data.contest.odul}</span>
          <span className="ct-clock">
            {data.bitti
              ? "Yarış bitti"
              : `⏳ ${int(Math.ceil(data.kalan_is_gunu ?? 0))} iş günü kaldı`}
          </span>
          {day ? (
            <span className="ct-clock">{shortDay(day)} gün sonu</span>
          ) : null}
          {isAdmin ? <ShareButton kart="yarisma" baslik={title} /> : null}
          {isAdmin ? (
            <button
              className="btn ct-manage"
              data-share-skip
              onClick={() => setManaging(true)}
            >
              Yarışmaları yönet
            </button>
          ) : null}
        </div>
      </div>

      {data.hedef ? <TargetBar h={data.hedef} over={!!data.bitti} /> : null}

      <div
        className={`ct-arena${duel ? "" : " ct-arena-n"}`}
        style={
          duel
            ? undefined
            : {
                gridTemplateColumns: `repeat(${Math.min(teams.length, 3)}, minmax(0, 1fr))`,
              }
        }
      >
        {teams.map((t, i) => (
          <Fragment key={t.key}>
            {duel && i === 1 ? <div className="ct-vs">VS</div> : null}
            <TeamPanel t={t} d={data} />
          </Fragment>
        ))}
      </div>

      <div
        className="ct-tug"
        role="img"
        aria-label={teams.map((t) => `${t.ad} ${t.puan}`).join(", ")}
      >
        {teams.map((t) => (
          <span
            key={t.key}
            className={`ct-tug-seg ct-team-${t.renk}`}
            style={{
              width: `${total ? (t.puan / total) * 100 : 100 / teams.length}%`,
            }}
          />
        ))}
        {duel ? <span className="ct-tug-mid" /> : null}
      </div>

      <div className="ct-headline">{headline(data, teams)}</div>

      <div className="ct-bottom">
        <div className="ct-race-wrap">
          <div className="ct-label">
            Yarış eğrisi
            {data.el_degisti ? (
              <span> · liderlik {int(data.el_degisti)} kez el değiştirdi</span>
            ) : null}
          </div>
          <RaceChart d={data} teams={teams} />
          <div className="ct-legend">
            {teams.map((t) => (
              <span key={t.key} className={`ct-team-${t.renk}`}>
                <i /> {t.ad}
              </span>
            ))}
            {!data.bitti ? (
              <span className="ct-legend-proj">- - ay sonu tahmini</span>
            ) : null}
          </div>
        </div>
        <div className="ct-feed">
          <div className="ct-label">Son satışlar</div>
          {data.akis?.length ? (
            <ul>
              {data.akis.map((f, i) => (
                <li key={i} className={`ct-team-${f.renk}`}>
                  <span className="ct-dot" />
                  <b>{f.ad}</b>
                  <span className="ct-feed-icon">{f.ikon}</span>
                  <span className="ct-feed-day">{shortDay(f.gun)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="ct-empty">İlk satış bekleniyor…</div>
          )}
          {data.mvp?.length && data.mvp_puan ? (
            <div className="ct-mvp">
              ⭐ {data.bitti ? "Ayın yıldızı" : "Şu an zirvede"}:{" "}
              <b>{data.mvp.join(", ")}</b> · {int(data.mvp_puan)} satış
            </div>
          ) : null}
        </div>
      </div>
      {admin}
    </section>
  );
}
