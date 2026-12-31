import { usePolling } from "../api";
import { ago } from "../format";

interface GozcuAlert {
  key: string;
  area: "finans" | "satis" | "gozcu";
  severity: "kritik" | "uyari";
  title: string;
  detail: string;
  first_seen: string;
  last_seen: string;
  resolved_at: string | null;
  notified_at: string | null;
}

interface GozcuView {
  last_run: string | null;
  checks: string[];
  open: GozcuAlert[];
  resolved: GozcuAlert[];
}

const AREA_LABEL: Record<GozcuAlert["area"], string> = { finans: "Finans", satis: "Satış", gozcu: "Gözcü" };
const SEVERITY_BADGE: Record<GozcuAlert["severity"], string> = { kritik: "critical", uyari: "warning" };
const SEVERITY_LABEL: Record<GozcuAlert["severity"], string> = { kritik: "Kritik", uyari: "Uyarı" };

/** Gözcü: Pusula'nın saatlik tutarlılık denetimi; açık sorunlar ve son 14 günde kapananlar. */
export function GozcuPage() {
  const { data, error } = usePolling<GozcuView>("/api/gozcu", 120_000);
  const now = new Date();

  return (
    <div className="gozcu">
      <div className="page-head">
        <div>
          <h1>Gözcü</h1>
          <div className="sub">
            Pusula'yı her saat baştan sona denetler; tutarsızlık bulunca Cliq'ten haber verir, düzelince kendiliğinden kapatır.
            {data ? ` Son denetim ${ago(data.last_run, now)}.` : ""}
          </div>
        </div>
      </div>
      {error ? <div className="banner error">{error.message}</div> : null}
      {!data ? (
        <div className="empty">Yükleniyor…</div>
      ) : (
        <>
          <section className="card">
            <div className="card-head">
              <h2>Açık sorunlar · {data.open.length}</h2>
            </div>
            <div className="card-body">
              {data.open.length ? <AlertTable rows={data.open} now={now} /> : <div className="empty">Tutarsızlık yok.</div>}
            </div>
          </section>
          {data.resolved.length ? (
            <section className="card">
              <div className="card-head">
                <h2>Son 14 günde düzelenler · {data.resolved.length}</h2>
              </div>
              <div className="card-body">
                <AlertTable rows={data.resolved} now={now} />
              </div>
            </section>
          ) : null}
          <p className="muted fin-note">Denetlenenler: {data.checks.join(" · ")}.</p>
        </>
      )}
    </div>
  );
}

function AlertTable({ rows, now }: { rows: GozcuAlert[]; now: Date }) {
  return (
    <div className="table-wrap">
      <table className="board">
        <thead>
          <tr>
            <th>Sorun</th>
            <th>Alan</th>
            <th>İlk görülme</th>
            <th>{rows[0]?.resolved_at ? "Düzeldi" : "Son görülme"}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td className="wrap">
                <span className={`badge ${SEVERITY_BADGE[r.severity]}`}>{SEVERITY_LABEL[r.severity]}</span> <b>{r.title}</b>
                {r.detail ? <div className="sub">{r.detail}</div> : null}
              </td>
              <td>{AREA_LABEL[r.area]}</td>
              <td>{ago(r.first_seen, now)}</td>
              <td>{ago(r.resolved_at ?? r.last_seen, now)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
