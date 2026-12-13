import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import { StatTile } from "../components/StatTile";
import { RulesCard, UncategorizedCard } from "./CategoryRules";
import { MonthlyFlowChart } from "./charts";
import { COMPANY_SHORT, day, money, short, usd } from "./format";
import type { CompanyId, Flows, Meta, Tx } from "./types";
import { CategoryOptions, CompanyTag, FxNote, linkParams, Loading, useFin, type TabProps } from "./ui";

type Kind = "all" | "in" | "out" | "transfer";
const KINDS: { key: Kind; label: string }[] = [
  { key: "all", label: "Tümü" },
  { key: "in", label: "Giriş" },
  { key: "out", label: "Çıkış" },
  { key: "transfer", label: "Transfer" },
];
const PAGE = 100;

export function FlowsTab({ scope, start, end, meta, tick }: TabProps) {
  const [kind, setKind] = useState<Kind>(() => (KINDS.find((k) => k.key === linkParams().get("tur"))?.key ?? "all"));
  const [category, setCategory] = useState<string>(() => linkParams().get("kategori") ?? "");
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [local, setLocal] = useState(0);
  const [note, setNote] = useState<string | null>(null);
  // Kategori değişikliği sonrası tüm kartlar yeniden çekilir; kısa bilgi notu gösterilir
  const changed = (text?: string) => {
    setLocal((n) => n + 1);
    if (text) setNote(text);
  };

  // Arama kutusu yazarken her tuşta istek atmasın
  useEffect(() => {
    const t = window.setTimeout(() => setQ(query.trim()), 300);
    return () => window.clearTimeout(t);
  }, [query]);
  useEffect(() => setLimit(PAGE), [scope, start, end, kind, category, q]);

  // Gelir tablosundan kategoriye tıklanarak gelindiyse liste bir kez görünür alana kaydırılır
  const jump = useRef(linkParams().has("kategori"));
  const list = useRef<HTMLElement>(null);

  const params = new URLSearchParams({ company: scope, start, end, kind, limit: String(limit) });
  if (category) params.set("category", category);
  if (q) params.set("q", q);
  const { data, error } = useFin<Flows>(`/api/finance/flows?${params}`, tick + local);
  useEffect(() => {
    if (data && jump.current) {
      jump.current = false;
      list.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [data]);
  if (!data) return <Loading error={error} />;

  return (
    <>
      <FxNote missing={data.missing_fx} />
      <div className="tiles fin-tiles">
        <StatTile label="Giriş" value={short(data.totals.in)} expected="transferler hariç" />
        <StatTile label="Çıkış" value={short(data.totals.out)} expected="transferler hariç" />
        <StatTile label="Net" value={short(data.totals.net)} tone={data.totals.net >= 0 ? "good" : "critical"} badge={data.totals.net >= 0 ? "pozitif" : "negatif"} expected={`${data.months.length} ay`} />
        <StatTile label="Hareket" value={data.total} expected="seçili filtreyle" />
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-head">
            <h2>Aylık giriş ve çıkış</h2>
            <span className="hint">USD · işlem tarihindeki kurla · şirketler arası hariç</span>
          </div>
          <div className="card-body">
            <MonthlyFlowChart months={data.months} />
          </div>
        </section>
        <section className="card">
          <div className="card-head">
            <h2>Kategori kırılımı</h2>
            <span className="hint">tıklayınca listeyi süzer</span>
          </div>
          <div className="card-body">
            {data.categories.length ? (
              <div className="table-wrap fin-cat-scroll">
              <table className="board fin-table fin-cat-table">
                <thead>
                  <tr>
                    <th>Kategori</th>
                    <th className="num">Giriş</th>
                    <th className="num">Çıkış</th>
                  </tr>
                </thead>
                <tbody>
                  {data.categories.map((c) => {
                    const key = c.id ?? "_none";
                    return (
                      <tr key={key} className={category === key ? "picked" : undefined} onClick={() => setCategory(category === key ? "" : key)} style={{ cursor: "pointer" }}>
                        <td>
                          {c.name} <span className="muted">· {c.count}</span>
                        </td>
                        <td className="num">{c.in ? short(c.in) : "—"}</td>
                        <td className="num">{c.out ? short(c.out) : "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              </div>
            ) : (
              <div className="empty">Veri yetersiz.</div>
            )}
          </div>
        </section>
      </div>

      {note ? (
        <div className="banner fin-ok fin-note-bar">
          <span>{note}</span>
          <button className="btn sm link-x" onClick={() => setNote(null)} aria-label="Kapat">
            ×
          </button>
        </div>
      ) : null}

      <UncategorizedCard scope={scope} start={start} end={end} meta={meta} tick={tick + local} onChanged={changed} />
      <RulesCard meta={meta} tick={tick + local} onChanged={changed} />

      <section className="card" ref={list}>
        <div className="card-head">
          <h2>Hareketler</h2>
          <div className="controls">
            <div className="chips" role="group" aria-label="Tür">
              {KINDS.map((k) => (
                <button key={k.key} className={`chip${kind === k.key ? " on" : ""}`} aria-pressed={kind === k.key} onClick={() => setKind(k.key)}>
                  {k.label}
                </button>
              ))}
            </div>
            {category ? (
              <button className="chip on" onClick={() => setCategory("")} title="Kategori süzgecini kaldır">
                {category === "_none" ? "Kategorisiz" : (meta.categories.find((c) => c.id === category)?.name ?? category)} ×
              </button>
            ) : null}
            <input className="f-input" type="search" placeholder="Açıklama veya karşı taraf" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Ara" />
          </div>
        </div>
        <div className="card-body">
          <TxTable rows={data.transactions} meta={meta} editable onChanged={changed} />
          {data.total > data.transactions.length ? (
            <div className="fin-more">
              <button className="btn" onClick={() => setLimit(limit + PAGE)}>
                Daha fazla ({data.total - data.transactions.length})
              </button>
            </div>
          ) : null}
        </div>
      </section>
    </>
  );
}

/** Hareket tablosu. editable: kategori ve şirketler arası işareti düzeltilebilir. */
export function TxTable({ rows, meta, editable, onChanged }: { rows: Tx[]; meta: Meta; editable?: boolean; onChanged?: (note?: string) => void }) {
  if (!rows.length) return <div className="empty">Hareket yok.</div>;
  return (
    <div className="table-wrap">
      <table className="board fin-table">
        <thead>
          <tr>
            <th>Tarih</th>
            <th>Şirket</th>
            <th>Hesap</th>
            <th>Açıklama</th>
            <th className="num">Tutar</th>
            <th className="num">USD</th>
            <th>Kategori</th>
            <th>Şirketler arası</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => (
            <TxRow key={t.id} t={t} meta={meta} editable={editable} onChanged={onChanged} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TxRow({ t, meta, editable, onChanged }: { t: Tx; meta: Meta; editable?: boolean; onChanged?: (note?: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const others = meta.companies.filter((c) => c.id !== t.company_id);

  async function save(body: Record<string, unknown>) {
    setBusy(true);
    setErr(null);
    try {
      const r = await api<{ similar?: number }>(`/api/finance/transactions/${t.id}`, { method: "PATCH", body: JSON.stringify(body) });
      const who = t.counterparty || t.description;
      onChanged?.(r.similar ? `${who}: aynı karşı taraftan ${r.similar} hareket daha kategorilendi, sonrakiler de otomatik.` : undefined);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
    } finally {
      setBusy(false);
    }
  }

  return (
    <tr style={{ opacity: busy ? 0.5 : 1 }}>
      <td>{day(t.booked_at)}</td>
      <td>
        <CompanyTag id={t.company_id} />
      </td>
      <td className="muted">{t.account}</td>
      <td className="fin-desc" title={t.counterparty ? `${t.description} · ${t.counterparty}` : t.description}>
        {t.description || <span className="muted">—</span>}
        {t.counterparty && t.counterparty !== t.description ? <div className="sub">{t.counterparty}</div> : null}
        {err ? <div className="warn-text">{err}</div> : null}
      </td>
      <td className={`num${t.amount > 0 ? " fin-pos" : ""}`}>{money(t.amount, t.currency, 2)}</td>
      <td className="num muted">{usd(t.amount_usd)}</td>
      <td>
        {editable ? (
          <select className="f-input sm" value={t.category_id ?? ""} disabled={busy} onChange={(e) => save({ category_id: e.target.value || null })} aria-label="Kategori">
            <option value="">Kategorisiz</option>
            <CategoryOptions meta={meta} direction={t.amount > 0 ? "in" : "out"} intercompany />
          </select>
        ) : (
          (meta.categories.find((c) => c.id === t.category_id)?.name ?? "Kategorisiz")
        )}
        {t.edited ? <span className="muted fin-edited" title="Elle düzeltildi; senkron değiştirmez"> · elle</span> : null}
      </td>
      <td>
        {editable ? (
          <select
            className="f-input sm"
            value={t.counterparty_company_id ?? ""}
            disabled={busy}
            onChange={(e) => save({ counterparty_company_id: (e.target.value || null) as CompanyId | null })}
            aria-label="Karşı şirket"
          >
            <option value="">—</option>
            {others.map((c) => (
              <option key={c.id} value={c.id}>
                {COMPANY_SHORT[c.id]}
              </option>
            ))}
          </select>
        ) : t.counterparty_company_id ? (
          <CompanyTag id={t.counterparty_company_id} />
        ) : (
          "—"
        )}
      </td>
    </tr>
  );
}
