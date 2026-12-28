import { StatTile } from "../components/StatTile";
import { day, money, month as monthName, short, usd } from "./format";
import type { SalaryMonthPayload } from "./types";
import { CompanyTag, FxNote, Loading, useFin } from "./ui";

const nf = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 1 });
const tl = (v: number | null | undefined) => money(v, "TRY");
const dash = (v: number | null | undefined, f: (n: number) => string) =>
  v ? f(v) : "—";
const SYMBOL: Record<string, string> = { TRY: "₺", USD: "$", EUR: "€" };

export type SalaryView = "salaries" | "pay" | "prim";

/** Yılın kesin maaşları, ayın ödeme tablosu ve prim tabloları: tek veri, üç görünüm. */
export function SalaryMonth({
  view,
  month,
  onMonth,
  tick,
}: {
  view: SalaryView;
  month: string;
  onMonth: (m: string) => void;
  tick: number;
}) {
  const { data, error } = useFin<SalaryMonthPayload>(
    `/api/finance/compass/month?month=${month}-01`,
    tick,
  );
  if (!data) return <Loading error={error} />;
  const t = data.totals;
  const picker =
    view === "salaries" ? null : (
      <label className="cp-month">
        Ay{" "}
        <input
          type="month"
          className="f-input sm"
          value={month}
          onChange={(e) => e.target.value && onMonth(e.target.value)}
        />
      </label>
    );
  if (!data.people.length) {
    return (
      <>
        {picker}
        <div className="banner">{data.year} maaş listesi yüklenmedi.</div>
      </>
    );
  }
  return (
    <>
      <FxNote missing={data.missing_fx} />
      {data.errors.length ? (
        <div className="banner">
          Uyarı: {data.errors.join(", ")}; o prim tabloya girmedi.
        </div>
      ) : null}
      {view === "salaries" ? <Salaries data={data} /> : null}
      {view !== "salaries" ? (
        <div className="tiles fin-tiles">
          <StatTile
            label={`${monthName(data.month.slice(0, 7))} maaş`}
            value={short(t.maas_usd)}
            title={usd(t.maas_usd)}
            expected={`${data.headcount} kişi`}
          />
          <StatTile
            label="Prim"
            value={short(t.prim_usd)}
            title={usd(t.prim_usd)}
            expected={`satış ${tl(t.satis_prim)}${t.yarisma ? ` · yarışma ${tl(t.yarisma)}` : ""} · mentor ${usd(t.mentor_prim)}${t.diger_prim_usd ? ` · diğer ${usd(t.diger_prim_usd)}` : ""}`}
          />
          <StatTile
            label="Ödenecek"
            value={short(t.odenecek_usd)}
            title={usd(t.odenecek_usd)}
            expected={`maaş + prim · 1 $ = ${nf.format(data.usd_try ?? 0)} ₺`}
          />
        </div>
      ) : null}
      {picker}
      {view === "pay" ? <Pay data={data} /> : null}
      {view === "prim" ? <Prim data={data} /> : null}
    </>
  );
}

function Salaries({ data }: { data: SalaryMonthPayload }) {
  const tlPeople = data.people.filter((p) => p.currency === "TRY");
  return (
    <section className="card">
      <div className="card-head">
        <h2>{data.year} maaşları</h2>
        <span className="muted">
          aylık · karar tablosundaki kesin tutarlar · $ karşılığı tablodaki
          kurla
        </span>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Kişi</th>
                <th>Şirket</th>
                <th>Birim</th>
                <th className="num">Aylık maaş</th>
                <th className="num">$/ay</th>
              </tr>
            </thead>
            <tbody>
              {data.people.map((p) => (
                <tr key={p.person}>
                  <td className="wrap">
                    {p.person}
                    {p.notes ? (
                      <span className="muted"> · {p.notes}</span>
                    ) : null}
                  </td>
                  <td>
                    <CompanyTag id={p.company_id} />
                  </td>
                  <td>{p.unit}</td>
                  <td className="num">{money(p.amount, p.currency)}</td>
                  <td className="num">{usd(p.amount_usd)}</td>
                </tr>
              ))}
              <tr className="pay-total">
                <td colSpan={3}>
                  <b>Toplam</b> · {data.headcount} kişi
                </td>
                <td className="num">
                  {tl(tlPeople.reduce((a, p) => a + p.amount, 0))} TL'liler
                </td>
                <td className="num">
                  <b>{usd(data.totals.maas_usd)}</b>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p className="muted">
          Yıllık {short(data.totals.maas_usd * 12)}. AŞ net, GmbH brüt tutardır;
          işveren payı dahil değil.
        </p>
      </div>
    </section>
  );
}

