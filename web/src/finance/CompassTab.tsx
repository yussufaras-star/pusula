import { Fragment, useState, type ChangeEvent } from "react";

import { api, ApiError } from "../api";
import { StatTile } from "../components/StatTile";
import {
  COMPANY_SHORT,
  istanbulToday,
  money,
  short,
  usd,
  when,
} from "./format";
import { PayrollForm, PayrollTab } from "./PayrollTab";
import { SalaryMonth, type SalaryView } from "./SalaryMonth";
import type {
  CompanyId,
  CompassMarket,
  CompassParams,
  CompassPayload,
  CompassPerson,
  CompassPersonPlan,
  PayrollLine,
  PayrollPayload,
} from "./types";
import {
  CompanyTag,
  Field,
  FxNote,
  Loading,
  Modal,
  useFin,
  type TabProps,
} from "./ui";

const nf = (d: number) =>
  new Intl.NumberFormat("tr-TR", { maximumFractionDigits: d });
/** %30 / %8,9 */
const pct = (v: number | null | undefined, d = 1) =>
  v === null || v === undefined ? "—" : `%${nf(d).format(v * 100)}`;
const change = (a: number, b: number) => (a ? b / a - 1 : 0);

type View = SalaryView | "plan" | "rules";

/** Kişiye özel karar yoksa plan satırı tutulmaz. */
const emptyPlan = (x: CompassPersonPlan) =>
  x.pct === null &&
  x.amount == null &&
  !x.adj &&
  !x.note &&
  x.fold == null &&
  !x.llc;
const VIEWS: { key: View; label: string }[] = [
  { key: "salaries", label: "2027 maaşları" },
  { key: "pay", label: "Ay ödeme tablosu" },
  { key: "prim", label: "Prim" },
  { key: "plan", label: "Zam çalışması" },
  { key: "rules", label: "Kurallar ve geçmiş" },
];
const SALARY_VIEWS: View[] = ["salaries", "pay", "prim"];

/** Varsayılan ay: 2027'den önce Ocak 2027 (maaş listesi o yılın). */
function defaultMonth(): string {
  const now = istanbulToday().slice(0, 7);
  return now < "2027-01" ? "2027-01" : now;
}

/** Maaş ve prim: yılın kesin maaşları, ayın ödeme tablosu (maaş + prim), prim tabloları; zam çalışması arşivde. */
export function CompassTab(props: TabProps) {
  const { scope, tick } = props;
  const [local, setLocal] = useState(0);
  // Ayarla: kişi adıyla tutulur ki kayıttan sonra güncel satırı açılsın; lineEdit açıkken bugünkü ödeme satırı düzenlenir
  const [editing, setEditing] = useState<string | null>(null);
  const [lineEdit, setLineEdit] = useState<Partial<PayrollLine> | null>(null);
  const [view, setView] = useState<View>("salaries");
  const [month, setMonth] = useState(defaultMonth);
  const salaryView = SALARY_VIEWS.includes(view);
  const { data, error } = useFin<CompassPayload>(
    salaryView ? null : `/api/finance/compass?company=${scope}`,
    tick + local,
  );
  const tabs = (
    <div className="seg cp-tabs" role="tablist" aria-label="Bölüm">
      {VIEWS.map((v) => (
        <button
          key={v.key}
          role="tab"
          aria-selected={view === v.key}
          onClick={() => setView(v.key)}
        >
          {v.label}
        </button>
      ))}
    </div>
  );
  if (salaryView) {
    return (
      <>
        {tabs}
        <SalaryMonth
          view={view as SalaryView}
          month={month}
          onMonth={setMonth}
          tick={tick + local}
        />
      </>
    );
  }
  if (!data) return <Loading error={error} />;
  const reload = () => setLocal((n) => n + 1);

  async function savePlan(params: CompassParams, people = data!.plan_people) {
    await api("/api/finance/compass/plan", {
      method: "PUT",
      body: JSON.stringify({ params, people }),
    });
    reload();
  }

  async function approve(on: boolean) {
    await api("/api/finance/compass/plan/approve", {
      method: on ? "POST" : "DELETE",
    });
    reload();
  }

  const t = data.totals;
  const editP = editing
    ? data.people.find((p) => p.person === editing)
    : undefined;

  return (
    <>
      {tabs}
      <FxNote missing={data.missing_fx} />
      {view === "plan" ? (
        <>
          <p className="muted cp-lead">
            {data.year} maaşlarını belirleme ekranı. Tutarlar aylık; maliyet
            USD, {data.year} maliyeti {data.year} ortası beklenen kurla (USD/TRY{" "}
            {nf(1).format(data.derived.usdtry_27 ?? 0)}).
          </p>

          <div className="tiles fin-tiles">
            <StatTile
              label="Bugünkü maaş maliyeti"
              value={short(t.cost_usd)}
              title={usd(t.cost_usd)}
              expected={`aylık · ${t.headcount} kişi · işveren maliyeti`}
            />
            <StatTile
              label={`${data.year} önerisi`}
              value={short(t.cost27_usd)}
              title={usd(t.cost27_usd)}
              expected={`aylık · ${pct(change(t.cost_usd, t.cost27_usd))}`}
            />
            <StatTile
              label="Fark"
              value={short(t.cost27_usd - t.cost_usd)}
              title={usd(t.cost27_usd - t.cost_usd)}
              expected={`aylık · yılda ${short((t.cost27_usd - t.cost_usd) * 12)}`}
            />
          </div>

          <div
            className={`banner${data.approval && !data.approval.changed ? " fin-info" : ""} cp-approval`}
          >
            {data.approval ? (
              <span>
                {data.year} planı onaylı · {when(data.approval.at)}
                {data.approval.by ? ` · ${data.approval.by}` : ""}. Fazla nakit
                kartındaki yedek {data.year} aylarını bu planın maliyetiyle
                hesaplıyor.
                {data.approval.changed
                  ? " Plan onaydan sonra değişti; yedek güncel planı kullanıyor, gözden geçirip yeniden onaylayın."
                  : ""}
              </span>
            ) : (
              <span>
                {data.year} planı onaylanmadı. Onaylanınca fazla nakit
                kartındaki yedek {data.year} aylarını bu planın maliyetiyle (
                {usd(t.cost27_usd)}/ay) hesaplar; onaya kadar bugünkü maaşlar
                kullanılır.
              </span>
            )}
            <span className="spacer" />
            {data.approval?.changed ? (
              <button className="btn primary" onClick={() => approve(true)}>
                Yeniden onayla
              </button>
            ) : null}
            <button
              className={`btn${data.approval ? "" : " primary"}`}
              onClick={() => approve(!data.approval)}
            >
              {data.approval ? "Onayı kaldır" : `${data.year} planını onayla`}
            </button>
          </div>

          <PlanList
            data={data}
            onEdit={(p) => setEditing(p.person)}
            onPatch={async (p, patch) => {
              const people = { ...data.plan_people };
              const next = {
                ...(people[p.person] ?? {
                  pct: null,
                  amount: null,
                  adj: 0,
                  note: "",
                }),
                ...patch,
              };
              if (emptyPlan(next)) delete people[p.person];
              else people[p.person] = next;
              await savePlan(data.params, people);
            }}
          />
          <RaiseSummary data={data} />
          <Companies data={data} />
        </>
      ) : null}
      {view === "rules" ? (
        <>
          <Rules data={data} onSave={savePlan} />
          <Notes data={data} />
          <section className="card">
            <div className="card-body">
              <MarketExample people={data.people} />
            </div>
          </section>
          <Seniority data={data} />
          <SalesPrim data={data} />
          <MentorKpi data={data} />
          <Bonus data={data} />
          <History data={data} />
          <details className="card cp-details">
            <summary className="card-head">
              <h2>Maaş yükü hesabı ve ödeme kayıtları</h2>
              <span className="muted">
                net → brüt → işveren maliyeti; kayıt ekle / düzelt
              </span>
            </summary>
            <div className="card-body">
              <PayrollTab {...props} tick={tick + local} />
            </div>
          </details>
        </>
      ) : null}

      {lineEdit ? (
        <PayrollForm
          line={lineEdit}
          meta={props.meta}
          onClose={() => setLineEdit(null)}
          onSaved={() => {
            setLineEdit(null);
            reload();
          }}
        />
      ) : editP ? (
        <PersonPlanForm
          person={editP}
          year={data.year}
          tick={tick + local}
          onEditLine={setLineEdit}
          onClose={() => setEditing(null)}
          onSave={async (plan) => {
            const people = { ...data.plan_people };
            if (emptyPlan(plan)) delete people[editP.person];
            else people[editP.person] = plan;
            await savePlan(data.params, people);
            setEditing(null);
          }}
        />
      ) : null}
    </>
  );
}

// --- geçmiş: çeyrek bazında prim ve donation ------------------------------------------

