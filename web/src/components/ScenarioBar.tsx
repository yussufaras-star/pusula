import { int } from "../format";
import type { ScenarioTeam } from "../types";

// Mentorluk ve Re-Co primleri: senaryo kademeleri (team.adlar), ay seçici ve kısa yazımlar.

const monthFmt = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" });
const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", timeZone: "UTC" });
export const usd = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${int(v)} $`);
export const rate = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${String(v).replace(".", ",")} $`);
export const day = (iso: string | null | undefined) => (iso ? dayFmt.format(new Date(`${iso}T00:00:00Z`)) : "—");
export const monthName = (month: string) => monthFmt.format(new Date(`${month.slice(0, 7)}-01T00:00:00Z`));

export function thisMonth(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul" }).format(new Date()).slice(0, 7);
}

function shift(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1 + by, 1)).toISOString().slice(0, 7);
}

export function MonthPicker({ month, onChange }: { month: string; onChange: (m: string) => void }) {
  return (
    <div className="chips" role="group" aria-label="Ay">
      <button className="chip" onClick={() => onChange(shift(month, -1))} aria-label="Önceki ay">
        ‹
      </button>
      <button className={`chip${month === thisMonth() ? " on" : ""}`} onClick={() => onChange(thisMonth())}>
        {monthName(month)}
      </button>
      <button className="chip" onClick={() => onChange(shift(month, 1))} aria-label="Sonraki ay">
        ›
      </button>
    </div>
  );
}

/** Senaryo eşikleri, gerçekleşen ve ay sonu tahmini. fmt: adet ya da TL yazımı. */
export function ScenarioBar({ team, closed, fmt = int }: { team: ScenarioTeam; closed: boolean; fmt?: (v: number) => string }) {
  const h = team.hedef;
  if (!h) return null;
  const max = Math.max(h.iyi * 1.12, team.tahmin * 1.05);
  const x = (v: number) => `${Math.min(v / max, 1) * 100}%`;
  return (
    <div className="cm-bar mp-bar" title={`${fmt(team.toplam)}${closed ? "" : ` · ay sonu tahmini ${fmt(team.tahmin)}`}`}>
      <div className="cm-fill" style={{ width: x(team.toplam) }} />
      {(team.esikler ?? []).map((v, i) => ({ v, label: `${team.adlar[i + 1]} ${fmt(v)}` })).map((t) => (
        <div key={t.v} className="cm-tick" style={{ left: x(t.v) }}>
          <span>{t.label}</span>
        </div>
      ))}
      {!closed && team.tahmin > team.toplam ? <div className="cm-forecast" style={{ left: x(team.tahmin) }} /> : null}
    </div>
  );
}

/** Kademelerin tek satırı: "Çok kötü (69.000 altı) → 0,01 $ · Kötü 69.000 → 0,02 $ · Orta 90.000 → 0,03 $ · …". */
export function levelsText(team: ScenarioTeam, rates: number[], fmt: (v: number) => string, rateText: (v: number) => string): string {
  const e = team.esikler;
  if (!team.hedef || !e?.length) return "";
  const rest = e.map((v, i) => `${team.adlar[i + 1]} ${fmt(v)} → ${rateText(rates[i + 1])}`);
  return [`${team.adlar[0]} (${fmt(e[0])} altı) → ${rateText(rates[0])}`, ...rest].join(" · ");
}

/** Yön gösteren cümle: ay sonunda hangi senaryo, bir üstü için ne gerekiyor. unit: "ürün" / "TL". */
export function scenarioAdvice(team: ScenarioTeam, closed: boolean, unit: string, fmt: (v: number) => string): string {
  if (!team.hedef || team.kademe === null || team.tahmin_kademe === null) return "";
  if (closed) return `Ay kapandı: ${fmt(team.toplam)} ${unit} → ${team.adlar[team.kademe]} senaryo.`;
  const parts = [`Bu hızla ay sonu ~${fmt(team.tahmin)} ${unit} → ${team.adlar[team.tahmin_kademe]} senaryo.`];
  if (team.sonraki) {
    parts.push(
      `${team.sonraki.ad} için ${fmt(team.sonraki.kalan)} ${unit} kaldı` + (team.sonraki.gunluk_gereken ? `, günde ~${fmt(team.sonraki.gunluk_gereken)}.` : "."),
    );
  }
  return parts.join(" ");
}
