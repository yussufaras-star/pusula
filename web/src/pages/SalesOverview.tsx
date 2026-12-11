import { useState } from "react";

import { usePolling } from "../api";
import { Change } from "../components/CiroTrend";
import { CiroLeadChart, type CiroPick } from "../components/CiroLeadChart";
import { Loader } from "../components/Loader";
import { SyncButton } from "../components/SyncButton";
import { YoyChart } from "../components/YoyChart";
import { ago, int, num, pct, tl, tlShort } from "../format";
import type { OverviewSpan, SalesOverview, SalesYoy } from "../types";

const SPANS: { key: OverviewSpan; label: string; since: string }[] = [
  { key: "3", label: "3 ay", since: "son 3 ay" },
  { key: "6", label: "6 ay", since: "son 6 ay" },
  { key: "12", label: "12 ay", since: "son 12 ay" },
  { key: "yil", label: "Bu yıl", since: "bu yıl" },
];

const SCOPES: { key: CiroPick; label: string }[] = [
  { key: "ciro", label: "Konsolide" },
  { key: "edinme", label: "Edinme" },
  { key: "elde", label: "Elde tutma" },
];

const shortMonth = new Intl.DateTimeFormat("tr-TR", { month: "short", timeZone: "UTC" });
const churnSpan = (o: { bas: string | null; bit: string | null } | undefined) => {
  if (!o?.bas || !o.bit) return "ölçülen aylar";
  const f = (iso: string) => shortMonth.format(new Date(`${iso}T00:00:00Z`));
  return o.bas === o.bit ? f(o.bas) : `${f(o.bas)}–${f(o.bit)}`;
};

const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", timeZone: "UTC" });
const d = (iso: string) => dayFmt.format(new Date(`${iso}T00:00:00Z`));

// Seçimler tarayıcıda hatırlanır (yalnız kolaylık).
function remember<T extends string>(key: string, fallback: T, allowed: readonly T[]): T {
  try {
    const v = window.localStorage.getItem(key) as T | null;
    return v && allowed.includes(v) ? v : fallback;
  } catch {
    return fallback;
  }
}

function store(key: string, v: string) {
  try {
    window.localStorage.setItem(key, v);
  } catch {
    /* gizli pencere vb. */
  }
}

/** Satış genel bakışı: edinme + elde tutma cirosu, gelen lead, churn ve uyarılar tek panoda. */
export function SalesOverviewPage() {
  const [span, setSpan] = useState<OverviewSpan>(() => remember("pusula.satis.span", "6", ["3", "6", "12", "yil"] as const));
  const [scope, setScope] = useState<CiroPick>(() => remember("pusula.satis.kapsam", "ciro", ["ciro", "edinme", "elde"] as const));
  const { data, error, loading, refresh, fetchedAt } = usePolling<SalesOverview & { data_as_of?: string }>(
    `/api/sales-overview?span=${span}`,
    0,
  );
  const [yoy, setYoy] = useState(() => remember("pusula.satis.yoy", "0", ["0", "1"] as const) === "1");
  const yoyData = usePolling<SalesYoy>(yoy ? "/api/sales-yoy" : null, 0);
  const spanDef = SPANS.find((s) => s.key === span) ?? SPANS[1];

  return (
    <>
      <div className="page-head">
        <div>
          <span className="fin-eyebrow">Satış · günlük</span>
          <h1>Genel bakış</h1>
          <div className="sub">
            Edinme ve elde tutma tek yerde: ciro, gelen lead, churn ve uyarılar
            {loading ? " · yükleniyor…" : data?.data_as_of ? ` · veri ${ago(data.data_as_of, fetchedAt ?? new Date())}` : ""}
          </div>
        </div>
        <div className="controls">
          <div className="seg" role="tablist" aria-label="Kapsam">
            {SCOPES.map((s) => (
              <button
                key={s.key}
                role="tab"
                aria-selected={scope === s.key}
                onClick={() => {
                  setScope(s.key);
                  store("pusula.satis.kapsam", s.key);
                }}
              >
                {s.label}
              </button>
            ))}
          </div>
          <SyncButton onDone={refresh} />
        </div>
      </div>

      {error ? <div className="banner error">Genel bakış alınamadı: {error.message}</div> : null}
      {!data ? (
        <Loader />
      ) : !data.available ? (
        <div className="empty">Lead oluşma zamanları ilk saatlik güncellemeyle gelecek.</div>
      ) : (
        <Body
          data={data}
          scope={scope}
          span={span}
          spanDef={spanDef}
          onSpan={(s) => {
            setSpan(s);
            store("pusula.satis.span", s);
          }}
          yoy={yoy ? (yoyData.data ?? (yoyData.error ? "error" : "loading")) : null}
          onYoy={(on) => {
            setYoy(on);
            store("pusula.satis.yoy", on ? "1" : "0");
          }}
        />
      )}
    </>
  );
}