function History({ data }: { data: CompassPayload }) {
  const h = data.history;
  const sum = (
    k:
      | "kar_usd"
      | "havuz_prim_usd"
      | "satis_prim_usd"
      | "prim_usd"
      | "donation_usd",
  ) => h.quarters.reduce((a, q) => a + q[k], 0);
  const q4 = h.q4_2025;
  const realMedian =
    h.raise_2026_median === null ? null : (1 + h.raise_2026_median) / 1.309 - 1;
  const realWeighted =
    h.raise_2026_weighted === null
      ? null
      : (1 + h.raise_2026_weighted) / 1.309 - 1;
  const primShare = h.kar_2026_usd ? h.prim_2026_usd / h.kar_2026_usd : 0;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Nereden geliyoruz: prim, donation ve 2026 zammı</h2>
        <span className="muted">
          prim tablosundan · USD, TL tutarlar o ayın kuruyla
        </span>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Çeyrek</th>
                <th className="num">Rexven kârı</th>
                <th className="num">Havuz primi</th>
                <th className="num">Satış primi</th>
                <th className="num">Toplam prim</th>
                <th className="num">Prim / kâr</th>
                <th className="num">Donation</th>
                <th className="num">Donation / kâr</th>
              </tr>
            </thead>
            <tbody>
              {h.quarters.map((q) => (
                <tr
                  key={q.quarter}
                  className={q.quarter === q4?.quarter ? "cp-hl" : undefined}
                >
                  <td>
                    <b>{q.quarter}</b>
                    {q.months < 3 ? (
                      <span className="muted"> ({q.months} ay)</span>
                    ) : null}
                  </td>
                  <td className="num">{usd(q.kar_usd)}</td>
                  <td className="num">{usd(q.havuz_prim_usd)}</td>
                  <td className="num">
                    {q.satis_prim_usd ? usd(q.satis_prim_usd) : "—"}
                  </td>
                  <td className="num">
                    <b>{usd(q.prim_usd)}</b>
                  </td>
                  <td className="num">{pct(q.prim_usd / q.kar_usd)}</td>
                  <td className="num">{usd(q.donation_usd)}</td>
                  <td className="num">{pct(q.donation_usd / q.kar_usd)}</td>
                </tr>
              ))}
              <tr className="pay-total">
                <td>
                  <b>Toplam</b>
                </td>
                <td className="num">{usd(sum("kar_usd"))}</td>
                <td className="num">{usd(sum("havuz_prim_usd"))}</td>
                <td className="num">{usd(sum("satis_prim_usd"))}</td>
                <td className="num">
                  <b>{usd(sum("prim_usd"))}</b>
                </td>
                <td className="num">{pct(sum("prim_usd") / sum("kar_usd"))}</td>
                <td className="num">
                  <b>{usd(sum("donation_usd"))}</b>
                </td>
                <td className="num">
                  {pct(sum("donation_usd") / sum("kar_usd"))}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <ul className="cp-points">
          {q4 ? (
            <li>
              <b>2025 son çeyrek (Q4) prim yükü {usd(q4.prim_usd)}</b>: ayda
              ortalama {usd(q4.prim_usd / 3)}, kârın{" "}
              {pct(q4.prim_usd / q4.kar_usd)}'i. Aynı çeyrekte{" "}
              {usd(q4.donation_usd)} donation dağıtıldı.
            </li>
          ) : null}
          <li>
            <b>
              2026'da ({h.prim_2026_months} ay) {usd(h.prim_2026_usd)} prim
            </b>{" "}
            dağıtıldı: ayda{" "}
            {usd(h.prim_2026_usd / Math.max(1, h.prim_2026_months))}, kârın{" "}
            {pct(primShare)}'i ve bugünkü maaş yükünün{" "}
            {pct(
              h.prim_2026_usd /
                Math.max(1, h.prim_2026_months) /
                data.totals.cost_usd,
              0,
            )}
            'i. Havuz kârın %10'u; fark ayrı performans primi ve satış primi.
            Aralık dahil 2026 eski sistemle; yeni prim sistemi Ocak {data.year}
            'de başlar. Maaşa eklenen ortalama tüm 2026'nın, Kasım ve Aralık
            tabloya girince kesinleşir.
          </li>
          <li>
            <b>2026 zammı</b> (Aralık 2025 → Ocak 2026, maaş + multinet, C-Level
            hariç {h.raise_2026_count} kişi): ortanca{" "}
            {pct(h.raise_2026_median, 0)}, toplam bordroda{" "}
            {pct(h.raise_2026_weighted, 0)}. 2025 TÜFE'si %30,9 olduğundan reel
            artış ortancada {pct(realMedian, 0)}, toplamda{" "}
            {pct(realWeighted, 0)}. Yani 2026'da enflasyonun üstünde zam
            yapıldı; 2027'de tabanın enflasyon olması alım gücünü korumaya
            yeter.
          </li>
          <li>
            <b>Donation</b> kârdan ayrı bir pay (Eylül 2025'e kadar %5, sonra
            %6); 2026'da {usd(h.donation_2026_usd)}. Maaş ve primden bağımsız,
            maliyete dahil edilmedi.
          </li>
        </ul>
      </div>
    </section>
  );
}

// --- kurallar -------------------------------------------------------------------------

function Rules({
  data,
  onSave,
}: {
  data: CompassPayload;
  onSave: (p: CompassParams) => Promise<void>;
}) {
  const p = data.params;
  const d = data.derived;
  const [f, setF] = useState({
    tr: String(p.tr * 100),
    de: String(p.de * 100),
    asgari: p.asgari === null ? "" : String(p.asgari * 100),
    kur_artis: p.kur_artis === null ? "" : String(p.kur_artis * 100),
    c_level_usd: p.c_level_usd === null ? "" : String(p.c_level_usd * 100),
    high_ratio: String(Math.round((p.high_ratio - 1) * 1000) / 10),
    high_share: String(Math.round(p.high_share * 1000) / 10),
  });
  const [inRaise, setInRaise] = useState(p.prim_in_raise);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const num = (s: string) => Number(s.replace(",", ".")) / 100;
  const opt = (s: string) => (s.trim() === "" ? null : num(s));
  const set = (k: keyof typeof f) => (e: ChangeEvent<HTMLInputElement>) =>
    setF({ ...f, [k]: e.target.value });

  async function save() {
    setBusy(true);
    setErr(null);
    try {
      await onSave({
        ...p,
        tr: num(f.tr),
        de: num(f.de),
        asgari: opt(f.asgari),
        kur_artis: opt(f.kur_artis),
        c_level_usd: opt(f.c_level_usd),
        high_ratio: 1 + num(f.high_ratio),
        high_share: Math.min(1, Math.max(0, num(f.high_share))),
        prim_in_raise: inRaise,
      });
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
    }
    setBusy(false);
  }

  const rules: {
    key: keyof typeof f;
    title: string;
    unit: string;
    placeholder?: string;
    why: string;
  }[] = [
    {
      key: "tr",
      title: "Türkiye tabanı (TÜFE)",
      unit: "%",
      why: "Türkiye'de yaşayan herkesin zammını belirler: TL maaşların taban zammı (AŞ bordrosu, TL sözleşme), multinet artışı, USD'ye bağlananların dolar zammı ve dövizle alanların (kurucular dahil) artışı. Asgari ücret alanı boşken asgari ücretlileri de belirler. Ekim'de yıllık %29,77; kesin rakam 3 Ocak'ta.",
    },
    {
      key: "de",
      title: "Almanya tabanı",
      unit: "%",
      why: "GmbH (Almanya'da yaşayanlar). Almanya enflasyonu Ekim 2026'da %2,8; toplu sözleşme artışları %3–5 bandında. Enflasyon + ~1 puan reel.",
    },
    {
      key: "asgari",
      title: "Asgari ücret artışı",
      unit: "%",
      placeholder: `TÜFE (${pct(p.tr, 0)})`,
      why: `Yalnız asgari ücrete bağlı tutarlar: asgari ücretli bordro (kurucuların ve Erkam'ın AŞ'deki asgari payı 2027'de kapanır, paketin tamamı LLC'den). Boşsa TÜFE kullanılır. 2027 net asgari ≈ ${money(d.asgari_net_27, "TRY")}. Bağ-Kur şirket maliyetini etkilemez: 2027'de kimseye Bağ-Kur ödenmiyor.`,
    },
    {
      key: "kur_artis",
      title: "TL'nin yıllık değer kaybı",
      unit: "%",
      placeholder: `son 12 ay ${pct(d.kur_artis_observed)}`,
      why: `USD/TRY bugün ${nf(2).format(d.usdtry_now ?? 0)}. Türkiye'de yaşayıp dövizle ödenen (LLC USD/EUR) artışı TL karşılığı TÜFE kadar büyüyecek şekilde: (1 + TÜFE) / (1 + değer kaybı) − 1 = ${pct(d.fx_rule)}.`,
    },
    {
      key: "high_ratio",
      title: "Piyasa üstü eşiği",
      unit: "%",
      why: "Bugünkü maaşı (multinet dahil, prim hariç) pozisyonunun piyasa ortalamasının bu kadar üstünde olanlar aşağıdaki orana tabi.",
    },
    {
      key: "high_share",
      title: "Piyasa üstündekilere zam",
      unit: "% (kuralın)",
      why: "100 = kuralın tamamı (TÜFE). 50 yazılırsa piyasa üstündekiler TÜFE'nin yarısını alır; piyasa da TÜFE kadar artacağı için yine üstte kalırlar. C-Level ve kurucu paketleri hariç.",
    },
    {
      key: "c_level_usd",
      title: "Kurucuların döviz paketi",
      unit: "%",
      placeholder: `alım gücü kuralı (${pct(d.fx_rule)})`,
      why: "Kurucu kararı. Boş bırakılırsa diğer döviz alanlarla aynı kural uygulanır. Ayrıntı C-Level bölümünde.",
    },
  ];

  return (
    <section className="card">
      <div className="card-head">
        <h2>{data.year} zam kuralları</h2>
        <span className="muted">
          1 Ocak {data.year}'de yürürlüğe girer · kesim 1 Ekim 2026 · yıl bazlı
        </span>
      </div>
      <div className="card-body">
        <div className="cp-rules">
          {rules.map((r) => (
            <div key={r.key} className="cp-rule">
              <label>
                <span className="cp-rule-title">{r.title}</span>
                <span className="cp-rule-input">
                  <input
                    className="f-input num"
                    inputMode="decimal"
                    value={f[r.key]}
                    placeholder={r.placeholder}
                    onChange={set(r.key)}
                  />
                  <span className="muted">{r.unit}</span>
                </span>
              </label>
              <p className="muted">{r.why}</p>
            </div>
          ))}
        </div>
        <ul className="cp-points">
          <li>
            <b>2026'da girenler</b>: maaşları giriş ayının fiyatlarıyla kuruldu;
            taban artış çalışılan aya oranlanır (Temmuz girişli 6/12). Kıdem
            payı yok; kişiye özel düzeltme ayrıca eklenir.
          </li>
          <li>
            <b>Kişiye özel karar</b> (zam yok, eşitlik düzeltmesi, telafi)
            listedeki “Ayarla” ile girilir; gerekçesi satırda görünür.
          </li>
          <li>
            <b>Prim:</b> {p.kpi_units.join(", ")} KPI primi alır; C-Level yıl
            sonu toplu prim; kalanın 2026 ortalama primi{" "}
            {p.prim_in_raise
              ? "2027'de maaşa katılır ve zammın parçası sayılır"
              : "maaşa eklenir, zam üstüne"}
            .
          </li>
        </ul>
        <label className="check">
          <input
            type="checkbox"
            checked={inRaise}
            onChange={(e) => setInRaise(e.target.checked)}
          />
          Prim maaşa katılınca zammın parçası sayılsın (hedef maaşa TÜFE; prim
          karşılıyorsa ek zam yok). İşaretsiz: prim önce maaşa eklenir, TÜFE
          onun da üstüne.
        </label>
        {err ? <div className="banner error">{err}</div> : null}
        <div className="f-actions">
          <div className="spacer" />
          <button className="btn primary" onClick={save} disabled={busy}>
            {busy ? "Hesaplanıyor…" : "Kuralları kaydet ve yeniden hesapla"}
          </button>
        </div>
      </div>
    </section>
  );
}

