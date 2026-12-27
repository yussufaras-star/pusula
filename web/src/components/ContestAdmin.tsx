import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { api, ApiError } from "../api";
import { Field, Modal } from "../finance/ui";
import type { ContestAdminPayload, ContestDef, ContestTeamDef } from "../types";

const RENK_ADI: Record<string, string> = {
  altin: "Altın",
  mor: "Mor",
  mavi: "Mavi",
  yesil: "Yeşil",
  kirmizi: "Kırmızı",
  turkuaz: "Turkuaz",
};
const IKONLAR = ["🦅", "🚀", "🦁", "🐺", "🐉", "⚡", "🔥", "🦈", "🐯", "🏴‍☠️"];

const monthFmt = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" });
const monthName = (m: string) => monthFmt.format(new Date(`${m}-01T00:00:00Z`));

function thisMonth(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul" }).format(new Date()).slice(0, 7);
}

function blankTeam(renk: string): ContestTeamDef {
  return { ad: "", ikon: "", slogan: "", renk, uyeler: [] };
}

function blank(renkler: string[]): Omit<ContestDef, "month"> {
  return { ad: "", odul: "", takimlar: [blankTeam(renkler[0]), blankTeam(renkler[1])] };
}

/** Yönetici: ayın yarışmasını kurar, değiştirir, siler. Kayıt anında Canlı panelde görünür.
 *  Puan kuralı sabit (prim kartında sayılan adet, takım toplamı); burada yalnız oyun tanımı. */
