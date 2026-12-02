import { useState } from "react";

import { StatTile } from "../components/StatTile";
import { BalanceChart } from "./charts";
import { COMPANY_SHORT, companyColor, day, istanbulToday, money, short, signed, usd, when } from "./format";
import type { Overview } from "./types";
import { FxNote, Loading, PRESETS, presetRange, remember, scopeIds, store, useFin, type Preset, type TabProps } from "./ui";

type Span = Exclude<Preset, "ozel">;
const SPANS = PRESETS.filter((p): p is (typeof PRESETS)[number] & { key: Span } => p.key !== "ozel");

/** Genel bakış: bugünkü nakit ve uyarılar. Dönem seçimi yalnız nakit seyrini ve ona bağlı iki rakamı etkiler; seçici o kartta durur. */
export function OverviewTab({ scope, meta, tick }: TabProps) {
  const [span, setSpan] = useState<Span>(() => remember<Span>("genel.span", "6", ["3", "6", "12", "yil"]));
  const [start] = presetRange(span, istanbulToday());
  const spanDef = SPANS.find((p) => p.key === span) ?? SPANS[1];
  const { data, error } = useFin<Overview>(`/api/finance/overview?company=${scope}&start=${start}`, tick);
  if (!data) return <Loading error={error} />;
  const ids = scopeIds(scope, meta);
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

  const alerts: { tone: "critical" | "warning"; title: string; text: string; href?: string }[] = [];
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
    alerts.push({ tone: "warning", title: `${s.name} senkronize olmadı`, text: s.error, href: "#/finans/hesaplar" });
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

  return (
    <>
      <FxNote missing={data.missing_fx} />
      <div className="fin-hero">
        <section className="card fin-hero-main">
          <div className="label">{scope === "all" ? "Konsolide nakit" : `${COMPANY_SHORT[scope]} nakit`} · bugün</div>
          <div className="fin-hero-value">{usd(data.cash_usd)}</div>
          <div className="muted">
            {spanDef.since.charAt(0).toUpperCase() + spanDef.since.slice(1)} {signed(data.change_usd)} · aktif hesapların güncel bakiyesi, son kurla
          </div>
        </section>
        <div className="fin-cards">
          {data.companies.map((c) => (
            <section key={c.id} className="card fin-co" style={{ borderTopColor: companyColor(c.id), ["--fin-co" as string]: companyColor(c.id) }}>
              <div className="label">{c.name}</div>
              <div className="fin-co-value">{usd(c.cash_usd)}</div>
              <div className="muted">
                {c.currency !== "USD" ? `${money(c.cash_local, c.currency)} · ` : ""}
                {c.accounts} hesap
              </div>
            </section>
          ))}
        </div>
      </div>

      <div className="tiles fin-tiles">
        <StatTile label={`Net akış · ${span === "yil" ? "bu yıl" : `son ${spanDef.label}`}`} value={short(data.net_flow_usd)} expected="transferler hariç" tone={data.net_flow_usd >= 0 ? "good" : "critical"} badge={data.net_flow_usd >= 0 ? "pozitif" : "negatif"} />
        <StatTile
          label="13 haftada en düşük kasa"
          value={data.lowest ? short(data.lowest.close) : "—"}
          expected={data.lowest ? `${day(data.lowest.week)} haftası` : "veri yetersiz"}
          tone={data.lowest && data.lowest.close < 0 ? "critical" : "neutral"}
          badge={data.lowest && data.lowest.close < 0 ? "açık var" : undefined}
        />
        <StatTile label="Aksiyon bekleyen karar" value={data.open_actions} expected="durum: aksiyon" />
        <StatTile label="Senkron sorunu" value={a.sync_errors.length + a.stale.length} expected="hata veya eski veri" tone={a.sync_errors.length ? "warning" : "neutral"} badge={a.sync_errors.length ? "bak" : undefined} />
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-head">
            <h2>Nakit seyri</h2>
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
            <span className="hint fin-head-note">haftalık, USD · o günün kuruyla</span>
          </div>
          <div className="card-body">
            <BalanceChart history={data.history} ids={ids} />
          </div>
        </section>
        <section className="card">
          <div className="card-head">
            <h2>Uyarılar</h2>
            <span className="hint">{alerts.length ? `${alerts.length} madde` : "yok"}</span>
          </div>
          <div className="card-body">
            {alerts.length ? (
              <ul className="alerts">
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
          </div>
        </section>
      </div>
    </>
  );
}
