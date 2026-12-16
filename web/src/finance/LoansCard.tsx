import { useState } from "react";

import { api, ApiError } from "../api";
import { StatTile } from "../components/StatTile";
import { COMPANY_SHORT, day, istanbulToday, money, short } from "./format";
import type { CompanyId, LoanSeller, Loans, Meta, Scope } from "./types";
import { Field, Loading, Modal, scopeIds, useFin } from "./ui";

/** Girişimci alacakları: Rexven cüzdanına para gelmeden borç olarak yüklenen bakiye
 * (taramadan otomatik, onay bekler) ve panel dışı borçlar (elle). Onaylanan açık tutar
 * bilançoda Diğer alacaklar satırı olur, vergide net varlığa eklenir. */
export function LoansCard({ scope, meta, tick, onChanged }: { scope: Scope; meta: Meta; tick: number; onChanged: () => void }) {
  const [local, setLocal] = useState(0);
  const [adding, setAdding] = useState<{ kind: "verilen" | "odeme"; seller?: LoanSeller } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [showClosed, setShowClosed] = useState(false);
  const [showRejected, setShowRejected] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const { data, error } = useFin<Loans>(`/api/finance/loans?company=${scope}`, tick + local);
  const changed = () => {
    setLocal((n) => n + 1);
    onChanged();
  };

  async function decide(ids: number[], status: "onayli" | "red" | "bekliyor") {
    setErr(null);
    try {
      await api("/api/finance/loans/decide", { method: "POST", body: JSON.stringify({ ids, status }) });
      changed();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
    }
  }

  async function remove(id: number) {
    setErr(null);
    try {
      await api(`/api/finance/loans/${id}`, { method: "DELETE" });
      changed();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Silinemedi");
    }
  }

  const rows = data ? data.sellers.filter((s) => showClosed || s.acik > 0) : [];
  const closed = data ? data.sellers.length - data.borclu : 0;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Girişimci alacakları</h2>
        <div className="spacer" />
        <button className="btn" onClick={() => setAdding({ kind: "odeme" })}>
          Ödeme ekle
        </button>
        <button className="btn primary" onClick={() => setAdding({ kind: "verilen" })}>
          Borç ekle
        </button>
      </div>
      <div className="card-body">
        <p className="muted fin-note">
          Rexven cüzdanına para gelmeden yüklenen bakiye ("borç verildi", "önden yükleme", "kontrol edilecek") ve "borçtan düşüldü" kesintileri taramada gelir ve
          onayını bekler; yalnız onayladıkların bilançoda Diğer alacaklar satırına ve vergideki net varlığa girer. Elle eklenen borç ve ödeme onaylı gelir. Cüzdana
          yanlış yüklenip geri alınan tutar kendiliğinden borç değil sayılır. {data ? `${data.due_days} gün düşülmeyen onaylı borç Cliq'ten hatırlatılır.` : ""}
        </p>
        {!data ? (
          <Loading error={error} />
        ) : (
          <>
            <div className="tiles fin-tiles">
              <StatTile label="Açık alacak" value={short(data.acik_usd)} expected={`${data.borclu} girişimci`} tone={data.acik_usd > 0 ? "warning" : "good"} />
              <StatTile
                label={`${data.due_days} günü geçen`}
                value={String(data.geciken)}
                expected="en eski açık borcu bu kadar eski"
                tone={data.geciken ? "critical" : "good"}
              />
            </div>
            {err ? <div className="banner">{err}</div> : null}
            {data.bekleyen.length ? <Pending title="Onay bekleyen" sellers={data.bekleyen} scope={scope} onDecide={decide} /> : null}
            {rows.length ? (
              <div className="table-wrap">
                <table className="board fin-table">
                  <thead>
                    <tr>
                      <th>Girişimci</th>
                      {scope === "all" ? <th>Şirket</th> : null}
                      <th className="num">Verilen</th>
                      <th className="num">Düşülen</th>
                      <th className="num">Açık</th>
                      <th className="num" title="Ödemeler en eski borçtan düşülür; hâlâ açık en eski borcun yaşı">
                        Gün
                      </th>
                      <th>Son düşüm</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((s) => {
                      const late = (s.acik_gun ?? 0) >= data.due_days;
                      const expanded = open === s.key + s.company_id;
                      return [
                        <tr key={s.key + s.company_id} className="clickable" onClick={() => setOpen(expanded ? null : s.key + s.company_id)}>
                          <td>
                            {expanded ? "▾" : "▸"} {s.name}
                          </td>
                          {scope === "all" ? <td>{COMPANY_SHORT[s.company_id]}</td> : null}
                          <td className="num">{money(s.verilen, s.currency)}</td>
                          <td className="num">{money(s.odenen, s.currency)}</td>
                          <td className={`num ${s.acik > 0 ? "neg" : ""}`}>{money(s.acik, s.currency)}</td>
                          <td className={`num ${late ? "neg" : ""}`}>{s.acik_gun ?? "—"}</td>
                          <td>{s.son_odeme ? day(s.son_odeme) : "yok"}</td>
                          <td className="num">
                            <button
                              className="btn"
                              onClick={(e) => {
                                e.stopPropagation();
                                setAdding({ kind: "odeme", seller: s });
                              }}
                            >
                              Ödeme
                            </button>
                          </td>
                        </tr>,
                        expanded ? (
                          <tr key={`${s.key}${s.company_id}-detay`}>
                            <td colSpan={scope === "all" ? 8 : 7}>
                              <table className="board fin-table">
                                <tbody>
                                  {s.kayitlar.map((k) => (
                                    <tr key={k.id}>
                                      <td>{day(k.day)}</td>
                                      <td>{k.kind === "verilen" ? "Borç" : "Düşüm"}</td>
                                      <td className="num">{money(k.amount, k.currency, 2)}</td>
                                      <td className="muted">{k.source === "rexven" ? "Rexven" : "elle"}</td>
                                      <td>{k.note}</td>
                                      <td className="num">
                                        {k.source === "manuel" ? (
                                          <button className="btn link-x" aria-label="Sil" onClick={() => remove(k.id)}>
                                            ×
                                          </button>
                                        ) : (
                                          <button className="btn" title="Onayı geri al: bilançodan çıkar, onay bekleyenlere döner" onClick={() => decide([k.id], "bekliyor")}>
                                            Onayı geri al
                                          </button>
                                        )}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </td>
                          </tr>
                        ) : null,
                      ];
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="empty">Açık girişimci alacağı yok.</div>
            )}
            <div className="f-actions">
              {closed > 0 ? (
                <button className="btn" onClick={() => setShowClosed(!showClosed)}>
                  {showClosed ? "Yalnız açık olanlar" : `Kapananları da göster (${closed})`}
                </button>
              ) : null}
              {data.reddedilen.length ? (
                <button className="btn" onClick={() => setShowRejected(!showRejected)}>
                  {showRejected ? "Borç değil denenleri gizle" : `Borç değil denenler (${data.reddedilen.reduce((n, s) => n + s.kayitlar.length, 0)})`}
                </button>
              ) : null}
            </div>
            {showRejected && data.reddedilen.length ? (
              <Pending title="Borç değil" sellers={data.reddedilen} scope={scope} onDecide={decide} rejected />
            ) : null}
          </>
        )}
      </div>
      {adding ? (
        <LoanForm
          ids={scopeIds(scope, meta)}
          kind={adding.kind}
          seller={adding.seller}
          known={data?.sellers ?? []}
          onClose={() => setAdding(null)}
          onSaved={() => {
            setAdding(null);
            changed();
          }}
        />
      ) : null}
    </section>
  );
}

/** Onay bekleyen (ya da borç değil denen) Rexven kayıtları, girişimci başına; satır
 * açılınca kayıt kayıt karar verilir. */
function Pending({
  title,
  sellers,
  scope,
  rejected,
  onDecide,
}: {
  title: string;
  sellers: LoanSeller[];
  scope: Scope;
  rejected?: boolean;
  onDecide: (ids: number[], status: "onayli" | "red" | "bekliyor") => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const count = sellers.reduce((n, s) => n + s.kayitlar.length, 0);
  const cols = scope === "all" ? 6 : 5;
  return (
    <div className="table-wrap">
      <h3 className="cp-sub">
        {title} · {count} kayıt · {sellers.length} girişimci
      </h3>
      {rejected ? null : <p className="muted fin-note">Onayla: bilanço ve vergiye girer. Borç değil: hiçbir tabloya girmez, aşağıdan geri alınabilir.</p>}
      <table className="board fin-table">
        <thead>
          <tr>
            <th>Girişimci</th>
            {scope === "all" ? <th>Şirket</th> : null}
            <th className="num">Borç</th>
            <th className="num">Düşüm</th>
            <th>Tarih</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {sellers.map((s) => {
            const id = s.key + s.company_id + s.currency;
            const expanded = open === id;
            const ids = s.kayitlar.map((k) => k.id);
            const days = s.kayitlar.map((k) => k.day);
            return [
              <tr key={id} className="clickable" onClick={() => setOpen(expanded ? null : id)}>
                <td>
                  {expanded ? "▾" : "▸"} {s.name}
                </td>
                {scope === "all" ? <td>{COMPANY_SHORT[s.company_id]}</td> : null}
                <td className="num">{money(s.verilen, s.currency)}</td>
                <td className="num">{money(s.odenen, s.currency)}</td>
                <td>{days[0] === days[days.length - 1] ? day(days[0]) : `${day(days[0])} – ${day(days[days.length - 1])}`}</td>
                <td className="num" onClick={(e) => e.stopPropagation()}>
                  {rejected ? (
                    <button className="btn" onClick={() => onDecide(ids, "bekliyor")}>
                      Geri al
                    </button>
                  ) : (
                    <>
                      <button className="btn" onClick={() => onDecide(ids, "red")}>
                        Borç değil
                      </button>{" "}
                      <button className="btn primary" onClick={() => onDecide(ids, "onayli")}>
                        Hepsini onayla
                      </button>
                    </>
                  )}
                </td>
              </tr>,
              expanded ? (
                <tr key={`${id}-detay`}>
                  <td colSpan={cols}>
                    <table className="board fin-table">
                      <tbody>
                        {s.kayitlar.map((k) => (
                          <tr key={k.id}>
                            <td>{day(k.day)}</td>
                            <td>{k.kind === "verilen" ? "Borç" : "Düşüm"}</td>
                            <td className="num">{money(k.amount, k.currency, 2)}</td>
                            <td>{k.note}</td>
                            <td className="muted">{rejected ? k.decided_by ?? "" : ""}</td>
                            <td className="num">
                              {rejected ? (
                                <button className="btn" onClick={() => onDecide([k.id], "bekliyor")}>
                                  Geri al
                                </button>
                              ) : (
                                <>
                                  <button className="btn" onClick={() => onDecide([k.id], "red")}>
                                    Borç değil
                                  </button>{" "}
                                  <button className="btn primary" onClick={() => onDecide([k.id], "onayli")}>
                                    Onayla
                                  </button>
                                </>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </td>
                </tr>
              ) : null,
            ];
          })}
        </tbody>
      </table>
    </div>
  );
}

function LoanForm({
  ids,
  kind: initial,
  seller,
  known,
  onClose,
  onSaved,
}: {
  ids: CompanyId[];
  kind: "verilen" | "odeme";
  seller?: LoanSeller;
  known: LoanSeller[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [kind, setKind] = useState(initial);
  const [company, setCompany] = useState<CompanyId>(seller?.company_id ?? (ids.includes("llc") ? "llc" : ids[0]));
  const [name, setName] = useState(seller?.name ?? "");
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState(seller?.currency ?? "USD");
  const [when, setWhen] = useState(istanbulToday());
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Listede olan bir girişimci seçilirse Rexven kaydıyla aynı satıra düşsün diye kimliği gönderilir
  const match = known.find((s) => s.name.trim().toLowerCase() === name.trim().toLowerCase() && s.company_id === company);
  // Ödemede girişimcinin bu para birimindeki açık borcu: "Tamamı ödendi" tutarı elle yazdırmadan kapatır
  const dueOpen =
    kind === "odeme" && match ? known.find((s) => s.key === match.key && s.company_id === company && s.currency === currency && s.acik > 0) : undefined;

  async function save(full?: LoanSeller) {
    setBusy(true);
    setErr(null);
    try {
      await api("/api/finance/loans", {
        method: "POST",
        body: JSON.stringify({
          company_id: company,
          name: name.trim(),
          seller_id: match?.seller_id ?? null,
          kind,
          amount: full ? full.acik : amount,
          currency,
          day: when,
          note: full && !note.trim() ? "tamamı ödendi" : note,
        }),
      });
      onSaved();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
      setBusy(false);
    }
  }

  return (
    <Modal title={kind === "verilen" ? "Borç ekle" : "Ödeme ekle"} onClose={onClose}>
      <div className="f-grid">
        <Field label="Tür">
          <select className="f-input" value={kind} onChange={(e) => setKind(e.target.value as "verilen" | "odeme")}>
            <option value="verilen">Borç verildi (alacak artar)</option>
            <option value="odeme">Ödeme alındı / düşüldü (alacak azalır)</option>
          </select>
        </Field>
        {ids.length > 1 ? (
          <Field label="Şirket">
            <select className="f-input" value={company} onChange={(e) => setCompany(e.target.value as CompanyId)}>
              {ids.map((id) => (
                <option key={id} value={id}>
                  {COMPANY_SHORT[id]}
                </option>
              ))}
            </select>
          </Field>
        ) : null}
        <Field label="Girişimci" hint={match ? "listedeki girişimciyle birleşir" : "yeni ad: panel dışı borç olarak ayrı satır"}>
          <input className="f-input" list="loan-sellers" value={name} onChange={(e) => setName(e.target.value)} />
          <datalist id="loan-sellers">
            {known.map((s) => (
              <option key={s.key + s.company_id} value={s.name} />
            ))}
          </datalist>
        </Field>
        <Field label="Tutar">
          <input className="f-input num" type="number" step="0.01" min="0" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </Field>
        <Field label="Para birimi">
          <select className="f-input" value={currency} onChange={(e) => setCurrency(e.target.value)}>
            {["USD", "TRY", "EUR"].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </Field>
        <Field label="Tarih">
          <input className="f-input" type="date" value={when} onChange={(e) => setWhen(e.target.value)} />
        </Field>
        <Field label="Not">
          <input className="f-input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="ör. elden verildi, havaleyle ödedi" />
        </Field>
      </div>
      {err ? <div className="banner">{err}</div> : null}
      <div className="f-actions">
        <div className="spacer" />
        <button className="btn" onClick={onClose}>
          Vazgeç
        </button>
        {dueOpen ? (
          <button className="btn" disabled={busy || !when} onClick={() => save(dueOpen)} title="Açık borcun tamamı düşülür">
            Tamamı ödendi · {money(dueOpen.acik, dueOpen.currency, 2)}
          </button>
        ) : null}
        <button className="btn primary" disabled={busy || !name.trim() || !(Number(amount) > 0) || !when} onClick={() => save()}>
          Kaydet
        </button>
      </div>
    </Modal>
  );
}
