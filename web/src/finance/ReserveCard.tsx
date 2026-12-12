import { usd, when } from "./format";
import type { ReserveLive } from "./types";
import { useFin } from "./ui";

const nf1 = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 1 });
const monthShort = new Intl.DateTimeFormat("tr-TR", { month: "short", timeZone: "UTC" });
const mon = (iso: string) => monthShort.format(new Date(`${iso}T00:00:00Z`));

// Gösterge 0–MAX ay; 3 ayın altı risk, hedefe (months) kadar dikkat, üstü güvenli
const MAX = 12;
const RISK = 3;

/** Dağıtılabilir nakit: kasada sabit gider yedeği kaldıktan sonra harcanabilecek tutar (anlık). */
export function ReserveCard({ tick, scope }: { tick: number; scope: string }) {
  const { data, error } = useFin<ReserveLive>(`/api/finance/reserve?company=${scope}`, tick);
  if (!data) return error ? <div className="banner error">Dağıtılabilir nakit alınamadı: {error.message}</div> : null;
  const r = data.reserve;
  if (!r) return null;
  const covered = r.months_covered;
  const zone = covered === null ? "neutral" : covered >= r.months ? "good" : covered >= RISK ? "warning" : "critical";
  const short_ = r.distributable_usd < 0;
  const gapMonths = covered === null ? null : Math.max(r.months - covered, 0);
  const verdict =
    zone === "good" ? "Güvenli · hedef aşıldı" : zone === "warning" ? "Dikkat · hedefin altında" : zone === "critical" ? "Risk · 3 ayın altında" : "Sabit gider yok";

  return (
    <section className="card rz-card">
      <div className="card-head">
        <h2>Dağıtılabilir nakit</h2>
        <span className="hint">
          anlık · {when(data.as_of)} · {r.months} aylık sabit gider kasada kaldıktan sonra harcanabilecek tutar
        </span>
      </div>
      <div className="card-body">
        {data.stale_accounts.length ? (
          <div className="banner">Güncel olmayan hesap: {data.stale_accounts.map((a) => a.name).join(", ")}. Nakit eksik görünebilir.</div>
        ) : null}
        <div className="rz-grid">
          <div className="rz-compass">
            <Gauge value={covered} target={r.months} zone={zone} />
            <div className={`rz-verdict ${zone}`}>{verdict}</div>
            <p className="rz-move">
              {short_ && gapMonths !== null
                ? `İbre ${nf1.format(covered ?? 0)} ayda; ${r.months} aya çıkması için kasaya ${usd(-r.distributable_usd)} daha birikmeli (≈${nf1.format(gapMonths)} aylık sabit gider).`
                : `İbre hedefin üstünde: ${usd(r.distributable_usd)} yedeğe dokunmadan dağıtılabilir.`}
            </p>
          </div>

          <div>
            <table className="board fin-table">
              <tbody>
                <tr>
                  <td>
                    Nakit
                    <div className="muted">artı bakiyeli banka, fintech ve ödeme hesapları</div>
                  </td>
                  <td className="num">{usd(r.cash_usd)}</td>
                </tr>
                <tr>
                  <td>− Kredi kartı borçları</td>
                  <td className="num">{usd(-r.account_debt_usd)}</td>
                </tr>
                <tr className="fin-sub">
                  <td>
                    <strong>= Net nakit</strong>
                    <div className="muted">Genel'deki toplam nakitle aynı</div>
                  </td>
                  <td className="num">
                    <strong>{usd(r.net_cash_usd)}</strong>
                  </td>
                </tr>
                <tr>
                  <td>
                    − Diğer kısa vadeli borçlar
                    <div className="muted">satıcı cüzdanları, üretici bakiyeleri, tahmini vergi, birikmiş maaş</div>
                  </td>
                  <td className="num">{usd(-r.other_debt_usd)}</td>
                </tr>
                <tr className="fin-sub">
                  <td>
                    <strong>= Serbest nakit</strong>
                  </td>
                  <td className={`num ${r.free_usd < 0 ? "fin-neg" : ""}`}>
                    <strong>{usd(r.free_usd)}</strong>
                  </td>
                </tr>
                <tr>
                  <td>
                    − {r.months} aylık sabit gider yedeği
                    <div className="muted">
                      aylık {usd(r.monthly_fixed_usd)} × {r.months}
                    </div>
                  </td>
                  <td className="num">{usd(-r.reserve_usd)}</td>
                </tr>
                <tr className="fin-sub">
                  <td>
                    <strong>= Dağıtılabilir</strong>
                  </td>
                  <td className={`num ${short_ ? "fin-neg" : ""}`}>
                    <strong>{usd(r.distributable_usd)}</strong>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <details className="rz-fixed">
            <summary>
              <span>
                <strong>Aylık sabit gider {usd(r.monthly_fixed_usd)}</strong>
                <span className="muted">
                  {" "}
                  · {mon(r.from)} – {mon(r.until)} ortalaması · {r.fixed.length} kalem
                </span>
              </span>
            </summary>
            <table className="board fin-table">
              <tbody>
                {r.fixed.map((f) => (
                  <tr key={f.id}>
                    <td>
                      {f.name}
                      {f.note ? <span className="muted"> · {f.note}</span> : null}
                    </td>
                    <td className="num">{usd(f.usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted fin-note">
              Kargo, üretici ve vergi sabit sayılmaz: ilk ikisi satışla birlikte durur, vergi borçlarda. Danışmanlıkta tek seferlik hukuk ve proje ödemeleri girmez.
            </p>
          </details>
        </div>
      </div>
    </section>
  );
}

// Yarım daire: sol 0 ay, sağ MAX ay. SVG'de y aşağı; açı soldan saat yönünde.
const CX = 120;
const CY = 118;
const R = 92;
function pt(v: number, r = R): [number, number] {
  const a = Math.PI * (Math.min(Math.max(v, 0), MAX) / MAX);
  return [CX - r * Math.cos(a), CY - r * Math.sin(a)];
}
function arc(a: number, b: number): string {
  const [x1, y1] = pt(a);
  const [x2, y2] = pt(b);
  return `M ${x1.toFixed(1)} ${y1.toFixed(1)} A ${R} ${R} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`;
}

function Gauge({ value, target, zone }: { value: number | null; target: number; zone: string }) {
  const v = value ?? 0;
  const angle = 180 * (Math.min(Math.max(v, 0), MAX) / MAX) - 90; // dikey yukarı = 0°
  const [tx1, ty1] = pt(target, R - 16);
  const [tx2, ty2] = pt(target, R + 12);
  const gap = 0.12; // bölgeler arası 2px'e yakın boşluk
  return (
    <svg className="rz-gauge" viewBox="0 0 240 168" role="img" aria-label={`Yedek ${nf1.format(v)} ay, hedef ${target} ay`}>
      <title>{`Yedek ${nf1.format(v)} ay · hedef ${target} ay`}</title>
      <path d={arc(0, RISK - gap)} className="rz-zone critical" />
      <path d={arc(RISK + gap, target - gap)} className="rz-zone warning" />
      <path d={arc(target + gap, MAX)} className="rz-zone good" />
      {[0, 3, 6, 9, 12].map((m) => {
        const [x, y] = pt(m, R - 22);
        return (
          <text key={m} x={x} y={y + 4} className={m === target ? "rz-tick rz-tick-target" : "rz-tick"}>
            {m === MAX ? `${m}+` : m === target ? `${m} hedef` : m}
          </text>
        );
      })}
      <line x1={tx1} y1={ty1} x2={tx2} y2={ty2} className="rz-target" />
      <g transform={`rotate(${angle.toFixed(1)} ${CX} ${CY})`} className={`rz-needle ${zone}`}>
        <polygon points={`${CX},${CY - R + 8} ${CX - 7},${CY} ${CX},${CY + 4} ${CX + 7},${CY}`} className="rz-needle-n" />
        <polygon points={`${CX},${CY + 14} ${CX - 7},${CY} ${CX},${CY + 4} ${CX + 7},${CY}`} className="rz-needle-s" />
      </g>
      <circle cx={CX} cy={CY} r={5} className="rz-hub" />
      <text x={CX} y={CY + 42} className="rz-value">
        {value === null ? "—" : `${nf1.format(v)} ay`}
      </text>
    </svg>
  );
}
