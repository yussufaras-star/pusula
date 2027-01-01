import { useState } from "react";
import { toPng } from "html-to-image";

import { api, usePolling } from "../api";
import { day, ScenarioBar, usd } from "../components/ScenarioBar";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { int, num, type Tone } from "../format";
import type { MentorLivePayload, MentorLiveRow } from "../types";

const DATA_NOTE =
  "Kapanmış günler Rexven veritabanından her sabah 09:00'da gelir; bugünün ürünü mesai saatlerinde saat başı yenilenir. Pusula'ya " +
  "yalnız toplamlar yazılır (mentor başına ve Rexven geneli); mağaza ve sipariş ayrıntısı yönetici bilgisayarındaki yerel raporda kalır. " +
  "Her ürün o gün mağaza kimdeyse ona sayılır (Zoho Stores).";

const clockFmt = new Intl.DateTimeFormat("tr-TR", { hour: "2-digit", minute: "2-digit" });
const clockOf = (iso: string) => clockFmt.format(new Date(iso));

const signed = (v: number | null) => (v === null ? "—" : `%${v > 0 ? "+" : ""}${num(v)}`);
const toneOf = (v: number | null): Tone => (v === null ? "neutral" : v > 0 ? "good" : v < 0 ? "critical" : "neutral");

/** Bugünün görüntüsü son 90 dakikada alındıysa canlı sayılır. */
const fresh = (iso: string | undefined) => !!iso && Date.now() - new Date(iso).getTime() < 90 * 60_000;

/** Canlı panelin görüntüsü ([data-mentor-share]: kutular, senaryo, mentor kartları) mentor grubunun Cliq kanalına.
 *  Görsel sabit genişlikte çekilir (telefondan gönderilse de Cliq'te okunur kalsın). */
function CliqButton() {
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  const [error, setError] = useState("");

  async function send() {
    const panel = document.querySelector<HTMLElement>("[data-mentor-share]");
    if (!panel || !window.confirm("Canlı panelin görüntüsü mentor grubuna Cliq'ten gönderilsin mi?")) return;
    setState("busy");
    setError("");
    try {
      const options = { backgroundColor: getComputedStyle(document.body).backgroundColor, pixelRatio: 2 };
      panel.classList.add("ml-share");
      await new Promise((r) => requestAnimationFrame(() => r(null)));
      let png: string;
      try {
        png = await toPng(panel, options);
        // Base64 ~4/3 büyür; sunucu sınırı 3 MB.
        if (png.length > 3.9e6) png = await toPng(panel, { ...options, pixelRatio: 1 });
      } finally {
        panel.classList.remove("ml-share");
      }
      await api("/api/mentor-canli/cliq", { method: "POST", body: JSON.stringify({ png }) });
      setState("done");
      window.setTimeout(() => setState("idle"), 4000);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setState("error");
    }
  }

  return (
    <button className="btn share-btn" disabled={state === "busy"} title={state === "error" ? error : "Canlı panelin görüntüsünü mentor grubunun Cliq kanalına gönder"} onClick={send}>
      {state === "busy" ? "Hazırlanıyor…" : state === "done" ? "Cliq'e gönderildi ✓" : state === "error" ? "Gönderilemedi — tekrar dene" : "Cliq'e gönder"}
    </button>
  );
}

function MentorCard({ m, riser, showPrim }: { m: MentorLiveRow; riser: boolean; showPrim: boolean }) {
  const today = m.bugun ?? null;
  const vsYesterday = today !== null && m.dun_ayni ? Math.round(((today - m.dun_ayni) / m.dun_ayni) * 1000) / 10 : null;
  return (
    <div className={`card ml-card${riser ? " riser" : ""}`}>
      <div className="ml-card-head">
        <span className="name">{m.name}</span>
        {riser ? <span className="ml-riser">Haftanın yükseleni</span> : null}
      </div>
      <div className="ml-big">
        {int(m.urun_canli)}
        <small>{m.urun_canli !== m.urun ? "ürün bu ay · bugün dahil" : "ürün bu ay"}</small>
      </div>
      {today !== null ? (
        <div className="ml-today">
          +{int(today)} bugün
          {vsYesterday !== null ? <span className={`ml-delta ${toneOf(vsYesterday)}`}>dün bu saate göre {signed(vsYesterday)}</span> : null}
        </div>
      ) : null}
      <Sparkline values={m.egri} label={`${m.name}: son ${m.egri.length} gün`} />
      <dl className="ml-facts">
        <div>
          <dt>Dün</dt>
          <dd>{int(m.dun)}</dd>
        </div>
        <div>
          <dt>Son 7 gün</dt>
          <dd>
            {int(m.son7)} <span className={`ml-delta ${toneOf(m.degisim7)}`}>{signed(m.degisim7)}</span>
          </dd>
        </div>
        <div>
          <dt>Geçen aya göre</dt>
          <dd className={`ml-delta ${toneOf(m.gecen_ay_degisim)}`}>{signed(m.gecen_ay_degisim)}</dd>
        </div>
        <div>
          <dt>{showPrim ? "Tahmini prim" : "Ay sonu tahmini"}</dt>
          <dd>{showPrim ? usd(m.tahmin_prim) : `${int(m.tahmin_urun)} ürün`}</dd>
        </div>
      </dl>
    </div>
  );
}