// --- şirket bazlı öneri ---------------------------------------------------------------

function companyWhy(id: CompanyId, data: CompassPayload): string {
  const d = data.derived;
  const p = data.params;
  if (id === "tr")
    return `Çalışanlar Türkiye'de, TL bordrolu. Taban TÜFE (${pct(p.tr, 0)}); asgari ücretliler yasal artışı alır. İşveren SGK payı (%21,75) ve kıdem karşılığı brütle büyür. TL yılda ~${pct(d.kur_artis, 0)} değer kaybettiği için USD maliyeti TL artışından az büyür.`;
  if (id === "llc")
    return `Ekip Türkiye'de yaşıyor. TL sözleşmeler TÜFE (${pct(p.tr, 0)}) alır. Dövizle ödenenlerde artış TL karşılığını korur (${pct(d.fx_rule)}); LLC + AŞ'den alanların (kurucular, Erkam) 2027'de tamamı LLC'den USD paketi; AŞ bordrosu kapanır. Kişiye özel kararlar (zam yok vb.) satırında. Sözleşmede işveren yükü yok, maliyet ödenen tutar.`;
  return `Çalışanlar Almanya'da, EUR bordrolu. Taban ${pct(p.de, 0)}; Türkiye oranı uygulanmaz çünkü Almanya enflasyonu %2,8. İşveren sosyal sigorta payı (~%21) ve %2 ek yük brütle birlikte artar. EUR/USD sabit varsayıldı.`;
}

function Companies({ data }: { data: CompassPayload }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>Şirket bazlı öneri</h2>
        <span className="muted">
          aylık maliyet USD · ortalama zam yerel para biriminde
        </span>
      </div>
      <div className="card-body cp-cos">
        {data.companies.map((c) => {
          const diff = c.cost27_usd - c.cost_usd;
          return (
            <div key={c.company_id} className="cp-co">
              <div className="cp-co-head">
                <CompanyTag id={c.company_id} />
                <span className="muted">
                  {c.headcount} kişi
                  {c.headcount !== c.staff
                    ? ` (${c.headcount - c.staff} C-Level)`
                    : ""}
                </span>
              </div>
              <div className="cp-co-rate">{pct(c.rate_local)}</div>
              <div className="muted">
                ortalama zam · ortanca {pct(c.median_rate)}
              </div>
              <div className="cp-co-cost">
                {usd(c.cost_usd)} → <b>{usd(c.cost27_usd)}</b>{" "}
                <span className="muted">
                  ({pct(change(c.cost_usd, c.cost27_usd))} USD)
                </span>
              </div>
              <div className="muted">yılda +{usd(diff * 12)}</div>
              <p>{companyWhy(c.company_id, data)}</p>
            </div>
          );
        })}
      </div>
    </section>
  );
}

// --- 2027 maaş listesi: tek liste, şirket / pozisyon / kişi filtresi -----------------------

function payText(
  l: CompassPerson["lines"][number],
  amount: number,
  currency = l.currency,
  meal = 0,
): string {
  if (l.company_id === "gmbh" && l.kind === "bordro") {
    // Almanya brüt yazılır
    const brut =
      amount === l.amount
        ? l.brut
        : amount === l.new_amount
          ? l.new_brut
          : null;
    if (brut != null)
      return `${money(brut, currency)} brüt${l.label ? ` ${l.label}` : ""}`;
  }
  const tag = l.label
    ? ` ${l.label}`
    : l.kind === "bordro"
      ? l.basis === "brut"
        ? " brüt"
        : " net"
      : "";
  // Listede Türkiye neti multinetle birlikte yazılır (ele geçen toplam); ayrıntıda ayrı gösterilir
  if (meal && currency === "TRY")
    return `${money(amount + meal, currency)}${tag} (multinet dahil)`;
  return `${money(amount, currency)}${tag}`;
}

const MARKET_TONE: Record<CompassMarket["label"], string> = {
  düşük: "warning",
  denk: "neutral",
  yüksek: "good",
  "çok yüksek": "critical",
};

function primText(
  p: CompassPerson,
  inRaise: boolean,
): { main: string; sub?: string; short: string } {
  if (p.prim_policy === "kpi")
    return { main: "KPI primi", sub: "maaştan ayrı", short: "KPI, ayrı" };
  if (p.prim_policy === "yil_sonu")
    return { main: "Yıl sonu primi", sub: "aylık prim yok", short: "yıl sonu" };
  const f = p.prim_fold;
  if (!f && p.fold_can && p.fold_default && p.plan.fold === false)
    return {
      main: "maaşa eklenmedi",
      sub: "kişiye özel karar",
      short: "eklenmedi",
    };
  if (f && p.prim_policy !== "maas")
    return {
      main: `prim maaşa eklendi (+${pct(f.share)})`,
      sub: "kişiye özel karar",
      short: "maaşa eklendi",
    };
  const decided = p.plan.pct !== null || p.plan.amount != null;
  if (!f)
    return {
      main: decided ? "katılmadı" : "—",
      sub: decided ? "kişiye özel karar" : undefined,
      short: p.germany ? "eklenmez" : decided && p.prim_2026_usd ? "karar" : "",
    };
  return {
    main: `prim maaşa eklendi (+${pct(f.share)})`,
    sub: inRaise ? "zammın parçası" : "zam bunun üstüne",
    short: "maaşa eklendi",
  };
}

function severanceText(s: NonNullable<CompassPerson["severance"]>): string {
  const yil = nf(1).format(s.years);
  if (!s.amount) return `Kıdem tazminatı: yok, 1 yılı doldurmadı (${yil} yıl)`;
  const base =
    s.gross > s.cap
      ? `${money(s.cap, "TRY")} tavan`
      : `${money(s.gross, "TRY")} brüt + multinet`;
  return `Şu an ayrılsa kıdem tazminatı ≈ ${money(s.net, "TRY")} (${yil} yıl × ${base})`;
}

const ADVICE_TONE = { good: "good", warn: "warning", info: "neutral" } as const;