function Pay({ data }: { data: SalaryMonthPayload }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>{monthName(data.month.slice(0, 7))} ödeme tablosu</h2>
        <span className="muted">
          maaş + o ayın primi · kişinin para biriminde
          {data.fx_date ? ` · kur ${day(data.fx_date)}` : ""}
        </span>
      </div>
      <div className="card-body">
        <div className="table-wrap">
          <table className="board fin-table">
            <thead>
              <tr>
                <th>Kişi</th>
                <th>Şirket</th>
                <th className="num">Maaş</th>
                <th className="num">Prim</th>
                <th className="num">Ödenecek</th>
                <th className="num">$</th>
              </tr>
            </thead>
            <tbody>
              {data.people.map((p) => (
                <tr key={p.person}>
                  <td className="wrap">{p.person}</td>
                  <td>
                    <CompanyTag id={p.company_id} />
                  </td>
                  <td className="num">{money(p.amount, p.currency)}</td>
                  <td
                    className="num"
                    title={
                      p.prim
                        ? [
                            p.satis_prim ? `satış ${tl(p.satis_prim)}` : "",
                            p.yarisma ? `yarışma ${tl(p.yarisma)}` : "",
                            p.mentor_prim ? `mentor ${usd(p.mentor_prim)}` : "",
                            p.diger_prim_usd ? `diğer ${usd(p.diger_prim_usd)}` : "",
                          ]
                            .filter(Boolean)
                            .join(" · ")
                        : undefined
                    }
                  >
                    {dash(p.prim, (v) => money(v, p.currency))}
                  </td>
                  <td className="num">
                    <b>{money(p.odenecek, p.currency)}</b>
                  </td>
                  <td className="num">{usd(p.odenecek_usd)}</td>
                </tr>
              ))}
              <tr className="pay-total">
                <td colSpan={2}>
                  <b>Toplam ($)</b>
                </td>
                <td className="num">{usd(data.totals.maas_usd)}</td>
                <td className="num">{usd(data.totals.prim_usd)}</td>
                <td className="num" colSpan={2}>
                  <b>{usd(data.totals.odenecek_usd)}</b>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <Unlisted data={data} />
        <p className="muted">
          Mentor primi $ hesaplanır, {SYMBOL.TRY} alanlara güncel kurla
          çevrilir. Ay kapanmadan rakamlar o güne kadarki satış ve siparişle; ay
          sonunda kesinleşir. Bilançodaki birikmiş prim de aynı hesaptan gelir.
        </p>
      </div>
    </section>
  );
}