export function ContestAdmin({
  initialMonth,
  onClose,
  onSaved,
}: {
  initialMonth?: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [data, setData] = useState<ContestAdminPayload | null>(null);
  const [month, setMonth] = useState(initialMonth ?? thisMonth());
  const [draft, setDraft] = useState<Omit<ContestDef, "month"> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function load(keep?: string) {
    try {
      const payload = await api<ContestAdminPayload>("/api/contests");
      setData(payload);
      pick(keep ?? month, payload);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bağlantı hatası");
    }
  }

  function pick(m: string, payload = data) {
    if (!payload) return;
    setMonth(m);
    setError(null);
    const found = payload.yarismalar.find((y) => y.month === m);
    setDraft(found ? structuredClone({ ad: found.ad, odul: found.odul, takimlar: found.takimlar }) : blank(payload.renkler));
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const exists = !!data?.yarismalar.some((y) => y.month === month);

  function setTeam(i: number, patch: Partial<ContestTeamDef>) {
    setDraft((d) => d && { ...d, takimlar: d.takimlar.map((t, j) => (j === i ? { ...t, ...patch } : t)) });
  }

  function toggleMember(i: number, repId: string, fullName: string) {
    const team = draft!.takimlar[i];
    const has = team.uyeler.some((m) => m.rep_id === repId);
    setTeam(i, {
      uyeler: has ? team.uyeler.filter((m) => m.rep_id !== repId) : [...team.uyeler, { rep_id: repId, ad: fullName.split(" ")[0] }],
      // Takımdan çıkan kişi sorumluysa sorumluluk boşalır.
      sorumlu: has && team.sorumlu === repId ? "" : team.sorumlu,
    });
  }

  function addTeam() {
    if (!data || !draft) return;
    const used = new Set(draft.takimlar.map((t) => t.renk));
    const renk = data.renkler.find((r) => !used.has(r)) ?? data.renkler[0];
    setDraft({ ...draft, takimlar: [...draft.takimlar, blankTeam(renk)] });
  }

  async function save() {
    if (!draft) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api(`/api/contests/${month}`, { method: "PUT", body: JSON.stringify(draft) });
      setNotice(`${monthName(month)} yarışması kaydedildi; Canlı panelde görünüyor.`);
      onSaved();
      await load(month);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bağlantı hatası");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!window.confirm(`${monthName(month)} yarışması silinsin mi? Kart temsilcilerin panelinden kalkar.`)) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/contests/${month}`, { method: "DELETE" });
      setNotice(`${monthName(month)} yarışması silindi.`);
      onSaved();
      await load(month);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bağlantı hatası");
    } finally {
      setBusy(false);
    }
  }

  const owner = new Map<string, number>();
  draft?.takimlar.forEach((t, i) => t.uyeler.forEach((m) => owner.set(m.rep_id, i)));

  return createPortal(
    <Modal title="Yarışmaları yönet" onClose={onClose} wide>
      {!data || !draft ? (
        error ? <div className="banner error">{error}</div> : <div className="skeleton" />
      ) : (
        <div className="cta-form">
          <div className="cta-months">
            {data.yarismalar.map((y) => (
              <button
                key={y.month}
                className={`btn sm${y.month === month ? " primary" : ""}`}
                onClick={() => pick(y.month)}
                title={y.ad}
              >
                {monthName(y.month)}
              </button>
            ))}
            <label className="cta-new">
              Ay seç
              <input type="month" className="f-input sm" value={month} onChange={(e) => e.target.value && pick(e.target.value)} />
            </label>
          </div>

          <p className="muted cta-note">
            {exists ? `${monthName(month)} yarışmasını düzenliyorsun.` : `${monthName(month)} için yeni yarışma.`} Puan: prim kartında
            sayılan satış adedi (Premium, Plus, Premium-Kamp), takım puanı üyelerin toplamı.
          </p>

          <div className="f-grid">
            <Field label="Yarışma adı">
              <input className="f-input" value={draft.ad} maxLength={60} placeholder="Ocak Savaşı" onChange={(e) => setDraft({ ...draft, ad: e.target.value })} />
            </Field>
            <Field label="Ödül">
              <input className="f-input" value={draft.odul} maxLength={80} placeholder="Büyük Ödül" onChange={(e) => setDraft({ ...draft, odul: e.target.value })} />
            </Field>
          </div>

          {draft.takimlar.map((t, i) => (
            <div key={i} className={`cta-team ct-team-${t.renk}`}>
              <div className="cta-team-head">
                <b>{i + 1}. takım</b>
                {draft.takimlar.length > data.en_az ? (
                  <button className="btn sm" onClick={() => setDraft({ ...draft, takimlar: draft.takimlar.filter((_, j) => j !== i) })}>
                    Takımı çıkar
                  </button>
                ) : null}
              </div>
              <div className="f-grid">
                <Field label="Takım adı">
                  <input className="f-input" value={t.ad} maxLength={40} placeholder="Kartallar" onChange={(e) => setTeam(i, { ad: e.target.value })} />
                </Field>
                <Field label="Slogan (isteğe bağlı)">
                  <input className="f-input" value={t.slogan} maxLength={80} onChange={(e) => setTeam(i, { slogan: e.target.value })} />
                </Field>
              </div>
              <div className="cta-row">
                <span className="cta-label">İkon</span>
                <input className="f-input sm cta-icon" value={t.ikon} maxLength={8} placeholder="🏁" onChange={(e) => setTeam(i, { ikon: e.target.value })} />
                {IKONLAR.map((ic) => (
                  <button key={ic} className={`cta-pick${t.ikon === ic ? " on" : ""}`} onClick={() => setTeam(i, { ikon: ic })}>
                    {ic}
                  </button>
                ))}
              </div>
              <div className="cta-row">
                <span className="cta-label">Renk</span>
                {data.renkler.map((r) => (
                  <button
                    key={r}
                    className={`cta-swatch ct-team-${r}${t.renk === r ? " on" : ""}`}
                    title={RENK_ADI[r] ?? r}
                    aria-label={RENK_ADI[r] ?? r}
                    onClick={() => setTeam(i, { renk: r })}
                  />
                ))}
              </div>
              <div className="cta-row cta-reps">
                <span className="cta-label">Kişiler</span>
                {data.temsilciler.map((r) => {
                  const where = owner.get(r.rep_id);
                  const mine = where === i;
                  const taken = where !== undefined && !mine;
                  return (
                    <button
                      key={r.rep_id}
                      className={`cta-rep${mine ? " on" : ""}`}
                      disabled={taken}
                      title={taken ? `${draft.takimlar[where!].ad || `${where! + 1}. takım`} takımında` : undefined}
                      onClick={() => toggleMember(i, r.rep_id, r.full_name)}
                    >
                      {r.full_name}
                    </button>
                  );
                })}
              </div>
              {t.uyeler.length ? (
                <div className="cta-row">
                  <span className="cta-label">Ekip sorumlusu</span>
                  {t.uyeler.map((m) => (
                    <button
                      key={m.rep_id}
                      className={`chip${t.sorumlu === m.rep_id ? " on" : ""}`}
                      aria-pressed={t.sorumlu === m.rep_id}
                      onClick={() => setTeam(i, { sorumlu: t.sorumlu === m.rep_id ? "" : m.rep_id })}
                    >
                      {m.ad || m.rep_id}
                    </button>
                  ))}
                </div>
              ) : null}
              {t.uyeler.length ? (
                <div className="cta-row">
                  <span className="cta-label">Kartta görünen ad</span>
                  {t.uyeler.map((m, k) => (
                    <input
                      key={m.rep_id}
                      className="f-input sm cta-shown"
                      value={m.ad}
                      maxLength={30}
                      onChange={(e) => setTeam(i, { uyeler: t.uyeler.map((x, j) => (j === k ? { ...x, ad: e.target.value } : x)) })}
                    />
                  ))}
                </div>
              ) : null}
            </div>
          ))}

          {draft.takimlar.length < data.en_fazla ? (
            <button className="btn" onClick={addTeam}>
              + Takım ekle
            </button>
          ) : null}

          {error ? <div className="banner error">{error}</div> : null}
          {notice ? <div className="banner ok">{notice}</div> : null}

          <div className="f-actions">
            <button className="btn primary" disabled={busy} onClick={save}>
              {busy ? "Kaydediliyor…" : exists ? "Değişiklikleri kaydet" : "Yarışmayı kur"}
            </button>
            {exists ? (
              <button className="btn danger" disabled={busy} onClick={remove}>
                Yarışmayı sil
              </button>
            ) : null}
            <button className="btn" onClick={onClose}>
              Kapat
            </button>
          </div>
        </div>
      )}
    </Modal>,
    document.body,
  );
}
