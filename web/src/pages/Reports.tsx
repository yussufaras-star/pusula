import { Fragment, useMemo, useState } from "react";

import { usePolling } from "../api";
import { Funnel } from "../components/Funnel";
import { StatTile } from "../components/StatTile";
import { SyncButton } from "../components/SyncButton";
import { SourceYield } from "../components/SourceYield";
import { RepCiroChange } from "../components/CiroTrend";
import { CiroLeadCard } from "../components/CiroLeadCard";
import { LeadFlow } from "../components/LeadFlow";
import { ago, int, num, pct, tlShort } from "../format";
import type { Me, ReportRow, SalesReport } from "../types";
import { Loader } from "../components/Loader";

type Preset = "bu_ay" | "gecen_ay" | "son_30" | "son_90";

const PRESETS: { key: Preset; label: string }[] = [
  { key: "bu_ay", label: "Bu ay" },
  { key: "gecen_ay", label: "Geçen ay" },
  { key: "son_30", label: "Son 30 gün" },
  { key: "son_90", label: "Son 90 gün" },
];

const AVG = "avg";

function iso(d: Date): string {
  return d.toISOString().slice(0, 10);
}

function istanbulToday(): Date {
  const s = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul" }).format(new Date());
  return new Date(`${s}T00:00:00Z`);
}

function range(p: Preset): [string, string] {
  const t = istanbulToday();
  const y = t.getUTCFullYear();
  const m = t.getUTCMonth();
  if (p === "bu_ay") return [iso(new Date(Date.UTC(y, m, 1))), iso(t)];
  if (p === "gecen_ay") return [iso(new Date(Date.UTC(y, m - 1, 1))), iso(new Date(Date.UTC(y, m, 0)))];
  const days = p === "son_30" ? 30 : 90;
  return [iso(new Date(t.getTime() - (days - 1) * 86400000)), iso(t)];
}

const dayLabel = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", timeZone: "UTC" });

