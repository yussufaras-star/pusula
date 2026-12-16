import { usd, when } from "./format";
import type { Reserve, ReserveLive } from "./types";
import { useFin } from "./ui";

const nf1 = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 1 });
const monthShort = new Intl.DateTimeFormat("tr-TR", { month: "short", timeZone: "UTC" });
const mon = (iso: string) => monthShort.format(new Date(`${iso}T00:00:00Z`));

// Gösterge 0–MAX ay; 3 ayın altı risk, hedefe (months) kadar dikkat, üstü güvenli
const MAX = 12;
const RISK = 3;

/** Fazla nakit: borçlar ve sabit gider yedeği ayrıldıktan sonra kalan para (anlık); dağıtım ya da yatırım için. */
export function ReserveCard({ tick, scope }: { tick: number; scope: string }) {
  const { data, error } = useFin<ReserveLive>(`/api/finance/reserve?company=${scope}`, tick);
  if (!data) return error ? <div className="banner error">Fazla nakit alınamadı: {error.message}</div> : null;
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
        <h2>Fazla nakit</h2>
        <span className="hint">
          anlık · {when(data.as_of)} · kısa vadeli borçlar ve {r.months} aylık sabit gider yedeği ayrıldıktan sonra kalan para: ortak dağıtımı ya da yatırım için
        </span>
      </div>
      <div className="card-body">
        {data.stale_accounts.length ? (
          <div className="banner">Güncel olmayan hesap: {data.stale_accounts.map((a) => a.name).join(", ")}. Nakit eksik görünebilir.</div>
        ) : null}
        <PayrollNotes r={r} />
        <div className="rz-grid">
          <div className="rz-compass">
            <Gauge value={covered} target={r.months} zone={zone} />
            <div className={`rz-verdict ${zone}`}>{verdict}</div>
            <p className="rz-move">
              {short_ && gapMonths !== null
                ? `İbre ${nf1.format(covered ?? 0)} ayda; ${r.months} aya çıkması için kasaya ${usd(-r.distributable_usd)} daha birikmeli (≈${nf1.format(gapMonths)} aylık sabit gider).`
                : `İbre hedefin üstünde: ${usd(r.distributable_usd)} yedeğe dokunmadan dağıtılabilir ya da değerlendirilebilir.`}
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
                      önümüzdeki {r.months} ay ({mon(r.from)} – {mon(r.until)}) · ortalama aylık {usd(r.monthly_fixed_usd)}
                    </div>
                  </td>
                  <td className="num">{usd(-r.reserve_usd)}</td>
                </tr>
                <tr className="fin-sub">
                  <td>
                    <strong>= Fazla nakit</strong>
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
                  · önümüzdeki {r.months} ay ortalaması · {r.fixed.length} kalem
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
            <div className="rz-months">
              {r.months_detail.map((m) => (
                <div key={m.month}>
                  <span className="muted">{mon(m.month)}</span>
                  <b>{usd(m.usd)}</b>
                </div>
              ))}
            </div>
            <p className="muted fin-note">
              Personel bankadan ödenen maaş, SGK, stopaj (gelir vergisi), yüklenici, ortak ve yan hakkın yıl içindeki aylık ortalamasıdır; onaylı zam
              yürürlük ayından itibaren planın oranıyla eklenir. Diğer kalemler {mon(r.basis_from)} gerçekleşeni; yıllık ve üç aylık ödemeler 12 aya yayılır, son 3 ayda ödenmeyen düzenli
              kalem iptal sayılır. Kargo, üretici ve vergi sabit sayılmaz; danışmanlıkta tek seferlik hukuk ve proje ödemeleri girmez.
            </p>
          </details>
        </div>
        <Advice r={r} />
      </div>
    </section>
  );
}

