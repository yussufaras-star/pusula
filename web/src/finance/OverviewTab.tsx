import { useState, type ReactNode } from "react";

import { CashArea } from "./charts";
import { COMPANY_SHORT, companyColor, day, istanbulToday, money, short, signed, usd, when } from "./format";
import type { Overview } from "./types";
import { FxNote, Loading, PRESETS, presetRange, remember, store, useFin, type Preset, type TabProps } from "./ui";

type Span = Exclude<Preset, "ozel">;
const SPANS = PRESETS.filter((p): p is (typeof PRESETS)[number] & { key: Span } => p.key !== "ozel");

/** Genel bakış: büyük nakit rakamı ve seyri, yanda şirketler ve uyarılar; altına gelir tablosu (children) gelir.
 * Dönem seçimi yalnız nakit seyrini ve ona bağlı rakamları etkiler; seçici o kartta durur. */
export function OverviewTab({ scope, tick, children }: TabProps & { children?: ReactNode }) {
  const [span, setSpan] = useState<Span>(() => remember<Span>("genel.span", "6", ["3", "6", "12", "yil"]));
  const [start] = presetRange(span, istanbulToday());
  const spanDef = SPANS.find((p) => p.key === span) ?? SPANS[1];
  const { data, error } = useFin<Overview>(`/api/finance/overview?company=${scope}&start=${start}`, tick);
  if (!data) return <Loading error={error} />;
  const a = data.alerts;
  const noAccounts = data.companies.every((c) => c.accounts === 0);

  if (noAccounts) {
    return (
      <section className="card">
        <div className="card-body empty">
          Henüz hesap yok. <a href="#/finans/hesaplar">Hesaplar</a> sekmesinden banka ve fintech hesaplarını ekle.
        </div>
      </section>
    );
  }

  const alerts: {
    tone: "critical" | "warning";
    title: string;
    text: string;
    href?: string;
  }[] = [];
  if (a.cash_gap) {
    alerts.push({
      tone: "critical",
      title: "Nakit açığı riski",
      text: `Projeksiyona göre ${day(a.cash_gap.week)} haftasında kasa ${usd(a.cash_gap.close)} seviyesine iniyor.`,
      href: "#/finans/projeksiyon",
    });
  }
  if (a.overdue.count) {
    alerts.push({
      tone: "warning",
      title: `${a.overdue.count} planlı kalemin vadesi geçti`,
      text: `Toplam ${usd(a.overdue.usd)}. Ödendiyse kapat, ertelendiyse vadeyi güncelle.`,
      href: "#/finans/projeksiyon",
    });
  }
  for (const s of a.sync_errors) {
    alerts.push({
      tone: "warning",
      title: `${s.name} senkronize olmadı`,
      text: s.error,
      href: "#/finans/hesaplar",
    });
  }
  if (a.stale.length) {
    alerts.push({
      tone: "warning",
      title: "Güncel olmayan bakiyeler",
      text: a.stale.map((s) => `${s.name} (${s.as_of ? `son: ${s.as_of.length === 10 ? day(s.as_of) : when(s.as_of)}` : "hiç güncellenmedi"})`).join(", "),
      href: "#/finans/hesaplar",
    });
  }
  for (const w of a.warnings) {
    alerts.push({ tone: "warning", title: w.name, text: w.warning });
  }

  const prev = data.cash_usd - data.change_usd;
  const pct = prev > 0 ? Math.round((data.change_usd / prev) * 1000) / 10 : null;
  const up = data.change_usd >= 0;

  return (
    <>
      <FxNote missing={data.missing_fx} />
      <div className="gn-top">
        <section className="card gn-hero">
          <div className="gn-hero-head">
            <div>
              <div className="gn-label">{scope === "all" ? "Toplam nakit · tüm hesaplar" : `${COMPANY_SHORT[scope]} nakit`} · kart borcu düşülmüş · bugün</div>
              <div className="gn-value">
                {usd(data.cash_usd)}
                {pct !== null ? (
                  <span className={`gn-chip ${up ? "up" : "down"}`}>
                    {up ? "↑" : "↓"} %{Math.abs(pct).toLocaleString("tr-TR")}
                  </span>
                ) : null}
              </div>
              <div className="gn-sub">
                <b>{signed(data.change_usd)}</b> {spanDef.since} · aktif hesapların güncel bakiyesi, son kurla
              </div>
            </div>
            <div className="seg small" role="tablist" aria-label="Dönem">
              {SPANS.map((p) => (
                <button
                  key={p.key}
                  role="tab"
                  aria-selected={span === p.key}
                  onClick={() => {
                    setSpan(p.key);
                    store("genel.span", p.key);
                  }}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          <CashArea history={data.history} pick={scope === "all" ? "total" : scope} />
          <div className="gn-strip">
            <div>
              <span>Net akış · {span === "yil" ? "bu yıl" : `son ${spanDef.label}`}</span>
              <b className={data.net_flow_usd >= 0 ? "fin-pos" : "fin-neg"}>{signed(data.net_flow_usd)}</b>
            </div>
            <div>
              <span>13 haftada en düşük kasa</span>
              <b className={data.lowest && data.lowest.close < 0 ? "fin-neg" : ""}>
                {data.lowest ? short(data.lowest.close) : "—"}
                {data.lowest ? <small> · {day(data.lowest.week)} haftası</small> : null}
              </b>
            </div>
            <div>
              <span>Aksiyon bekleyen karar</span>
              <b>{data.open_actions}</b>
            </div>
          </div>
        </section>

        <aside className="card gn-side">
          <div className="gn-side-head">
            <h2>Şirketler</h2>
            <a href="#/finans/hesaplar">Hesaplar</a>
          </div>
          <ul className="gn-cos">
            {data.companies.map((c) => (
              <li key={c.id} style={{ ["--fin-co" as string]: companyColor(c.id) }}>
                <div>
                  <div className="gn-co-name">{c.name}</div>
                  <div className="muted">
                    {c.currency !== "USD" ? `${money(c.cash_local, c.currency)} · ` : ""}
                    {c.accounts} hesap
                  </div>
                </div>
                <b>{usd(c.cash_usd)}</b>
              </li>
            ))}
          </ul>
          <div className="gn-side-head gn-side-sep">
            <h2>Uyarılar</h2>
            <span className="muted">{alerts.length ? `${alerts.length} madde` : "yok"}</span>
          </div>
          {alerts.length ? (
            <ul className="alerts gn-alerts">
              {alerts.map((al, i) => (
                <li key={i} className={al.tone}>
                  <span className="ico" aria-hidden>
                    {al.tone === "critical" ? "!" : "•"}
                  </span>
                  <div>
                    <div className="a-title">{al.title}</div>
                    <div className="a-text">
                      {al.text} {al.href ? <a href={al.href}>Git</a> : null}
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
      {children}
    </>
  );
}