export function ReportsPage({ me }: { me: Me }) {
  const [preset, setPreset] = useState<Preset>("bu_ay");
  const [start, end] = range(preset);
  const { data, error, loading, refresh, fetchedAt } = usePolling<SalesReport>(
    `/api/sales-report?start=${start}&end=${end}`,
    0,
  );
  const isAdmin = me.role === "admin";
  // Artınca alt kartlar (kaynak verimi, churn, Re-Co) yeniden yüklenir.
  const [reloadTick, setReloadTick] = useState(0);
  const reload = () => {
    refresh();
    setReloadTick((n) => n + 1);
  };
  const period = data
    ? `${dayLabel.format(new Date(`${data.start}T00:00:00Z`))} – ${dayLabel.format(new Date(`${data.end}T00:00:00Z`))}`
    : "";
  const [sideA, setSideA] = useState<string | null>(null);
  const [sideB, setSideB] = useState<string>(AVG);

  const pick = (id: string | null): [ReportRow | undefined, string] => {
    if (!data) return [undefined, ""];
    if (id === AVG) return [data.avg, "Ekip ortalaması"];
    const row = data.reps.find((r) => r.rep_id === id);
    return [row, row?.name ?? ""];
  };
  const defaultA = isAdmin ? [...(data?.reps ?? [])].sort((x, y) => y.ciro - x.ciro)[0]?.rep_id : me.rep_id;
  const [a, labelA] = pick(sideA ?? defaultA ?? AVG);
  const [b, labelB] = pick(isAdmin ? sideB : AVG);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Raporlar · müşteri edinme</h1>
          <div className="sub">
            {data ? `${period} · ${data.work_days} iş günü` : "…"}
            {loading ? " · yükleniyor…" : data?.data_as_of ? ` · veri ${ago(data.data_as_of, fetchedAt ?? new Date())}` : ""}
          </div>
        </div>
        <div className="controls">
          <div className="chips" role="group" aria-label="Dönem">
            {PRESETS.map((p) => (
              <button
                key={p.key}
                className={`chip${preset === p.key ? " on" : ""}`}
                onClick={() => setPreset(p.key)}
                aria-pressed={preset === p.key}
              >
                {p.label}
              </button>
            ))}
          </div>
          {isAdmin ? (
            <SyncButton onDone={reload} />
          ) : (
            <button className="btn" onClick={reload} disabled={loading}>
              Yenile
            </button>
          )}
        </div>
      </div>

      {error ? <div className="banner error">Rapor alınamadı: {error.message}</div> : null}
      {data && data.start > start ? (
        <div className="banner">
          Veri {dayLabel.format(new Date(`${data.data_start}T00:00:00Z`))} 2026'dan itibaren tam; dönem oradan başlatıldı.
        </div>
      ) : null}

      {!data || !a || !b ? (
        <Loader />
      ) : (
        <Fragment key={reloadTick}>
          <div className="tiles">
            <StatTile label="Ekip cirosu" value={tlShort(data.team.ciro)} expected={`${int(data.team.satis)} satış`} />
            <StatTile label="Ortalama satış" value={tlShort(data.team.ort_satis)} expected="satış başına ciro" />
            <StatTile
              label="Kişi başı ciro"
              value={tlShort(data.avg.ciro)}
              expected={`günde ${tlShort(data.avg.gunluk_ciro)}`}
            />
            <StatTile
              label="Ulaşılandan satış"
              value={pct(data.team.satis_orani)}
              expected={`${int(data.team.lead_pay)} ulaşılan lead`}
            />
          </div>

          <section className="card">
            <div className="card-head">
              <h2>Ciro ve gelen lead</h2>
              <span className="hint">ekip · haftalık edinme cirosu (Re-Co hariç) ve gelen lead, aynı zaman ekseninde</span>
            </div>
            <div className="card-body">
              <CiroLeadCard trend={data.ciro_trend} />
            </div>
          </section>

          {data.ciro_trend ? (
            <section className="card">
              <div className="card-head">
                <h2>{isAdmin ? "Temsilci ciro değişimi" : "Ciro değişimim"}</h2>
                <span className="hint">aynı güne kadar: bu hafta / geçen hafta, bu ay / geçen ay</span>
              </div>
              <div className="card-body">
                <RepCiroChange trend={data.ciro_trend} reps={data.reps} total={data.team.ciro} ranked={isAdmin} />
              </div>
            </section>
          ) : null}

          <section className="card">
            <div className="card-head">
              <h2>Satış hunisi</h2>
              {isAdmin ? (
                <div className="fn-pickers">
                  <SidePicker value={sideA ?? defaultA ?? AVG} onChange={setSideA} reps={data.reps} cls="a" />
                  <span className="muted">ile</span>
                  <SidePicker value={sideB} onChange={setSideB} reps={data.reps} cls="b" />
                </div>
              ) : (
                <span className="hint">sen ve ekip ortalaması</span>
              )}
            </div>
            <div className="card-body">
              <Funnel a={a} b={b} labelA={labelA} labelB={labelB} />
              <p className="muted fn-note">
                Dönemdeki faaliyetten kurulur. Satışların çoğu toplantısız (telefonda) kapandığı için satış, katılan
                toplantıya değil ulaşılan lead'e oranlanır.
              </p>
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>Lead dağıtımı ve kanallar</h2>
              <span className="hint">temsilci başına günlük lead · kanal kırılımı · önceki haftaya göre %</span>
            </div>
            <div className="card-body">
              <LeadFlow ranked={isAdmin} />
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>Kaynak verimi</h2>
              <span className="hint">{period} · dönemde atanan lead'ler: hangi kaynak satışa dönüyor</span>
            </div>
            <div className="card-body">
              <SourceYield start={data.start} end={data.end} reps={data.reps} isAdmin={isAdmin} />
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>{isAdmin ? "Ekip sıralaması ve metrikler" : "Metriklerim"}</h2>
              <span className="hint">
                {period} · {isAdmin ? "sütun başlığına tıkla: sırala" : "ekip ortalamasıyla"}
              </span>
            </div>
            <div className="card-body">
              <RankTable data={data} ranked={isAdmin} />
            </div>
          </section>
        </Fragment>
      )}
    </>
  );
}

function SidePicker({
  value,
  onChange,
  reps,
  cls,
}: {
  value: string;
  onChange: (v: string) => void;
  reps: ReportRow[];
  cls: string;
}) {
  return (
    <label className="fn-picker">
      <span className={`swatch ${cls}`} />
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value={AVG}>Ekip ortalaması</option>
        {reps.map((r) => (
          <option key={r.rep_id} value={r.rep_id}>
            {r.name}
          </option>
        ))}
      </select>
    </label>
  );
}

// --- sıralama tablosu ---------------------------------------------------------

interface Col {
  key: keyof ReportRow;
  label: string;
  fmt: (v: number | null) => string;
  title?: string;
  /** Küçük olan iyi (satış döngüsü). */
  low?: boolean;
}

// \u00ad: dar ekranda uzun başlık kelimesi tire ile bölünür.