/** Personel öngörüsünün uyarıları: onay bekleyen zam, bankayla tutmayan liste. */
function PayrollNotes({ r }: { r: Reserve }) {
  const p = r.payroll;
  if (!p) return null;
  const diff = p.plan_diff_usd;
  const planMonths = r.months_detail.filter((m) => m.month >= `${p.plan_year}-01-01`).length;
  return (
    <>
      {p.pending && diff ? (
        <div className="banner">
          {p.plan_year} zam planı onaylanmadı: {p.plan_year} ayları bugünkü maaşlarla hesaplanıyor. Plan onaylanırsa personel maliyeti aylık{" "}
          {usd(diff)} artar, yedek {usd(diff * planMonths)} büyür. Onay: <a href="#/finans/personel">Personel › Maaş pusulası</a>.
        </div>
      ) : null}
      {p.bank_gap !== null ? (
        <div className="banner">
          Bankadan personele ayda ortalama {usd(p.bank_usd)} ödeniyor (son {p.bank_months} ay); Personel listesinin aylık maliyeti {usd(p.now_usd)} (
          {p.bank_gap > 0 ? "+" : ""}%{nf1.format(p.bank_gap * 100)}). Yedek banka ortalamasından hesaplanır; listede eksik ya da eski kayıt olabilir.
        </div>
      ) : null}
    </>
  );
}

/** Net nakdin katmanları: her kutu ne kadar, nerede durmalı, ne kadar risk. Genel çerçeve, ürün önerisi değil. */
function Advice({ r }: { r: Reserve }) {
  const b = r.buckets;
  const open = r.distributable_usd > 0;
  const pct = Math.round(b.risk_share * 100);
  const boxes: { tone: string; risk: string; title: string; usd: number; where: string; rule: string; gap?: string }[] = [
    {
      tone: "neutral",
      risk: "risk yok",
      title: "İşletme nakdi",
      usd: b.operating_usd,
      where: "Vadesiz hesap",
      rule: "Satıcı cüzdanı, üretici bakiyesi, vergi ve maaş karşılığı. Her an çekilebilir; hiçbir araca bağlanmaz.",
    },
    {
      tone: "good",
      risk: "çok düşük risk",
      title: `Yedek · ${r.months} ay`,
      usd: b.reserve_held_usd,
      where: "Para piyasası fonu · kısa vadeli devlet tahvili (USD: T-bill / hazine fonu, TL: para piyasası fonu)",
      rule: "Boşta durmasın ama anaparası oynamasın; 1–2 iş gününde nakde dönebilmeli. Hisse ya da uzun vadeli tahvil olmaz.",
      gap: b.reserve_gap_usd > 0 ? `${usd(b.reserve_gap_usd)} eksik` : undefined,
    },
    {
      tone: "warning",
      risk: "orta risk",
      title: "Değerlendirilebilir",
      usd: b.invest_usd,
      where: "Geniş endeks fonları · yatırım yapılabilir notlu tahvil fonları",
      rule: `Fazlanın %${100 - pct}'i. En az 1–3 yıl dokunulmayacak para; tek hisseye değil yayılmış fonlara.`,
    },
    {
      tone: "critical",
      risk: "yüksek risk",
      title: "Riske edilebilir",
      usd: b.risk_usd,
      where: "Tek hisse · girişim · yeni iş / kanal denemesi",
      rule: `Fazlanın en fazla %${pct}'si. Tamamı kaybedilse şirketin işleyişi ve yedek etkilenmemeli.`,
    },
  ];
  return (
    <div className="rz-advice">
      <div className="rz-advice-head">
        <h3 className="fin-h3">Nakit nasıl değerlendirilmeli</h3>
        <span className="muted">
          {open
            ? "Sıra: önce işletme nakdi, sonra yedek; yalnız kalan fazla fona ya da riske gider."
            : `Yedek tamamlanmadan fona ya da riske para ayrılmaz; ortak dağıtımı da yedek dolunca.`}
        </span>
      </div>
      <div className="rz-boxes">
        {boxes.map((x) => {
          const locked = (x.title === "Değerlendirilebilir" || x.title === "Riske edilebilir") && !open;
          return (
            <div key={x.title} className={`rz-box${locked ? " locked" : ""}`}>
              <div className="rz-box-top">
                <span>{x.title}</span>
                <span className={`badge ${x.tone}`}>{x.risk}</span>
              </div>
              <div className="rz-box-usd">{usd(x.usd)}</div>
              {x.gap ? <div className="rz-box-gap">{x.gap}</div> : null}
              {locked ? <div className="rz-box-gap">yedek dolunca açılır</div> : null}
              <div className="rz-box-where">{x.where}</div>
              <p className="muted">{x.rule}</p>
            </div>
          );
        })}
      </div>
      <p className="muted fin-note">Genel çerçeve; belirli fon ya da hisse önerisi değildir. Ürün seçimi ve vergi etkisi için mali müşavir ve bankayla netleştirin.</p>
    </div>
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