function ContestBonus({
  c,
}: {
  c: NonNullable<SalaryMonthPayload["contest"]>;
}) {
  const h = c.hedef;
  let text = "Bu ay için ekip eşiği yok (bonus 2027 hedefleriyle başlar).";
  if (h && c.bitti) {
    text = c.bonus.length
      ? `Kazanan takıma kişi başı ${tl(h.bonus)}.`
      : c.kazanan
        ? "Ekip Orta eşiğin altında kaldı, bonus yok."
        : "Yarış berabere bitti, bonus yok.";
  } else if (h) {
    text = `Ay sürüyor: şu an ${h.bonus ? `kazanan takıma kişi başı ${tl(h.bonus)}` : "Orta eşiğin altında"}, ay sonu tahmini ekip ~${Math.round(h.ekip_tahmin)}.`;
  }
  return (
    <section className="card">
      <div className="card-head">
        <h2>Takım yarışı bonusu</h2>
        <span className="muted">{c.ad} · yalnız kazanan takım · TL</span>
      </div>
      <div className="card-body">
        <p>
          {h ? `Ekip ${h.ekip} satış (Orta ${h.orta}, İyi ${h.iyi}). ` : ""}
          {text}
        </p>
        {c.bonus.length ? (
          <div className="table-wrap">
            <table className="board fin-table">
              <thead>
                <tr>
                  <th>Temsilci</th>
                  <th className="num">Bonus</th>
                </tr>
              </thead>
              <tbody>
                {c.bonus.map((r) => (
                  <tr key={r.name}>
                    <td className="wrap">{r.name}</td>
                    <td className="num">
                      <b>{tl(r.bonus)}</b>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function Unlisted({ data }: { data: SalaryMonthPayload }) {
  const names = [
    ...data.sales.filter((r) => !r.listed && r.prim),
    ...data.mentors.filter((r) => !r.listed && r.prim),
    ...data.extras.filter((r) => !r.listed && r.prim),
    ...(data.contest?.bonus ?? []).filter((r) => !r.listed),
  ].map((r) => r.name);
  if (!names.length) return null;
  return (
    <div className="banner">
      Maaş listesinde bulunamayan prim: {names.join(", ")}. Ad farklı yazılmış
      olabilir; ödeme tablosuna eklenmedi.
    </div>
  );
}

function Prim({ data }: { data: SalaryMonthPayload }) {
  const team = data.mentor_team;
  const tiers = data.sales_tiers
    .map((x) => `${x.esik}+ %${nf.format(x.oran)}`)
    .join(" · ");
  const refunds = data.sales.some((r) => r.iade_dusum);
  const c = data.contest;
  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Satış primi</h2>
          <span className="muted">
            Premium / Plus adedine göre oran × ayın tüm cirosu · TL
          </span>
        </div>
        <div className="card-body">
          {data.sales.length ? (
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Temsilci</th>
                    <th className="num">Premium / Plus</th>
                    <th className="num">Ciro</th>
                    <th className="num">Oran</th>
                    {refunds ? <th className="num">İade düşümü</th> : null}
                    <th className="num">Prim</th>
                  </tr>
                </thead>
                <tbody>
                  {data.sales.map((r) => (
                    <tr key={r.name}>
                      <td className="wrap">{r.name}</td>
                      <td className="num">{r.sayilan}</td>
                      <td className="num">{tl(r.ciro)}</td>
                      <td className="num">%{nf.format(r.oran)}</td>
                      {refunds ? (
                        <td className="num">
                          {dash(r.iade_dusum, (v) => `−${tl(v)}`)}
                        </td>
                      ) : null}
                      <td className="num">
                        <b>{tl(r.prim)}</b>
                      </td>
                    </tr>
                  ))}
                  <tr className="pay-total">
                    <td colSpan={refunds ? 5 : 4}>
                      <b>Toplam</b>
                    </td>
                    <td className="num">
                      <b>{tl(data.totals.satis_prim)}</b>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted">Bu ay henüz kazanılan satış yok.</p>
          )}
          <p className="muted">
            Kademe: {tiers}. Kaynak: Canlı'daki prim kartıyla aynı hesap. Ay
            kapandıktan sonra iade edilen satışın primi iadenin görüldüğü aydan
            düşülür.
          </p>
        </div>
      </section>
      {c ? <ContestBonus c={c} /> : null}
      <section className="card">
        <div className="card-head">
          <h2>Mentor primi</h2>
          <span className="muted">
            mentorun mağazalarının ürünü × Rexven senaryosunun oranı · $
          </span>
        </div>
        <div className="card-body">
          {data.mentors.length ? (
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Mentor</th>
                    <th className="num">Ürün</th>
                    <th className="num">Oran</th>
                    <th className="num">Prim</th>
                    <th className="num">TL karşılığı</th>
                  </tr>
                </thead>
                <tbody>
                  {data.mentors.map((r) => (
                    <tr key={r.name}>
                      <td className="wrap">{r.name}</td>
                      <td className="num">{nf.format(r.urun)}</td>
                      <td className="num">
                        {r.oran == null ? "—" : `${nf.format(r.oran * 100)} ¢`}
                      </td>
                      <td className="num">
                        <b>{r.prim == null ? "—" : usd(r.prim)}</b>
                      </td>
                      <td className="num">
                        {r.prim_try == null ? "—" : tl(r.prim_try)}
                      </td>
                    </tr>
                  ))}
                  <tr className="pay-total">
                    <td colSpan={3}>
                      <b>Toplam</b>
                    </td>
                    <td className="num">
                      <b>{usd(data.totals.mentor_prim)}</b>
                    </td>
                    <td />
                  </tr>
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted">Mentor listesi boş.</p>
          )}
          <p className="muted">
            {team?.hedef
              ? `Rexven bu ay ${nf.format(team.toplam)} ürün (Orta ${nf.format(team.hedef.orta)}, İyi ${nf.format(team.hedef.iyi)}).`
              : "Bu ay için senaryo yok, oran hesaplanmadı (senaryolar 2027'de başlar)."}
            {data.mentor_data_end
              ? ` Ürün verisi ${day(data.mentor_data_end)} tarihine kadar.`
              : ""}
            {data.mentor_closed
              ? " Ay kapandı."
              : " Ay kapanmadı; rakamlar ay sonunda kesinleşir."}
          </p>
        </div>
      </section>
      {data.extras.length ? (
        <section className="card">
          <div className="card-head">
            <h2>Katalog ve Re-Co primi</h2>
            <span className="muted">Satış → Mentorluk → Katalog ve tedarik, Satış → Re-Co → Prim</span>
          </div>
          <div className="card-body">
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>Kişi</th>
                    <th>Dayanak</th>
                    <th className="num">Prim</th>
                    <th className="num">$ karşılığı</th>
                  </tr>
                </thead>
                <tbody>
                  {data.extras.map((r) => (
                    <tr key={r.name}>
                      <td className="wrap">
                        {r.name}
                        <div className="sub">{r.rol}</div>
                      </td>
                      <td className="wrap">{r.dayanak}</td>
                      <td className="num">
                        <b>{r.prim == null ? "—" : money(r.prim, r.currency)}</b>
                      </td>
                      <td className="num">{usd(r.prim_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      ) : null}
      <Unlisted data={data} />
    </>
  );
}