/** 172 sn → "2:52"; sıkışık tabloda "2 dk 52 sn" yerine. */
const clockDuration = (sec: number | null | undefined): string => {
  if (sec === null || sec === undefined) return "—";
  const s = Math.round(sec);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

const COLS: Col[] = [
  // TL birimi başlıkta: 17 sütunlu tablo kartın içine sığsın.
  { key: "ciro", label: "Ciro (TL)", fmt: (v) => int(v === null ? null : Math.round(v)) },
  { key: "satis", label: "Satış", fmt: int },
  { key: "ort_satis", label: "Ort. satış (TL)", fmt: (v) => int(v === null ? null : Math.round(v)) },
  { key: "lead_payda", label: "Aranan lead", fmt: int },
  { key: "ulasma_orani", label: "Ulaşma", fmt: pct },
  { key: "randevu", label: "Toplantı", fmt: int },
  { key: "toplanti_donus", label: "Toplantı\u00adya dönüş", fmt: pct, title: "Toplantı / ulaşılan lead" },
  { key: "katilim_orani", label: "Katılım", fmt: pct },
  { key: "satis_orani", label: "Ulaşılan\u00addan satış", fmt: pct },
  { key: "gunluk_arama", label: "Günlük arama", fmt: num },
  { key: "sure_ort", label: "Ort. görüşme (dk:sn)", fmt: clockDuration, title: "Ortalama görüşme süresi, dakika:saniye" },
  { key: "whatsapp", label: "Whats\u00adApp", fmt: int },
  {
    key: "doluluk",
    label: "Doluluk",
    fmt: pct,
    title: "Geçmiş günlerde WhatsApp (Temmuz–Eylül) ve CRM işlemleri eksik; gerçek değer daha yüksek.",
  },
  { key: "dongu_gun", label: "Satış döngüsü (gün)", fmt: num, low: true, title: "Atanmadan satışa, medyan" },
  { key: "atanan", label: "Atanan lead", fmt: int },
];

const read = (row: ReportRow, key: keyof ReportRow): number | null => {
  const v = row[key];
  return typeof v === "number" ? v : null;
};

function RankTable({ data, ranked }: { data: SalesReport; ranked: boolean }) {
  const [sort, setSort] = useState<keyof ReportRow>("ciro");
  const col = COLS.find((c) => c.key === sort) ?? COLS[0];
  const rows = useMemo(
    () =>
      [...data.reps].sort((x, y) => {
        const a = read(x, sort);
        const b = read(y, sort);
        if (a === null) return 1;
        if (b === null) return -1;
        return col.low ? a - b : b - a;
      }),
    [data.reps, sort, col.low],
  );
  const best = new Map(
    COLS.map((c) => {
      const vals = data.reps.map((r) => read(r, c.key)).filter((v): v is number => v !== null);
      return [c.key, vals.length > 1 ? (c.low ? Math.min(...vals) : Math.max(...vals)) : null];
    }),
  );

  return (
    <div className="table-wrap">
      <table className="board rank">
        <thead>
          <tr>
            {ranked ? <th className="num">#</th> : null}
            <th>Temsilci</th>
            {COLS.map((c) => (
              <th key={c.key} className="num" title={c.title}>
                {ranked ? (
                  <button className={`sort-btn${sort === c.key ? " on" : ""}`} onClick={() => setSort(c.key)}>
                    {c.label}
                    {sort === c.key ? (c.low ? " ▲" : " ▼") : ""}
                  </button>
                ) : (
                  c.label
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.rep_id}>
              {ranked ? <td className="num rank-no">{i + 1}</td> : null}
              <td className="name">{r.name}</td>
              {COLS.map((c) => {
                const v = read(r, c.key);
                const top = ranked && v !== null && best.get(c.key) === v;
                return (
                  <td key={c.key} className={`num${top ? " best" : ""}${sort === c.key ? " sorted" : ""}`}>
                    {c.fmt(v)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            {ranked ? <td /> : null}
            <td className="name">Ekip ortalaması</td>
            {COLS.map((c) => (
              <td key={c.key} className="num">
                {c.fmt(read(data.avg, c.key))}
              </td>
            ))}
          </tr>
          {ranked ? (
            <tr>
              <td />
              <td className="name">Ekip toplamı</td>
              {COLS.map((c) => (
                <td key={c.key} className="num">
                  {c.fmt(read(data.team, c.key))}
                </td>
              ))}
            </tr>
          ) : null}
        </tfoot>
      </table>
    </div>
  );
}