/** Pusula önerisi: kişinin 2027 kararı tek cümlede, altında rakamlı gerekçe; LLC'ye geçiş buradan seçilir. */
function Advice({
  p,
  onLlc,
}: {
  p: CompassPerson;
  onLlc: (on: boolean) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const a = p.advice!;
  const on = !!p.plan.llc;
  async function click() {
    setBusy(true);
    try {
      await onLlc(!on);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="cp-advice">
      <div className="cp-advice-head">
        <b>{a.headline}</b>
        {p.llc_can ? (
          <button
            className={`btn sm${on ? "" : " primary"}`}
            disabled={busy}
            onClick={click}
          >
            {on ? "AŞ'de kalsın" : "LLC'ye geçir"}
          </button>
        ) : null}
      </div>
      <ul>
        {a.items.map((x) => (
          <li key={x.text} className={`cp-advice-${ADVICE_TONE[x.tone]}`}>
            {x.text}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Tabloda prim kutusu: işaretlenince 2026 ortalama primi maaşa eklenir; 2027 maaşına etkisi yanında yazar. */
function FoldToggle({
  p,
  currency,
  onSave,
}: {
  p: CompassPerson;
  currency: string;
  onSave: (on: boolean) => Promise<void>;
}) {
  const on = p.prim_fold !== null;
  const [busy, setBusy] = useState(false);
  const delta = p.fold_delta ? money(p.fold_delta, currency) : null;
  return (
    <label className="sub cp-fold" onClick={(e) => e.stopPropagation()}>
      <input
        type="checkbox"
        checked={on}
        disabled={busy}
        onChange={async (e) => {
          setBusy(true);
          try {
            await onSave(e.target.checked);
          } finally {
            setBusy(false);
          }
        }}
      />{" "}
      {delta
        ? on
          ? `maaşa eklendi: 2027 +${delta}`
          : `maaşa ekle (2027 +${delta})`
        : on
          ? "maaşa eklendi (zammın parçası)"
          : "maaşa ekle (zammın parçası olur)"}
    </label>
  );
}

/** Tabloda ek zam: yazılıp Enter / odaktan çıkınca kaydedilir. */
function AdjInput({
  value,
  disabled,
  onSave,
}: {
  value: number;
  disabled: boolean;
  onSave: (v: number) => Promise<void>;
}) {
  const [v, setV] = useState(
    value ? `${value > 0 ? "+" : ""}${Math.round(value * 1000) / 10}` : "",
  );
  const [busy, setBusy] = useState(false);
  async function commit() {
    // + ya da − (eksi işareti dahil) ile yazılabilir: +5 zam, −5 indirim
    const n =
      v.trim() === ""
        ? 0
        : Number(
            v.replace(",", ".").replace("−", "-").replace("%", "").trim(),
          ) / 100;
    if (Number.isNaN(n) || n < -0.5 || n > 1 || Math.abs(n - value) < 1e-6)
      return;
    setBusy(true);
    try {
      await onSave(n);
    } finally {
      setBusy(false);
    }
  }
  return (
    <input
      className="f-input num cp-adj"
      placeholder={disabled ? "—" : "±0"}
      value={disabled ? "" : v}
      disabled={disabled || busy}
      aria-label="Ek zam (%)"
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => setV(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
      }}
    />
  );
}

function PlanList({
  data,
  onEdit,
  onPatch,
}: {
  data: CompassPayload;
  onEdit: (p: CompassPerson) => void;
  onPatch: (
    p: CompassPerson,
    patch: Partial<CompassPersonPlan>,
  ) => Promise<void>;
}) {
  const [co, setCo] = useState<"" | CompanyId>("");
  const [unit, setUnit] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const units = [...new Set(data.people.map((p) => p.unit || "Birimsiz"))].sort(
    (a, b) => a.localeCompare(b, "tr"),
  );
  const cos = [...new Set(data.people.flatMap((p) => p.companies))];
  const needle = q.trim().toLocaleLowerCase("tr");
  const rows = data.people.filter(
    (p) =>
      (!co || p.companies.includes(co)) &&
      (!unit || (p.unit || "Birimsiz") === unit) &&
      (!needle || p.person.toLocaleLowerCase("tr").includes(needle)),
  );
  const now = rows.reduce((a, p) => a + p.cost_usd, 0);
  const next = rows.reduce((a, p) => a + p.cost27_usd, 0);
  return (
    <section className="card">
      <div className="card-head">
        <h2>{data.year} maaş listesi</h2>
        <span className="muted">
          {rows.length} kişi · maliyet {usd(now)} → {usd(next)} / ay (
          {pct(change(now, next))} USD, yılda +{short((next - now) * 12)})
        </span>
      </div>
      <div className="card-body">
        <p className="muted cp-lead">
          Hesap soldan sağa: bugünkü maaş (+ istersen 2026 ortalama primi) =
          taban → kural zammı → ek zam (+ ya da −) = {data.year} maaşı. Toplam
          zam bugünkü maaşa göre artış. {data.year}'de dolarla ödenecek TL
          maaşlılarda hesap TL'de yürür; dolar tutarı {data.year} ortası
          beklenen kurla (USD/TRY {nf(1).format(data.derived.usdtry_27 ?? 0)})
          bulunur.
        </p>
        <div className="cp-filters">
          <select
            className="f-input"
            value={co}
            onChange={(e) => setCo(e.target.value as "" | CompanyId)}
          >
            <option value="">Tüm şirketler</option>
            {cos.map((c) => (
              <option key={c} value={c}>
                {COMPANY_SHORT[c]}
              </option>
            ))}
          </select>
          <select
            className="f-input"
            value={unit}
            onChange={(e) => setUnit(e.target.value)}
          >
            <option value="">Tüm pozisyonlar</option>
            {units.map((u) => (
              <option key={u} value={u}>
                {u}
              </option>
            ))}
          </select>
          <input
            className="f-input"
            placeholder="Kişi ara"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <div className="table-wrap">
          <table className="board fin-table cp-list">
            <thead>
              <tr>
                <th>Kişi</th>
                <th
                  className="num"
                  title="Eline geçen: Türkiye net (multinet dahil), Almanya net, sözleşmelide ödenen"
                >
                  Bugün net
                </th>
                <th
                  className="num"
                  title="2026'da ödenen primin aylık ortalaması; kutuyu işaretleyince maaşa eklenir ve 2027 maaşı o kadar artar"
                >
                  Ort. prim
                </th>
                <th
                  className="num"
                  title="Brüt + SGK / sosyal sigorta + multinet; sözleşmelide (LLC contractor) ödenen tutar. USD, bugünkü kurla."
                >
                  Bugün maliyet
                </th>
                <th
                  className="num"
                  title={`${data.year} zammının uygulandığı taban: maaş, prim eklendiyse maaş + ortalama prim.`}
                >
                  {data.year} taban
                </th>
                <th
                  className="num"
                  title="Kural zammı (Türkiye TÜFE, 2026 girişlide çalışılan aya oranlı; Almanya %4) ya da kişiye özel karar"
                >
                  Kural
                </th>
                <th
                  className="num"
                  title="Kuralın üstüne kişiye özel ek zam ya da indirim: 5 ya da −5 yazıp Enter'a basın, boş = 0"
                >
                  Ek zam
                </th>
                <th className="num">{data.year} net</th>
                <th
                  className="num"
                  title={`İşveren maliyeti, USD, ${data.year} ortası beklenen kurla`}
                >
                  {data.year} maliyet
                </th>
                <th
                  className="num"
                  title="Bugünkü maaşa göre toplam artış (prim eklendiyse o da dahil). Türkiye'de yaşayanda eline geçenin TL karşılığı."
                >
                  Toplam zam
                </th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => {
                const m = p.market;
                const isOpen = open === p.person;
                const pr = primText(p, data.params.prim_in_raise);
                const t = p.table;
                const total = t?.total ?? p.rate_tl ?? p.rate;
                // Dövizle alan (dolara bağlanmayan): toplam zam TL karşılığıyla ölçülür
                const fxPaid =
                  !p.open &&
                  t?.net_tl == null &&
                  p.rate_tl != null &&
                  Math.abs(p.rate_tl - total) > 0.0005 &&
                  t?.now_currency !== "TRY";
                return (
                  <Fragment key={p.person}>
                    <tr
                      className="cp-row"
                      onClick={() => setOpen(isOpen ? null : p.person)}
                      aria-expanded={isOpen}
                    >
                      <td className="fin-desc">
                        <b>{p.person}</b>
                        <div className="sub">
                          {p.unit || "Birimsiz"} ·{" "}
                          {p.companies.map((c) => COMPANY_SHORT[c]).join(" + ")}
                        </div>
                      </td>
                      <td className="num">
                        {t ? (
                          <>
                            {money(t.now_net, t.now_currency)}
                            {t.now_currency === "TRY" &&
                            p.lines.some((l) => l.meal) ? (
                              <div className="sub">multinet dahil</div>
                            ) : null}
                          </>
                        ) : (
                          p.lines
                            .filter((l) => l.amount)
                            .map((l) => (
                              <div key={l.id}>
                                {payText(l, l.amount, l.currency, l.meal)}
                              </div>
                            ))
                        )}
                      </td>
                      <td className="num">
                        {t && t.prim ? money(t.prim, t.now_currency) : "—"}
                        {p.fold_can && t ? (
                          <FoldToggle
                            p={p}
                            currency={t.currency}
                            onSave={(on) =>
                              onPatch(p, {
                                fold: on === p.fold_default ? null : on,
                              })
                            }
                          />
                        ) : pr.short ? (
                          <div className="sub">{pr.short}</div>
                        ) : null}
                      </td>
                      <td className="num">{usd(p.cost_usd)}</td>
                      <td className="num">
                        {t ? money(t.base, t.base_currency) : "—"}
                        {t ? (
                          <div className="sub">
                            {t.folded ? "maaş + prim" : "maaş"}
                          </div>
                        ) : null}
                      </td>
                      <td className="num">
                        {p.open ? (
                          <span className="muted">elle</span>
                        ) : !t ? (
                          "—"
                        ) : t.decision ? (
                          <span title="kişiye özel karar">
                            karar {pct(t.rule)}
                          </span>
                        ) : (
                          pct(Math.abs(t.rule) < 0.0005 ? 0 : t.rule)
                        )}
                        {t &&
                        t.folded &&
                        !t.decision &&
                        data.params.prim_in_raise ? (
                          <div className="sub">maaş + prime göre</div>
                        ) : null}
                      </td>
                      <td className="num">
                        {t ? (
                          <AdjInput
                            key={t.adj}
                            value={t.adj}
                            disabled={t.decision || !!p.open}
                            onSave={(v) => onPatch(p, { adj: v })}
                          />
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="num">
                        {p.open ? (
                          <span className="muted">elle girilir</span>
                        ) : t ? (
                          <>
                            <b>{money(t.net, t.currency)}</b>
                            {t.net_tl != null ? (
                              <div className="sub">
                                ≈ {money(t.net_tl, "TRY")}
                              </div>
                            ) : null}
                          </>
                        ) : (
                          p.lines
                            .filter((l) => l.new_amount)
                            .map((l) => (
                              <div key={l.id}>
                                <b>
                                  {payText(
                                    l,
                                    l.new_amount,
                                    l.new_currency,
                                    l.new_meal,
                                  )}
                                </b>
                              </div>
                            ))
                        )}
                      </td>
                      <td className="num">
                        <b>{usd(p.cost27_usd)}</b>
                      </td>
                      <td className="num">
                        {p.open ? "—" : <b>{pct(total)}</b>}
                        {fxPaid ? (
                          <div className="sub">
                            TL karşılığı {pct(p.rate_tl)}
                          </div>
                        ) : null}
                      </td>
                      <td>
                        <button
                          className="btn sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            onEdit(p);
                          }}
                        >
                          Ayarla
                        </button>
                      </td>
                    </tr>
                    {isOpen ? (
                      <tr className="cp-detail">
                        <td colSpan={11}>
                          {p.advice ? (
                            <Advice
                              p={p}
                              onLlc={(on) => onPatch(p, { llc: on })}
                            />
                          ) : null}
                          <div className="cp-detail-grid">
                            <div>
                              <b>Neden</b>
                              {p.reasons.map((r) => (
                                <div key={r}>{r}</div>
                              ))}
                            </div>
                            <div>
                              <b>Ödeme kalemleri</b>
                              {p.lines.map((l) => (
                                <div key={l.id}>
                                  {COMPANY_SHORT[l.company_id]}:{" "}
                                  {payText(l, l.amount)}
                                  {l.new_amount !== l.amount ||
                                  l.new_currency !== l.currency
                                    ? ` → ${l.new_amount === 0 ? "biter" : payText(l, l.new_amount, l.new_currency)}`
                                    : ""}
                                  {l.meal
                                    ? ` · multinet ${money(l.meal, "TRY")} → ${money(l.new_meal, "TRY")}`
                                    : ""}
                                </div>
                              ))}
                              {t && t.net_tl != null ? (
                                <div>
                                  {data.year}: {money(t.net, t.currency)} ×{" "}
                                  {nf(1).format(data.derived.usdtry_27 ?? 0)} ≈{" "}
                                  {money(t.net_tl, "TRY")}; bugünkü{" "}
                                  {money(t.now_net, t.now_currency)} maaşın{" "}
                                  {pct(total)} fazlası.
                                </div>
                              ) : null}
                            </div>
                            <div>
                              <b>Prim ve maliyet</b>
                              <div>
                                {pr.main}
                                {pr.sub ? ` (${pr.sub})` : ""}
                              </div>
                              <div>
                                Ortalama prim:{" "}
                                {p.c_level
                                  ? `${p.prim_12m_usd ? usd(p.prim_12m_usd) : "—"} / ay (son 12 ay)`
                                  : `${p.prim_2026_usd ? usd(p.prim_2026_usd) : "—"} / ay (2026)`}
                              </div>
                              <div>
                                İşveren maliyeti: {usd(p.cost_usd)} →{" "}
                                {usd(p.cost27_usd)} / ay
                              </div>
                              {p.severance ? (
                                <div>{severanceText(p.severance)}</div>
                              ) : null}
                              {m ? (
                                <div>
                                  Piyasa: {m.title}, ortalama{" "}
                                  {money(m.median, m.currency)}, kendisi
                                  ortalamanın {pct(m.ratio, 0)}'i
                                </div>
                              ) : null}
                            </div>
                          </div>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                );
              })}
            </tbody>
            <tfoot>
              <tr className="fin-sub">
                <td colSpan={3}>
                  <b>Toplam maaş maliyeti</b>{" "}
                  <span className="muted">· {rows.length} kişi, aylık</span>
                </td>
                <td className="num">
                  <b>{usd(now)}</b>
                </td>
                <td colSpan={4} />
                <td className="num">
                  <b>{usd(next)}</b>
                </td>
                <td className="num">
                  <b>{pct(change(now, next))}</b>
                  <div className="sub">yılda +{short((next - now) * 12)}</div>
                </td>
                <td />
              </tr>
            </tfoot>
          </table>
        </div>
        <p className="muted fin-note">
          Hepsi aylık ve net (Türkiye multinet dahil, Almanya net). Primi maaşa
          eklenenlerde {data.year} taban = maaş + 2026 ortalama prim; kural ve
          ek zam bunun üstüne. Satıra tıklayınca gerekçe ve ödeme kalemleri
          (Almanya brüt dahil) açılır. LLC'den TL alanlar {data.year}'de USD'ye
          bağlanır.
        </p>
      </div>
    </section>
  );
}

function MarketExample({ people }: { people: CompassPerson[] }) {
  const pick = (unit: string) =>
    people.find((p) => p.unit === unit && p.market);
  const xs = [
    pick("Satış"),
    pick("Mentor"),
    people.find((p) => p.market?.country === "de"),
  ].filter((p): p is CompassPerson => !!p);
  if (!xs.length) return null;
  return (
    <div className="fin-note">
      <b>Piyasa sütunu nasıl okunur:</b>
      <ul className="cp-points">
        {xs.map((p) => {
          const m = p.market!;
          return (
            <li key={p.person}>
              {p.person} ({p.unit}) piyasada <b>{m.title}</b> ünvanına denk
              düşer. {m.country === "de" ? "Almanya brüt" : "Türkiye net"}{" "}
              ortalaması {money(m.median, m.currency)}; bugünkü maaşı{" "}
              {money(m.own, m.currency)}
              {m.country === "de" ? " brüt" : " net (multinet dahil)"},
              ortalamanın {pct(m.ratio, 0)}'i →{" "}
              <span className={`badge ${MARKET_TONE[m.label]}`}>{m.label}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// --- C-Level ve dikkat edilecekler ----------------------------------------------------

function Notes({ data }: { data: CompassPayload }) {
  const d = data.derived;
  const p = data.params;
  const founders = data.people.filter(
    (x) => x.c_level && x.companies.includes("llc"),
  );
  const de = data.people.filter(
    (x) => x.c_level && !x.companies.includes("llc"),
  );
  const noFold = data.people.filter(
    (x) => x.prim_policy === "maas" && x.prim_2026_usd && !x.prim_fold,
  );
  return (
    <section className="card">
      <div className="card-head">
        <h2>{data.year} kararları ve dikkat edilecekler</h2>
        <span className="muted">8 Aralık 2026 kararları</span>
      </div>
      <div className="card-body">
        <ol className="cp-points">
          <li>
            <b>Prim:</b> {data.year}'de yalnız {p.kpi_units.join(", ")} prim
            alır, KPI'ya bağlı. Şirketin geri kalanı 2026 primini maaşın parçası
            görmediği için 2026 aylık ortalama primi 2027'de maaşa katılır.{" "}
            {p.prim_in_raise
              ? "Prim zammın parçası sayılır: hedef maaşa kural zammı (ör. 100 maaş + 15 prim, %30 hedef → 130; prim 15'i karşılar, kalan 15 bizim zammımız)."
              : "Kural zammı ve kişiye özel ek zam bunun üstüne uygulanır (ör. 100 maaş + 15 prim = 115 taban, %30 ile 149,5)."}
            {noFold.length ? (
              <>
                {" "}
                Kişiye özel kararı olanlarda (
                {noFold.map((x) => x.person.split(" ")[0]).join(", ")}) prim
                katılmadı.
              </>
            ) : null}
          </li>
          <li>
            <b>LLC'den TL karşılığı alanlar USD'ye bağlandı.</b> USD/TRY bugün{" "}
            {nf(2).format(d.usdtry_now ?? 0)}, {data.year} ortası beklenen{" "}
            {nf(2).format(d.usdtry_27 ?? 0)}. Bugünkü dolar karşılığının üstüne{" "}
            {pct(d.usd_index_raise)} yapılınca yıl ortalamasında TL karşılığı
            TÜFE ({pct(p.tr, 0)}) kadar büyür; yuvarlama yok. Oranlı yeni
            girişlerde dolar maaşı bugünkü karşılığının altına inmez. Zaten
            dövizle alanlarda artış {pct(d.fx_rule)}: onların dolar değeri
            2026'da erimedi.
          </li>
          {founders.length || de.length ? (
            <li>
              <b>C-Level: zam elle girilir.</b> Kural önerisi yok; listede son
              12 ayın aylık prim ortalaması referans olarak durur, zam
              “Ayarla”dan yazılır. Türkiye'deki kurucular (
              {founders.map((x) => x.person.split(" ")[0]).join(", ")})
              sözleşmeli USD paketiyle değerlendirilir; 2027'de paketin tamamı
              LLC'den ödenir (AŞ'deki asgari bordro kapanır), girilen yüzde
              paketin tamamına uygulanır.
              {de.length ? (
                <>
                  {" "}
                  Almanya'dakiler:{" "}
                  {de.map((x) => x.person.split(" ")[0]).join(", ")}.
                </>
              ) : null}{" "}
              Aylık prim yok; yıl sonunda kârdan toplu prim.
            </li>
          ) : null}
          <li>
            <b>Prim maaşa katılınca sabit maliyet olur;</b> kâr düşünce geri
            alınamaz. KPI primi alanların hedefleri yıl başında yazılı olmalı,
            yoksa prim yine maaş gibi algılanır.
          </li>
          <li>
            <b>Bağ-Kur:</b> {data.year}'de şirket kimsenin Bağ-Kur'unu ayrıca
            ödemez. Ödenen tek kayıt (Fatma) biter; 2026 tutarı maaş tabanına
            katılır, Bağ-Kur'unu kendisi öder. Şirkete maliyeti ve eline geçen
            değişmez, zam bu taban üzerinden.
          </li>
          <li>
            <b>Dövizle ödenen kişi vergisini kendisi öder</b> (yurt dışı hizmet
            bedeli beyanı, Bağ-Kur). Dolar maaşı her yıl yine konuşulur: TL
            değer kaybı TÜFE'nin altında kaldıkça (bu yıl {pct(d.kur_artis, 0)}{" "}
            / {pct(p.tr, 0)}) yılda ~{pct(d.fx_rule, 0)} artış gerekir.
          </li>
          <li>
            <b>Piyasa “çok yüksek” olanlar</b> için zam kuralı aynı kalsa da
            yeni işe alımda o pozisyonun bandı ortalamaya yakın açılmalı;
            “düşük” olanlarda (satışta prim hariç bakıldığını unutmadan) kayıp
            riski izlenmeli.
          </li>
          <li>
            <b>Kesin rakamlar 3 Ocak'ta:</b> 2026 TÜFE ve {data.year} asgari
            ücret açıklanınca kurallar güncellenir, tutarlar kendiliğinden
            yeniden hesaplanır.
          </li>
        </ol>
      </div>
    </section>
  );
}

// --- kıdem ----------------------------------------------------------------------------

/** Zamda kıdem payı yok; yalnız aynı işte daha kıdemsizin daha fazla aldığı durumlar listelenir. */
function Seniority({ data }: { data: CompassPayload }) {
  const flagged = data.people.filter((x) => x.flags?.length);
  if (!flagged.length) return null;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Kıdemle uyuşmayan maaşlar</h2>
        <span className="muted">
          aynı birim, ülke ve ödeme türünde daha kıdemsiz biri daha fazla alıyor
        </span>
      </div>
      <div className="card-body">
        <ul className="cp-points">
          {flagged.map((x) => (
            <li key={x.person}>
              <b>{x.person}</b> ({x.unit}, {x.kidem}): {x.flags!.join("; ")}.
              Fark seviyeden geliyorsa gerekçesi yazılsın; gelmiyorsa “Ayarla”
              ile eşitlik düzeltmesi planlanabilir.
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

// --- prim -----------------------------------------------------------------------------

function Bonus({ data }: { data: CompassPayload }) {
  const h = data.history;
  const months = Math.max(1, h.prim_2026_months);
  const kpi = data.people.filter((p) => p.prim_policy === "kpi");
  const kpiPrim = kpi.reduce((a, p) => a + (p.prim_2026_usd ?? 0), 0);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Prim: {data.year}'de yalnız KPI primi</h2>
        <span className="muted">{kpi.length} kişi · performansa bağlı</span>
      </div>
      <div className="card-body">
        <ol className="cp-points">
          <li>
            <b>Bütçe: 2026'da bu kişilere giden prim kadar.</b> Ayda ~
            {usd(kpiPrim)}, yılda ~{short(kpiPrim * 12)}. Kalan birimlerin primi
            maaşa katıldı, C-Level'ınki yıl sonu toplu prime döndü; toplam yük
            artmaz.
          </li>
          <li>
            <b>Herkes hedef primini yıl başında bilsin.</b> Eski sistemde kimse
            ne alacağını bilmiyordu; bu yüzden prim maaş gibi algılandı ve
            motive etmedi. Kişinin hedef primi = bütçeden rol ağırlığına düşen
            pay; gerçekleşme metriklere göre hedefin %0–150'si.
          </li>
          <li>
            <b>
              Yalnız {data.params.kpi_units.join(", ")}; rol bazında 2–3 KPI.
            </b>{" "}
            Mentor: öğrenci sonucu ve yenileme; Satış: ciro, dönüşüm ve SONAR-41
            kalitesi. Satış komisyonu ayrı kalır (2026'da aylık{" "}
            {usd(h.quarters.reduce((a, q) => a + q.satis_prim_usd, 0) / months)}
            ). Diğer birimlerin 2026 primi maaşa katıldı; onlara aylık prim yok.
          </li>
          <li>
            <b>Çeyreklik ödeme (Q1–Q4), maaştan ayrı kalem.</b> Maaşla aynı
            ödemede gelince zam sanılıyor; ayrı ve hedefe bağlı ödenince prim
            olarak algılanır.
          </li>
          <li>
            <b>C-Level aylık prim almaz</b>; yıl sonunda kârdan toplu prim.
            Havuz dışında kendi performans primi alanlar da KPI düzenine
            taşınır; iki ayrı prim düzeni kalmaz.
          </li>
          <li>
            <b>Donation</b> primden bağımsız kalır (kârın %6'sı); prim
            bütçesinden düşülmez.
          </li>
        </ol>
      </div>
    </section>
  );
}

// --- zam özeti: kişi / pozisyon / şirket / lokasyon --------------------------------------

type GroupBy = "unit" | "company" | "country" | "person";
const GROUPS: { key: GroupBy; label: string }[] = [
  { key: "unit", label: "Pozisyon" },
  { key: "company", label: "Şirket" },
  { key: "country", label: "Lokasyon" },
  { key: "person", label: "Kişi" },
];

interface RaiseGroup {
  name: string;
  people: Set<string>;
  now: number;
  next: number;
  rates: number[];
}

function RaiseSummary({ data }: { data: CompassPayload }) {
  const [by, setBy] = useState<GroupBy>("unit");
  const map = new Map<string, RaiseGroup>();
  const add = (name: string, p: CompassPerson, now: number, next: number) => {
    const g = map.get(name) ?? {
      name,
      people: new Set<string>(),
      now: 0,
      next: 0,
      rates: [],
    };
    if (!g.people.has(p.person)) g.rates.push(p.rate_tl ?? p.rate);
    g.people.add(p.person);
    g.now += now;
    g.next += next;
    map.set(name, g);
  };
  for (const p of data.people) {
    if (by === "company")
      for (const l of p.lines)
        add(COMPANY_SHORT[l.company_id], p, l.cost_usd, l.cost27_usd);
    else {
      const name =
        by === "unit"
          ? p.c_level
            ? "C-Level"
            : p.unit || "Birimsiz"
          : by === "country"
            ? p.germany
              ? "Almanya"
              : "Türkiye"
            : p.person;
      add(name, p, p.cost_usd, p.cost27_usd);
    }
  }
  const rows = [...map.values()].sort((a, b) => b.next - a.next);
  const now = data.totals.cost_usd;
  const next = data.totals.cost27_usd;
  const mid = (xs: number[]) => {
    const s = [...xs].sort((a, b) => a - b);
    return s.length % 2
      ? s[(s.length - 1) / 2]
      : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
  };
  return (
    <section className="card">
      <div className="card-head">
        <h2>Zam özeti</h2>
        <div className="seg small" role="tablist" aria-label="Gruplama">
          {GROUPS.map((g) => (
            <button
              key={g.key}
              role="tab"
              aria-selected={by === g.key}
              onClick={() => setBy(g.key)}
            >
              {g.label}
            </button>
          ))}
        </div>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>{GROUPS.find((g) => g.key === by)!.label}</th>
                <th className="num">Kişi</th>
                <th className="num">Bugün / ay</th>
                <th className="num">{data.year} / ay</th>
                <th className="num" title="İşveren maliyetinin USD artışı">
                  Maliyet artışı
                </th>
                <th
                  className="num"
                  title="Kişilerin zammı (ödeme para biriminde); grupta ortanca ve aralık"
                >
                  Zam
                </th>
                <th className="num">Yılda ek</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((g) => {
                const lo = Math.min(...g.rates);
                const hi = Math.max(...g.rates);
                return (
                  <tr key={g.name}>
                    <td className="fin-desc">
                      <b>{g.name}</b>
                    </td>
                    <td className="num">{g.people.size}</td>
                    <td className="num">{usd(g.now)}</td>
                    <td className="num">{usd(g.next)}</td>
                    <td className="num">
                      <b>{pct(change(g.now, g.next))}</b>
                    </td>
                    <td className="num">
                      {pct(mid(g.rates))}
                      {g.rates.length > 1 && hi - lo > 0.0005 ? (
                        <div className="sub">
                          {pct(lo)} – {pct(hi)}
                        </div>
                      ) : null}
                    </td>
                    <td className="num">{short((g.next - g.now) * 12)}</td>
                  </tr>
                );
              })}
              <tr className="pay-total">
                <td>Toplam</td>
                <td className="num">{data.totals.headcount}</td>
                <td className="num">{usd(now)}</td>
                <td className="num">{usd(next)}</td>
                <td className="num">
                  <b>{pct(change(now, next))}</b>
                </td>
                <td className="num">{pct(data.totals.staff_rate_median)}</td>
                <td className="num">{short((next - now) * 12)}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p className="muted fin-note">
          Listede bir kişide “Ayarla” ile zammı ya da düzeltmeyi değiştirince bu
          tablo, toplamlar ve kişinin satırı hemen yeniden hesaplanır; kuralı
          (TÜFE, Almanya) değiştirince herkes için. Lokasyon: kişinin yaşadığı
          ülke (GmbH = Almanya). Şirket gruplamasında iki şirketten alan kişi
          iki grupta da sayılır, maliyeti şirketine göre bölünür. Toplam
          satırındaki zam C-Level hariç ortancadır.
        </p>
      </div>
    </section>
  );
}

// --- satış primi: 2026 kontrolü ve 2027 kademe önerisi -----------------------------------

const MONTH_TR = [
  "Ocak",
  "Şubat",
  "Mart",
  "Nisan",
  "Mayıs",
  "Haziran",
  "Temmuz",
  "Ağustos",
  "Eylül",
  "Ekim",
  "Kasım",
  "Aralık",
];
const monthName = (iso: string) => MONTH_TR[Number(iso.slice(5, 7)) - 1];
const tl = (v: number | null | undefined) => money(v, "TRY");

function tierText(tiers: { from: number; rate: number }[]): string {
  const asc = [...tiers].sort((a, b) => a.from - b.from);
  return asc
    .map((t, i) => {
      const next = asc[i + 1]?.from;
      const range =
        next === undefined
          ? `${t.from}+`
          : t.from === 0
            ? `${next} altı`
            : `${t.from}–${next - 1}`;
      return `${range} %${nf(2).format(t.rate)}`;
    })
    .join(" · ");
}

function SalesPrim({ data }: { data: CompassPayload }) {
  const k = data.kpi?.sales;
  if (!k || !k.people.length) return null;
  const t = k.totals;
  const diffs = k.months.filter(
    (m) => m.diff !== null && Math.abs(m.diff) > 100,
  );
  const span = `${monthName(k.since)}–${monthName(k.until)} ${k.until.slice(0, 4)}`;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Satış primi: 2026 kontrolü ve {data.year} önerisi</h2>
        <span className="muted">
          {span} · {k.months.length} temsilci-ay · TL
        </span>
      </div>
      <div className="card-body">
        <h3 className="cp-sub">Hak edilmiş mi?</h3>
        <ol className="cp-points">
          <li>
            <b>Ödenen prim kurala uyuyor.</b> Kural: ayın Premium / Plus adedine
            göre oran ({tierText(k.rule_tiers)}) × o ayın tüm cirosu. Ödeme
            kaydı olan {t.paid_months} temsilci-ayda ödenen {tl(t.paid_total)},
            kurala göre {tl(t.paid_rule_total)} (fark{" "}
            {tl(t.paid_total - t.paid_rule_total)}).
            {diffs.length ? (
              <>
                {" "}
                100 TL'yi aşan farklar:{" "}
                {diffs
                  .map(
                    (m) =>
                      `${m.person.split(" ")[0]} ${monthName(m.month)} ${m.diff! > 0 ? "+" : ""}${tl(m.diff)}`,
                  )
                  .join(", ")}
                . Küçükler büyük olasılıkla kapanış tarihi farkı; büyük fark
                ayrıca kontrol edilmeli.
              </>
            ) : null}
          </li>
          <li>
            <b>Kademe hiç çalışmadı.</b> Aylık Premium / Plus adedi ortanca{" "}
            {t.counted_median}, en yüksek {t.counted_max}; 25 eşiğine{" "}
            {t.top_tier_months} kez ulaşıldı. Prim fiilen düz %2,5 komisyon
            oldu: çok satanla az satan aynı oranı aldı, kademe kimseyi
            zorlamadı.
          </li>
          <li>
            <b>Prim yalnız ciroya bakıyor.</b> Ödenen her lira bir satışa
            karşılık geliyor, bu anlamda hak edilmiş; ama iade, yenilememe
            (churn) ve görüşme kalitesi (SONAR-41) hesapta yok. Düşük ayda da
            aynı oran ödeniyor.
          </li>
          {t.unpaid_months ? (
            <li>
              <b>{t.unpaid_months} temsilci-ayın ödemesi prim tablosunda yok</b>{" "}
              (2026 prim kaydı Mart–Eylül arası): kurala göre tutar aşağıdaki
              ortalamalara dahil, ödenenle karşılaştırması tablo güncellenince
              tamamlanır.
            </li>
          ) : null}
        </ol>

        <h3 className="cp-sub">{data.year} önerisi</h3>
        <ol className="cp-points">
          <li>
            <b>Üç kademe, amaç ekibi yukarı çekmek:</b> {tierText(k.new_tiers)}{" "}
            (Premium / Plus adedi, oran yine o ayın tüm cirosuna). Eşik ortanca
            ay (10): altında kalan ay bugünkünden az, üstündeki her ay daha çok
            kazanır; ekibin bildiği %5 ulaşılabilir bir hedefe (18) döner. 2026
            satışlarıyla toplam prim {pct(t.new_change)} (
            {tl(t.new_total - t.rule_total)}, {k.months.length} temsilci-ay);
            ekip yukarı çıktıkça ciro da birlikte artar.
          </li>
          <li>
            <b>İade düşülür:</b> 30 gün içinde iade edilen satışın primi sonraki
            aydan düşülür.
          </li>
          <li>
            <b>Kalite kapısı:</b> ayın SONAR-41 ortalaması ekip ortancasının 10
            puan altındaysa oran bir alt kademeden ödenir.
          </li>
          <li>
            <b>Hedef ve tavan:</b> hedef prim maaşın %50'si, tavan %75'i. Bugün
            ortalama prim maaşın %
            {nf(0).format(avgShare(k.people, "rule_share") * 100)}'i, öneriyle %
            {nf(0).format(avgShare(k.people, "new_share") * 100)}'i.
          </li>
        </ol>
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Temsilci</th>
                <th className="num">Ay</th>
                <th
                  className="num"
                  title="Aylık kazanılan Premium / Plus adedi"
                >
                  Premium / Plus
                </th>
                <th className="num">Ciro / ay</th>
                <th
                  className="num"
                  title="2026 kuralına göre aylık ortalama prim; altında bugünkü maaşa oranı"
                >
                  2026 kuralı / ay
                </th>
                <th
                  className="num"
                  title="Ödeme kaydı olan aylarda ödenen − kural"
                >
                  Ödenen farkı
                </th>
                <th
                  className="num"
                  title="Önerilen kademelerle aynı satışların primi"
                >
                  Öneri / ay
                </th>
              </tr>
            </thead>
            <tbody>
              {k.people.map((p) => (
                <tr key={p.person}>
                  <td className="fin-desc">
                    <b>{p.person}</b>
                    {p.salary ? (
                      <div className="sub">
                        maaş {tl(p.salary)} net, multinet dahil
                      </div>
                    ) : null}
                  </td>
                  <td className="num">{p.months}</td>
                  <td className="num">
                    {nf(1).format(p.counted_avg)}
                    <div className="sub">en çok {p.counted_max}</div>
                  </td>
                  <td className="num">{tl(p.ciro_avg)}</td>
                  <td className="num">
                    {tl(p.rule_avg)}
                    <div className="sub">maaşın {pct(p.rule_share, 0)}'i</div>
                  </td>
                  <td className="num">
                    {p.paid_months
                      ? Math.abs(p.paid_diff) < 1
                        ? "yok"
                        : `${p.paid_diff > 0 ? "+" : ""}${tl(p.paid_diff)}`
                      : "—"}
                    <div className="sub">{p.paid_months} ay kayıt</div>
                  </td>
                  <td className="num">
                    <b>{tl(p.new_avg)}</b>
                    <div className="sub">
                      {pct(change(p.rule_avg, p.new_avg))} · maaşın{" "}
                      {pct(p.new_share, 0)}'i
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted fin-note">
          Satışlar Zoho Deals'tan (Kapandı Kazanıldı, kapanış ayı), ödenen prim
          2026 prim tablosundan. Maaşa oran bugünkü net maaş + multinet ile;{" "}
          {data.year} zammıyla oran düşer. Ayrılan temsilciler (ör. Mehmet Para)
          bugünkü ekipte olmadığı için listede yok.
        </p>
      </div>
    </section>
  );
}

function avgShare(
  people: { rule_share: number | null; new_share: number | null }[],
  key: "rule_share" | "new_share",
): number {
  const xs = people.map((p) => p[key]).filter((v): v is number => v !== null);
  return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0;
}

// --- mentor KPI önerisi ---------------------------------------------------------------

function MentorKpi({ data }: { data: CompassPayload }) {
  const m = data.kpi?.mentor;
  if (!m) return null;
  const team = m.mentors.filter((x) => x.mentor);
  const others = m.mentors.filter((x) => !x.mentor && x.stores);
  const inTeam = team.reduce((a, x) => a + x.stores, 0);
  const meet = m.mentors.reduce((a, x) => a + x.meet, 0);
  const paidAvg = inTeam
    ? team.reduce((a, x) => a + (x.paid ?? 0) * x.stores, 0) / inTeam
    : null;
  const growth = m.mentors.some((x) => x.grew_30d !== null);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Mentor KPI önerisi</h2>
        <span className="muted">
          mağaza bazlı · çeyreklik · hedef prim maaşın {pct(m.target_share, 0)}
          'i, tavan {pct(m.cap_share, 0)}
        </span>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>KPI</th>
                <th className="num">Ağırlık</th>
                <th>Ölçü</th>
                <th>Hedef</th>
                <th>Kaynak</th>
              </tr>
            </thead>
            <tbody>
              {m.kpis.map((x) => (
                <tr key={x.key}>
                  <td className="fin-desc">
                    <b>{x.name}</b>
                  </td>
                  <td className="num">{pct(x.weight, 0)}</td>
                  <td>{x.measure}</td>
                  <td>{x.target}</td>
                  <td className="muted">{x.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ol className="cp-points">
          <li>
            <b>Hesap:</b> her KPI hedefin %70'inin altındaysa 0, hedefte tam,
            hedefin %150'sinde tavan; ağırlıklarla toplanır. Hedef prim = maaşın{" "}
            {pct(m.target_share, 0)}'i, en çok {pct(m.cap_share, 0)}'i.
          </li>
          <li>
            <b>Ölçü birimi mağaza:</b> Zoho Stores'ta her mağazanın mentoru
            “Store Growth Owner”. {m.stores_total} mağazanın {inTeam}'i Mentor
            birimindeki {team.length} kişide
            {others.length ? (
              <>
                , kalanı{" "}
                {others
                  .map((x) => `${x.person.split(" ")[0]} (${x.stores})`)
                  .join(", ")}
              </>
            ) : null}
            . Mentorların mağazalarında ücretli paket payı ortalama{" "}
            {pct(paidAvg, 0)}; ikinci KPI'ın hedefi buna göre konur.
          </li>
          <li>
            <b>Büyüme ölçümü başladı:</b> mağazaların sipariş sayısı 9
            Aralık'tan beri her gün kaydediliyor.{" "}
            {growth
              ? "30 günlük artış tabloda."
              : "İlk 30 günlük artış Ocak başında, ilk çeyrek Mart sonunda okunur."}{" "}
            Q1 deneme olarak ölçülüp Q2'den ödenmeli.
          </li>
          <li>
            <b>Görüşme kaydı tutulmuyor:</b> “Tamamlanan Meet” alanında tüm
            mağazalarda toplam {meet} görüşme var. Mentorlar görüşmeyi mağaza
            kaydına işlemeli (ya da Bookings'ten otomatik sayılmalı); yoksa
            üçüncü KPI ölçülemez. Memnuniyet anketi de kurulmalı.
          </li>
        </ol>
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Mağaza sahibi (mentor)</th>
                <th className="num">Mağaza</th>
                <th
                  className="num"
                  title="Paketi Premium / Plus / Elite olan mağaza payı"
                >
                  Ücretli paket
                </th>
                <th className="num" title="En az bir siparişi olan mağaza payı">
                  Siparişli
                </th>
                <th
                  className="num"
                  title="Mağazanın toplam sipariş sayısı, ortanca"
                >
                  Ortanca sipariş
                </th>
                <th className="num" title="Tamamlanan Meet alanı toplamı">
                  Görüşme kaydı
                </th>
                <th
                  className="num"
                  title="30 gün önceki kayda göre siparişi artan mağaza payı"
                >
                  30 günde büyüyen
                </th>
              </tr>
            </thead>
            <tbody>
              {[...team, ...others].map((x) => (
                <tr key={x.person} className={x.mentor ? undefined : "muted"}>
                  <td className="fin-desc">
                    <b>{x.person}</b>
                    {x.mentor ? null : (
                      <div className="sub">Mentor biriminde değil</div>
                    )}
                  </td>
                  <td className="num">{x.stores}</td>
                  <td className="num">
                    {x.stores >= 5 ? pct(x.paid, 0) : "—"}
                  </td>
                  <td className="num">
                    {x.stores >= 5 ? pct(x.ordered, 0) : "—"}
                  </td>
                  <td className="num">
                    {x.stores ? nf(0).format(x.orders_median) : "—"}
                  </td>
                  <td className="num">{x.meet}</td>
                  <td className="num">
                    {x.grew_30d === null ? "—" : pct(x.grew_30d, 0)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted fin-note">
          Kaynak Zoho Stores, saatlik. Bugünkü değerler başlangıç noktası, prim
          değil; 5'ten az mağazası olanda oran gösterilmez. Sipariş sayısı
          mağazanın toplamıdır; KPI'da çeyrek içindeki artış kullanılır.
        </p>
      </div>
    </section>
  );
}

// --- kişiye özel karar ----------------------------------------------------------------

type PlanMode = "kural" | "yuzde" | "tutar";
type Basis = "net" | "brut";

/** Ayarla penceresinin üstü: kişinin bugünkü ödeme satırları, net ve brüt; satır düzenlenir / eklenir. */
function CurrentPay({
  person,
  tick,
  onEditLine,
}: {
  person: string;
  tick: number;
  onEditLine: (l: Partial<PayrollLine>) => void;
}) {
  const { data, error } = useFin<PayrollPayload>(
    "/api/finance/payroll?company=all",
    tick,
  );
  if (!data) return <Loading error={error} />;
  const lines = data.people.find((x) => x.person === person)?.lines ?? [];
  const first = lines[0];
  return (
    <>
      <h3 className="cp-sub">Bugün</h3>
      {lines.length ? (
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Ödeme</th>
                <th className="num">Girilen</th>
                <th className="num">Net</th>
                <th className="num">Brüt</th>
                <th className="num">Multinet</th>
                <th
                  className="num"
                  title="Bordroda brüt (net + çalışan SGK + gelir vergisi + damga) + işveren SGK / sosyal sigorta + multinet + kıdem karşılığı; sözleşmede ödenen tutar"
                >
                  İşveren maliyeti
                </th>
                <th />
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.id}>
                  <td>
                    <CompanyTag id={l.company_id} />{" "}
                    {l.kind === "bordro" ? "Bordro" : "Sözleşme"}
                    {l.label ? (
                      <span className="muted"> · {l.label}</span>
                    ) : null}
                  </td>
                  <td className="num">
                    {money(l.amount, l.currency)}
                    {l.kind === "bordro" ? (
                      <span className="muted">
                        {" "}
                        {l.basis === "brut" ? "brüt" : "net"}
                      </span>
                    ) : null}
                  </td>
                  <td className="num">{money(l.net, l.currency)}</td>
                  <td className="num">{money(l.brut, l.currency)}</td>
                  <td className="num">{l.meal ? money(l.meal, "TRY") : "—"}</td>
                  <td className="num">
                    {money(l.total, l.currency)}
                    {l.kind === "bordro" ? (
                      <div className="sub">
                        vergi + SGK {money(l.employee + l.employer, l.currency)}
                        {l.severance
                          ? ` · kıdem ${money(l.severance, l.currency)}`
                          : ""}
                      </div>
                    ) : null}
                  </td>
                  <td>
                    <button className="btn sm" onClick={() => onEditLine(l)}>
                      Düzenle
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted">Aktif ödeme satırı yok.</p>
      )}
      <div className="controls">
        <button
          className="btn sm"
          onClick={() =>
            onEditLine({
              person,
              unit: first?.unit ?? "",
              c_level: first?.c_level ?? false,
              start_date: first?.start_date ?? null,
            })
          }
        >
          Ödeme satırı ekle
        </button>
        <span className="muted">
          Birim, işe giriş, şirket, tür, tutar, net/brüt, multinet, etiket,
          C-Level ve aktiflik satırdan değişir.
        </span>
      </div>
    </>
  );
}

function PersonPlanForm({
  person,
  year,
  tick,
  onEditLine,
  onClose,
  onSave,
}: {
  person: CompassPerson;
  year: number;
  tick: number;
  onEditLine: (l: Partial<PayrollLine>) => void;
  onClose: () => void;
  onSave: (p: CompassPersonPlan) => Promise<void>;
}) {
  const pay = person.pay27;
  const gross = person.gross27;
  const p0 = person.plan;
  // Almanya'da tutar brüt konuşulur
  const b0: Basis = p0.basis ?? (person.germany ? "brut" : "net");
  const current = (b: Basis) => (b === "brut" ? gross : pay);
  const initial = (b: Basis) => {
    const c = current(b);
    return p0.amount != null && b0 === b
      ? String(p0.amount)
      : c
        ? String(Math.round(c.amount))
        : "";
  };
  const [mode, setMode] = useState<PlanMode>(
    p0.amount != null && current(b0)
      ? "tutar"
      : p0.pct !== null
        ? "yuzde"
        : "kural",
  );
  const [basis, setBasisState] = useState<Basis>(
    current(b0) ? b0 : pay ? "net" : "brut",
  );
  const [pctIn, setPct] = useState(
    p0.pct === null ? "" : String(Math.round(p0.pct * 1000) / 10),
  );
  const [amountIn, setAmount] = useState(initial(basis));
  const [adj, setAdj] = useState(p0.adj ? String(p0.adj * 100) : "");
  const [note, setNote] = useState(p0.note);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const num = (s: string) => Number(s.replace(/\./g, "").replace(",", "."));
  const target = current(basis);
  const tr = target?.currency === "TRY";

  function setBasis(b: Basis) {
    setBasisState(b);
    setAmount(initial(b));
  }

  async function save() {
    const plan: CompassPersonPlan = {
      pct: null,
      adj: 0,
      amount: null,
      note: note.trim(),
      fold: p0.fold ?? null,
      llc: p0.llc ?? false,
    };
    if (mode === "kural")
      plan.adj = adj.trim() === "" ? 0 : Number(adj.replace(",", ".")) / 100;
    if (mode === "yuzde") {
      if (pctIn.trim() === "") return setErr("Yüzde girin");
      plan.pct = Number(pctIn.replace(",", ".")) / 100;
    }
    if (mode === "tutar") {
      const v = num(amountIn);
      if (!(v > 0)) return setErr("Tutar girin");
      plan.amount = v;
      plan.basis = basis;
    }
    setBusy(true);
    setErr(null);
    try {
      await onSave(plan);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
      setBusy(false);
    }
  }

  const MODES: { key: PlanMode; label: string }[] = [
    { key: "kural", label: "Kural önerisi" },
    { key: "yuzde", label: "Yüzde zam" },
    { key: "tutar", label: "Tutar" },
  ];
  return (
    <Modal title={`${person.person}: maaş ayarı`} onClose={onClose} wide>
      <CurrentPay person={person.person} tick={tick} onEditLine={onEditLine} />

      <h3 className="cp-sub">{year} kararı</h3>
      <p className="muted">
        Şu an:{" "}
        {pay
          ? `${money(pay.amount, pay.currency)} net`
          : "birden çok para birimi"}
        {gross ? ` · ${money(gross.amount, gross.currency)} brüt` : ""} / ay ·{" "}
        {pct(person.table?.total ?? person.rate_tl ?? person.rate)} zam
      </p>
      <div className="seg" role="tablist" aria-label="Karar türü">
        {MODES.map((m) => (
          <button
            key={m.key}
            role="tab"
            aria-selected={mode === m.key}
            disabled={m.key === "tutar" && !pay && !gross}
            onClick={() => setMode(m.key)}
          >
            {m.label}
          </button>
        ))}
      </div>
      {mode === "tutar" ? (
        <div className="seg" role="tablist" aria-label="Net / brüt">
          <button
            role="tab"
            aria-selected={basis === "net"}
            disabled={!pay}
            onClick={() => setBasis("net")}
          >
            Net
          </button>
          <button
            role="tab"
            aria-selected={basis === "brut"}
            disabled={!gross}
            onClick={() => setBasis("brut")}
          >
            Brüt
          </button>
        </div>
      ) : null}
      <div className="f-grid">
        {mode === "kural" ? (
          <Field
            label="Kurala ek (%)"
            hint="isteğe bağlı: eşitlik / telafi; boş = kural olduğu gibi"
          >
            <input
              className="f-input num"
              inputMode="decimal"
              value={adj}
              onChange={(e) => setAdj(e.target.value)}
            />
          </Field>
        ) : null}
        {mode === "yuzde" ? (
          <Field label="Zam (%)" hint="ör. 0 = zam yok; kuralın yerine geçer">
            <input
              className="f-input num"
              inputMode="decimal"
              value={pctIn}
              onChange={(e) => setPct(e.target.value)}
              autoFocus
            />
          </Field>
        ) : null}
        {mode === "tutar" && target ? (
          <Field
            label={`${year} aylık ${basis === "brut" ? "brüt" : "net"} (${target.currency})`}
            hint={
              basis === "brut"
                ? `vergi ve sigorta öncesi${tr ? ", multinet hariç" : ""}; net ve yüzde kendiliğinden hesaplanır`
                : tr
                  ? "multinet dahil; brüt ve yüzde kendiliğinden hesaplanır"
                  : "ele geçen; brüt ve yüzde kendiliğinden hesaplanır"
            }
          >
            <input
              className="f-input num"
              inputMode="decimal"
              value={amountIn}
              onChange={(e) => setAmount(e.target.value)}
              autoFocus
            />
          </Field>
        ) : null}
      </div>
      <Field label="Gerekçe">
        <input
          className="f-input"
          value={note}
          maxLength={300}
          onChange={(e) => setNote(e.target.value)}
        />
      </Field>
      {err ? <div className="banner error">{err}</div> : null}
      <div className="f-actions">
        <div className="spacer" />
        <button className="btn" onClick={onClose}>
          Vazgeç
        </button>
        <button className="btn primary" onClick={save} disabled={busy}>
          {busy ? "Kaydediliyor…" : "Kararı kaydet"}
        </button>
      </div>
    </Modal>
  );
}
