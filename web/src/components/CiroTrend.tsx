import { int, num, tlShort } from "../format";
import type { CiroTrend as Trend, ReportRow, ToDate } from "../types";

const dayFmt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "short", timeZone: "UTC" });
const d = (iso: string) => dayFmt.format(new Date(`${iso}T00:00:00Z`));

/** % değişim rozeti: artış yeşil ▲, düşüş kırmızı ▼. */
export function Change({ v, muted }: { v: number | null | undefined; muted?: boolean }) {
  if (v === null || v === undefined) return <span className="muted">—</span>;
  const tone = v > 0 ? "good" : v < 0 ? "critical" : "neutral";
  return (
    <span className={`chg ${tone}${muted ? " soft" : ""}`}>
      {v > 0 ? "▲" : v < 0 ? "▼" : "–"} %{num(Math.abs(v))}
    </span>
  );
}

/** Aynı güne kadar kıyas kutusu: bu dönem, önceki dönemin aynı gününe kadar. */
export function Compare({ label, t }: { label: string; t: ToDate }) {
  return (
    <div className="trend-cmp" title={`Önceki: ${d(t.onceki_bas)} – ${d(t.onceki_bit)}`}>
      <div className="trend-cmp-label">{label}</div>
      <div className="trend-cmp-val">
        {tlShort(t.ciro)} <Change v={t.degisim} />
      </div>
      <div className="muted trend-cmp-sub">
        önceki {tlShort(t.onceki_ciro)} · {int(t.satis)} / {int(t.onceki_satis)} satış
      </div>
    </div>
  );
}

/** Temsilci bazında aynı güne kadar ciro değişimi + seçilen dönemin payı. */
export function RepCiroChange({ trend, reps, total, ranked }: { trend: Trend; reps: ReportRow[]; total: number; ranked: boolean }) {
  const rows = reps
    .map((r) => ({ r, t: trend.temsilci[r.rep_id ?? ""] }))
    .filter((x) => x.t)
    .sort((a, b) => b.t.ay.ciro - a.t.ay.ciro);
  if (!rows.length) return null;
  const team = trend.ayni_gune;
  return (
    <div className="table-wrap">
      <table className="board rep-chg">
        <thead>
          <tr>
            <th>Temsilci</th>
            <th className="num">Bu hafta</th>
            <th className="num">Geçen hafta</th>
            <th className="num">Değişim</th>
            <th className="num">Bu ay</th>
            <th className="num">Geçen ay</th>
            <th className="num">Değişim</th>
            {ranked ? <th className="num" title="Seçilen dönemdeki ekip cirosu içindeki pay">Dönem payı</th> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ r, t }) => (
            <tr key={r.rep_id}>
              <td className="name">{r.name}</td>
              <td className="num">{tlShort(t.hafta.ciro)}</td>
              <td className="num muted">{tlShort(t.hafta.onceki_ciro)}</td>
              <td className="num"><Change v={t.hafta.degisim} /></td>
              <td className="num">{tlShort(t.ay.ciro)}</td>
              <td className="num muted">{tlShort(t.ay.onceki_ciro)}</td>
              <td className="num"><Change v={t.ay.degisim} /></td>
              {ranked ? <td className="num">{total > 0 ? `%${num((100 * r.ciro) / total)}` : "—"}</td> : null}
            </tr>
          ))}
        </tbody>
        {ranked ? (
          <tfoot>
            <tr>
              <td className="name">Ekip</td>
              <td className="num">{tlShort(team.hafta.ciro)}</td>
              <td className="num muted">{tlShort(team.hafta.onceki_ciro)}</td>
              <td className="num"><Change v={team.hafta.degisim} /></td>
              <td className="num">{tlShort(team.ay.ciro)}</td>
              <td className="num muted">{tlShort(team.ay.onceki_ciro)}</td>
              <td className="num"><Change v={team.ay.degisim} /></td>
              <td className="num">%100</td>
            </tr>
          </tfoot>
        ) : null}
      </table>
    </div>
  );
}