function Body({
  data,
  scope,
  span,
  spanDef,
  onSpan,
  yoy,
  onYoy,
}: {
  data: SalesOverview;
  scope: CiroPick;
  span: OverviewSpan;
  spanDef: (typeof SPANS)[number];
  onSpan: (s: OverviewSpan) => void;
  yoy: SalesYoy | "loading" | "error" | null;
  onYoy: (on: boolean) => void;
}) {
  const m = data.bu_ay;
  const hero =
    scope === "edinme"
      ? { label: "Edinme cirosu", v: m.edinme.ciro, prev: m.edinme.onceki_ciro, ch: m.edinme.degisim }
      : scope === "elde"
        ? { label: "Elde tutma cirosu (Re-Co)", v: m.elde.ciro, prev: m.elde.onceki_ciro, ch: m.elde.degisim }
        : { label: "Toplam ciro · edinme + elde tutma", v: m.ciro, prev: m.onceki_ciro, ch: m.degisim };
  const up = (hero.ch ?? 0) >= 0;
  const t = data.toplam;
  const e = data.elde;
  const alerts = scope === "ciro" ? data.uyarilar : data.uyarilar.filter((a) => a.kisim === scope);
  const spanCiro = scope === "edinme" ? t.edinme : scope === "elde" ? t.elde : t.ciro;

  return (
    <div className="gn-top">
      <section className="card gn-hero">
        <div className="gn-hero-head">
          <div>
            <div className="gn-label">{hero.label} · bu ay, bugüne kadar</div>
            <div className="gn-value">
              {tl(hero.v)}
              {hero.ch !== null ? (
                <span className={`gn-chip ${up ? "up" : "down"}`}>
                  {up ? "↑" : "↓"} %{num(Math.abs(hero.ch))}
                </span>
              ) : null}
            </div>
            <div className="gn-sub">
              <b>{tl(hero.prev)}</b> geçen ay aynı güne kadar ({d(m.onceki_bas)} – {d(m.onceki_bit)})
            </div>
          </div>
          <div className="so-chart-controls">
            {yoy === null ? (
              <div className="seg small" role="tablist" aria-label="Dönem">
                {SPANS.map((s) => (
                  <button key={s.key} role="tab" aria-selected={span === s.key} onClick={() => onSpan(s.key)}>
                    {s.label}
                  </button>
                ))}
              </div>
            ) : null}
            <button className={`chip${yoy !== null ? " on" : ""}`} aria-pressed={yoy !== null} onClick={() => onYoy(yoy === null)}>
              Geçen yılla
            </button>
          </div>
        </div>
        {yoy === "loading" ? (
          <Loader />
        ) : yoy === "error" ? (
          <div className="banner error">Geçen yılla kıyas alınamadı.</div>
        ) : yoy ? (
          <YoyChart data={yoy} pick={scope} />
        ) : (
          <>
            <CiroLeadChart weeks={data.seri} pick={scope} showLead={scope !== "elde"} className="bleed" />
            <div className="gn-strip four">
              <div>
                <span>Ciro · {spanDef.since}</span>
                <b>{tlShort(spanCiro)}</b>
                {scope === "ciro" ? (
                  <small>
                    edinme {tlShort(t.edinme)} · elde {tlShort(t.elde)}
                  </small>
                ) : null}
              </div>
              {scope === "elde" ? (
                <div>
                  <span>Yenileme · {spanDef.since}</span>
                  <b>{int(t.yenileme)}</b>
                  <small>Re-Co satışı</small>
                </div>
              ) : (
                <div>
                  <span>Gelen lead · {spanDef.since}</span>
                  <b>{int(t.lead)}</b>
                  <small>lead başı edinme {tl(t.lead_basi_ciro)}</small>
                </div>
              )}
              <div title="Elde tutma raporlarıyla aynı: büyük rakam müşteri adedi, yüzde vadesi dolanın payı">
                <span>Yenilemeyen · {churnSpan(e.olcum)}</span>
                <b>
                  {e.kaybedildi === undefined ? "—" : int(e.kaybedildi)}
                  <small> / {int(e.vadesi_dolan)} · {pct(e.churn)}</small>
                </b>
                <small>
                  {int(e.ucretsiz)} ücretsizde satışa devam · {int(e.tamamen)} tamamen gitti
                </small>
              </div>
              <div>
                <span>Vadesi {e.yaklasan_gun ?? 60} günde dolacak</span>
                <b>{e.yaklasan === undefined ? "—" : int(e.yaklasan)}</b>
                <small>henüz yenilemeyen abonelik</small>
              </div>
            </div>
          </>
        )}
      </section>

      <aside className="card gn-side">
        <div className="gn-side-head">
          <h2>Kısımlar</h2>
          <span className="muted">bu ay</span>
        </div>
        <ul className="gn-cos so-parts">
          <li style={{ ["--fin-co" as string]: "var(--series-1)" }}>
            <div>
              <div className="gn-co-name">
                <a href="#/raporlar">Müşteri edinme</a>
              </div>
              <div className="muted">
                {int(m.edinme.satis)} satış · {int(m.edinme.lead)} lead <Change v={m.edinme.degisim_lead} muted />
              </div>
            </div>
            <div className="so-val">
              <b>{tlShort(m.edinme.ciro)}</b>
              <Change v={m.edinme.degisim} />
            </div>
          </li>
          <li style={{ ["--fin-co" as string]: "var(--good)" }}>
            <div>
              <div className="gn-co-name">
                <a href="#/elde-tutma">Müşteriyi elde tutma</a>
              </div>
              <div className="muted">{int(m.elde.yenileme)} yenileme (Re-Co)</div>
            </div>
            <div className="so-val">
              <b>{tlShort(m.elde.ciro)}</b>
              <Change v={m.elde.degisim} />
            </div>
          </li>
        </ul>
        <div className="muted gn-cos-note">Değişim: geçen ayın aynı gününe kadar.</div>
        <div className="gn-side-head gn-side-sep">
          <h2>Uyarılar</h2>
          <span className="muted">{alerts.length ? `${alerts.length} madde` : "yok"}</span>
        </div>
        {alerts.length ? (
          <ul className="alerts gn-alerts">
            {alerts.map((a, i) => (
              <li key={i} className={a.ton}>
                <span className="ico" aria-hidden>
                  {a.ton === "critical" ? "!" : "•"}
                </span>
                <div>
                  <div className="a-title">{a.baslik}</div>
                  <div className="a-text">
                    {a.metin}
                    {a.tutar ? ` Tutar ${tlShort(a.tutar)}.` : ""} {a.href ? <a href={a.href}>Git</a> : null}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <div className="empty">Açık uyarı yok.</div>
        )}
      </aside>
    </div>
  );
}
