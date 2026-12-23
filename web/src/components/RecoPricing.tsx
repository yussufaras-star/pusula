import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { api, ApiError } from "../api";
import { Field, Modal } from "../finance/ui";
import type { RecoPricing as Pricing, RecoTier } from "../types";

const PACKAGES: { key: keyof Pricing["markup"]; label: string }[] = [
  { key: "freemium", label: "Freemium payı (%)" },
  { key: "plus", label: "Plus payı (%)" },
  { key: "premium", label: "Premium payı (%)" },
];

type Draft = { tiers: { ust: string; indirim: string; tutar: string }[]; markup: Record<keyof Pricing["markup"], string> };

const EMPTY: Draft = { tiers: [{ ust: "", indirim: "", tutar: "" }], markup: { freemium: "", plus: "", premium: "" } };

function toDraft(p: Pricing | null): Draft {
  if (!p) return EMPTY;
  return {
    tiers: p.tiers.map((t: RecoTier) => ({ ust: String(t.ust), indirim: String(t.indirim), tutar: String(t.tutar) })),
    markup: {
      freemium: String(Math.round(p.markup.freemium * 1000) / 10),
      plus: String(Math.round(p.markup.plus * 1000) / 10),
      premium: String(Math.round(p.markup.premium * 1000) / 10),
    },
  };
}

const n = (v: string) => Number(v.replace(/\./g, "").replace(",", "."));

/** Yenileme teklif kademeleri ve paket payları: kodda değil veritabanında, yönetici buradan girer. */
export function RecoPricing({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<{ fiyat: Pricing | null }>("/api/reco/fiyat")
      .then((r) => setDraft(toDraft(r.fiyat)))
      .catch((err) => setError(err instanceof ApiError ? err.message : "Bağlantı hatası"));
  }, []);

  const setTier = (i: number, patch: Partial<Draft["tiers"][number]>) =>
    draft && setDraft({ ...draft, tiers: draft.tiers.map((t, j) => (j === i ? { ...t, ...patch } : t)) });

  async function save() {
    if (!draft) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/reco/fiyat", {
        method: "PUT",
        body: JSON.stringify({
          tiers: draft.tiers.map((t) => ({ ust: n(t.ust), indirim: n(t.indirim), tutar: n(t.tutar) })),
          markup: Object.fromEntries(PACKAGES.map((p) => [p.key, n(draft.markup[p.key]) / 100])),
        }),
      });
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bağlantı hatası");
    } finally {
      setBusy(false);
    }
  }

  return createPortal(
    <Modal title="Yenileme fiyatları" onClose={onClose} wide>
      {!draft ? (
        error ? <div className="banner error">{error}</div> : <div className="skeleton" />
      ) : (
        <div className="cta-form">
          <p className="muted cta-note">
            Son 1 yıllık satışa göre yenileme teklifi: müşteri, satışının sığdığı ilk kademenin tutarını görür. Son kademenin
            üstü "özel" görünür. Fiyat değişince buradan güncelle; liste hemen yeni fiyatla hesaplanır.
          </p>
          {draft.tiers.map((t, i) => (
            <div key={i} className="f-grid">
              <Field label={`${i + 1}. kademe · satış üst sınırı`}>
                <input className="f-input" inputMode="numeric" value={t.ust} onChange={(e) => setTier(i, { ust: e.target.value })} />
              </Field>
              <Field label="İndirim (%)">
                <input className="f-input" inputMode="numeric" value={t.indirim} onChange={(e) => setTier(i, { indirim: e.target.value })} />
              </Field>
              <Field label="Yenileme tutarı (TL)">
                <input className="f-input" inputMode="numeric" value={t.tutar} onChange={(e) => setTier(i, { tutar: e.target.value })} />
              </Field>
              {draft.tiers.length > 1 ? (
                <button className="btn sm" onClick={() => setDraft({ ...draft, tiers: draft.tiers.filter((_, j) => j !== i) })}>
                  Kademeyi çıkar
                </button>
              ) : null}
            </div>
          ))}
          <button className="btn sm" onClick={() => setDraft({ ...draft, tiers: [...draft.tiers, { ust: "", indirim: "", tutar: "" }] })}>
            Kademe ekle
          </button>
          <p className="muted cta-note">Üretici maliyetinin üstüne pakete göre pay. Premium avantajı bu payların farkından hesaplanır.</p>
          <div className="f-grid">
            {PACKAGES.map((p) => (
              <Field key={p.key} label={p.label}>
                <input
                  className="f-input"
                  inputMode="decimal"
                  value={draft.markup[p.key]}
                  onChange={(e) => setDraft({ ...draft, markup: { ...draft.markup, [p.key]: e.target.value } })}
                />
              </Field>
            ))}
          </div>
          {error ? <div className="banner error">{error}</div> : null}
          <div className="cta-row">
            <button className="btn primary" disabled={busy} onClick={save}>
              {busy ? "Kaydediliyor…" : "Kaydet"}
            </button>
            <button className="btn" onClick={onClose}>
              Vazgeç
            </button>
          </div>
        </div>
      )}
    </Modal>,
    document.body,
  );
}