/** Mentorluk · Canlı: bugün şu ana kadar, bir üst senaryoya kalan, mentorların gidişatı; Cliq'e gönder. */
export function MentorLivePage() {
  const { data, error } = usePolling<MentorLivePayload>("/api/mentor-canli", 5 * 60_000);
  const t = data?.team;
  const c = data?.canli;
  const b = data?.bugun;
  const y = data?.dun_ayni;
  const live = fresh(b?.asof);
  const vsYesterday = b && y && y.rexven ? Math.round(((b.rexven - y.rexven) / y.rexven) * 1000) / 10 : null;
  const showPrim = !!t?.hedef;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>
            Mentor canlı {live ? <span className="ml-pulse" title="Son saatin verisi" aria-label="canlı" /> : null}
          </h1>
          <div className="sub">
            {b ? `Bugün ${clockOf(b.asof)}'e kadar · saat başı yenilenir` : "Bugünün verisi henüz yok · yerel iş mesai saatlerinde saat başı yazar"}
            {data?.veri_sonu ? ` · kapanmış günler ${day(data.veri_sonu)} sonuna kadar` : ""}
          </div>
        </div>
        <CliqButton />
      </div>
      {error ? <div className="banner error">Veri alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && t && c ? (
        <>
          <div data-mentor-share className="ml-share-area">
          <div className="ml-share-title">
            Mentor canlı · {b ? `bugün ${clockOf(b.asof)}'e kadar` : `${day(data.veri_sonu)} sonuna kadar`}
          </div>
          <div className="tiles four">
            <StatTile
              label="Bugün şu ana kadar"
              value={b ? int(b.rexven) : "—"}
              unit="ürün"
              expected={b ? (y ? `dün bu saatte ${int(y.rexven)}` : `${clockOf(b.asof)} itibarıyla`) : "saat başı gelir"}
              tone={toneOf(vsYesterday)}
              badge={vsYesterday !== null ? signed(vsYesterday) : undefined}
            />
            <StatTile
              label="Rexven bu ay"
              value={int(c.toplam)}
              unit="ürün"
              expected={data.gecen_ay ? `geçen ay aynı güne kadar ${int(data.gecen_ay.rexven)}` : c.bugun_dahil ? "bugün dahil" : "kapanmış günler"}
              tone={toneOf(data.gecen_ay?.degisim ?? null)}
              badge={data.gecen_ay?.degisim != null ? signed(data.gecen_ay.degisim) : undefined}
            />
            {c.kalan !== null ? (
              <StatTile
                label={`${c.hedef_ad} senaryoya kalan`}
                value={int(c.kalan)}
                unit="ürün"
                expected={c.gunluk_gereken !== null ? `günde ${int(c.gunluk_gereken)} gerekiyor · son 7 gün ort. ${int(c.hiz7)}` : ""}
                tone={c.yetisir === null ? "neutral" : c.yetisir ? "good" : "warning"}
                badge={c.yetisir === null ? undefined : c.yetisir ? "hız yetiyor" : "hız yetmiyor"}
              />
            ) : (
              <StatTile label="Günlük hız" value={int(c.hiz7)} unit="ürün" expected={t.hedef ? "en üst senaryodasınız" : "son 7 günün ortalaması"} />
            )}
            <StatTile
              label="Ay sonu tahmini"
              value={int(t.tahmin)}
              unit="ürün"
              expected={t.tahmin_kademe !== null ? `${t.adlar[t.tahmin_kademe]} senaryo` : "senaryo Ocak 2027'de başlıyor"}
            />
          </div>

          {t.hedef ? (
            <section className="card mp-board">
              <div className="card-head">
                <h2>Senaryo</h2>
                <span className="hint">bugün dahil {int(c.toplam)} ürün · ay sonu tahmini {int(t.tahmin)}</span>
              </div>
              <div className="card-body">
                <ScenarioBar team={{ ...t, toplam: c.toplam }} closed={data.kapandi} />
              </div>
            </section>
          ) : null}

          <section className="card">
            <div className="card-head">
              <h2>Mentorlar</h2>
              <span className="hint">eğri: son {data.mentors[0]?.egri.length ?? 0} kapanmış gün · yüzdelerde yeşil artış, kırmızı düşüş</span>
            </div>
            <div className="card-body">
              {!data.available ? (
                <div className="empty">
                  Bu ayın ürün verisi henüz yok. Bugünün ürünü mesai saatlerinde saat başı, kapanmış günler her sabah 09:00'da gelir.
                </div>
              ) : (
                <div className="ml-grid">
                  {data.mentors.map((m) => (
                    <MentorCard key={m.rep_id} m={m} riser={m.name === data.yukselen} showPrim={showPrim} />
                  ))}
                </div>
              )}
            </div>
          </section>
          </div>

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
                          <th key={m.rep_id} className="num wrap">
                            {m.name}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {b && c.bugun_dahil ? (
                        <tr>
                          <td>Bugün · {clockOf(b.asof)}</td>
                          <td className="num cm-prim">{int(b.rexven)}</td>
                          {data.mentors.map((m) => (
                            <td key={m.rep_id} className="num">
                              {int(b.mentorlar[m.name] ?? 0)}
                            </td>
                          ))}
                        </tr>
                      ) : null}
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
                <p className="muted fn-note">
                  {DATA_NOTE} Her mentora sabah özeti (dünün ürünü, prim tahmini, müşterilerinin churn'ü) Cliq'ten kendiliğinden gider;
                  gruba bu panelin görüntüsü yalnız Cliq'e gönder düğmesiyle.
                </p>
              </div>
            </section>
          ) : null}
        </>
      ) : null}
    </>
  );
}
