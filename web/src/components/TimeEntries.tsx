import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { clock, minutes } from "../format";
import type { PendingTimeEntry, TimeEntry, TimeEntryKind, TimeEntryStatus } from "../types";

const KIND_LABEL: Record<TimeEntryKind, string> = {
  mola: "Mola",
  egitim: "Eğitim",
  kesinti: "Kesinti",
  telafi: "Telafi",
};

/** Formda türün altında görünen açıklama (pusula.time_entries kararlarıyla aynı). */
const KIND_HINT: Record<TimeEntryKind, string> = {
  mola: "Onaysız geçer. Girdiğin mola otomatik molanın yerine geçer; günde 1 sa 15 dk'yı aşan kısım kayıp sayılır.",
  egitim: "Onaya gider. Onaylanınca bu süre doluluk hesabından düşülür.",
  kesinti: "Elektrik, internet, sistem. Onaya gider; kayıp zaman olarak kalır ama şeritte sebebiyle ayrıca görünür.",
  telafi:
    "Mesai dışında çalıştığın süre. Çalıştığın gün ve saati gir, hangi günün kaybını kapatacağını seç (aynı hafta). Onaya gider; o aralıkta ölçülen arama/toplantı/WhatsApp/CRM süresi kadar sayılır.",
};

const STATUS_LABEL: Record<TimeEntryStatus, string> = {
  bekliyor: "Onay bekliyor",
  onayli: "Onaylandı",
  reddedildi: "Reddedildi",
};

const DAY_NAMES = ["Paz", "Pzt", "Sal", "Çar", "Per", "Cum", "Cmt"];

function dayLabel(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  return `${DAY_NAMES[d.getUTCDay()]} ${iso.slice(8, 10)}.${iso.slice(5, 7)}`;
}

/** Telafinin kapatabileceği günler: haftanın pazartesisinden kayıt gününe, pazar hariç (en yeni önce). */
function makeupDays(day: string): string[] {
  const d = new Date(`${day}T12:00:00Z`);
  const back = (d.getUTCDay() + 6) % 7;
  const out: string[] = [];
  for (let i = back; i >= 0; i--) {
    const x = new Date(d.getTime() - i * 86_400_000);
    if (x.getUTCDay() !== 0) out.push(x.toISOString().slice(0, 10));
  }
  return out.reverse();
}

function defaults(kind: TimeEntryKind): [string, string] {
  return kind === "telafi" ? ["18:00", "19:00"] : ["12:00", "13:00"];
}

/** Temsilcinin kendi zaman kayıtları: liste ve ekleme formu. */
export function TimeEntryCard({ entries, day, onChange }: { entries: TimeEntry[]; day: string; onChange: () => void }) {
  const [kind, setKind] = useState<TimeEntryKind>("mola");
  const [start, setStart] = useState("12:00");
  const [end, setEnd] = useState("13:00");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const targets = makeupDays(day);
  const [forDay, setForDay] = useState(targets[0] ?? day);
  useEffect(() => setForDay(makeupDays(day)[0] ?? day), [day]);

  function pick(next: TimeEntryKind) {
    setKind(next);
    const [s, e] = defaults(next);
    setStart(s);
    setEnd(e);
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const for_day = kind === "telafi" ? forDay : null;
      await api("/api/time-entries", { method: "POST", body: JSON.stringify({ kind, day, start, end, note, for_day }) });
      setNote("");
      onChange();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Kaydedilemedi");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: number) {
    await api(`/api/time-entries/${id}`, { method: "DELETE" }).catch(() => undefined);
    onChange();
  }

  const sorted = [...entries].sort((a, b) => a.start.localeCompare(b.start));

  return (
    <div className="te">
      {sorted.length ? (
        <ul className="te-list">
          {sorted.map((e) => (
            <li key={e.id} className={`te-item ${e.status}`}>
              <span className="te-kind">{KIND_LABEL[e.kind]}</span>
              <span>
                {clock(e.start)}–{clock(e.end)} <span className="muted">{minutes(e.minutes)}</span>
              </span>
              {e.for_day ? <span>→ {dayLabel(e.for_day)} kaybı için</span> : null}
              {e.note ? <span className="muted te-note">{e.note}</span> : null}
              <span className={`te-status ${e.status}`}>
                {STATUS_LABEL[e.status]}
                {e.kind === "telafi" && e.status === "onayli" && e.credited_min !== null
                  ? ` · ${minutes(e.credited_min)} sayıldı`
                  : ""}
              </span>
              {e.status === "bekliyor" || e.kind === "mola" ? (
                <button className="link-btn" aria-label="Kaydı sil" onClick={() => remove(e.id)}>
                  sil
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : (
        <div className="muted te-empty">Bu gün için kayıt yok. Mola girmezsen günün en uzun boşluklarından 1 sa 15 dk otomatik düşülür.</div>
      )}
      <div className="te-form">
        <div className="te-kinds" role="radiogroup" aria-label="Kayıt türü">
          {(Object.keys(KIND_LABEL) as TimeEntryKind[]).map((k) => (
            <button
              key={k}
              role="radio"
              aria-checked={kind === k}
              className={`te-chip${kind === k ? " on" : ""}`}
              onClick={() => pick(k)}
            >
              {KIND_LABEL[k]}
            </button>
          ))}
        </div>
        <div className="te-fields">
          <label>
            <span className="muted">Başlangıç</span>
            <input type="time" value={start} onChange={(e) => setStart(e.target.value)} />
          </label>
          <label>
            <span className="muted">Bitiş</span>
            <input type="time" value={end} onChange={(e) => setEnd(e.target.value)} />
          </label>
          {kind === "telafi" ? (
            <label>
              <span className="muted">Kapatacağı gün</span>
              <select value={forDay} onChange={(e) => setForDay(e.target.value)}>
                {targets.map((t) => (
                  <option key={t} value={t}>
                    {t === day ? `Aynı gün (${dayLabel(t)})` : dayLabel(t)}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label className="te-note-field">
            <span className="muted">Not</span>
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={120}
              placeholder={kind === "kesinti" ? "ör. elektrik kesildi" : kind === "egitim" ? "ör. ürün eğitimi" : "isteğe bağlı"}
            />
          </label>
          <button className="btn primary" onClick={save} disabled={busy}>
            {busy ? "kaydediliyor…" : "Ekle"}
          </button>
        </div>
        <div className="muted te-hint">{KIND_HINT[kind]}</div>
        {error ? <div className="warn-text">{error}</div> : null}
      </div>
    </div>
  );
}

/** Yöneticiye onay bekleyen kayıtlar; Cliq'teki bağlantıyla aynı kararı verir. */
export function PendingTimeEntries({ onDecide }: { onDecide: () => void }) {
  const [items, setItems] = useState<PendingTimeEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<PendingTimeEntry[]>("/api/time-entries/pending")
      .then(setItems)
      .catch(() => setItems([]));
  }, []);

  useEffect(load, [load]);

  async function decide(id: number, approve: boolean) {
    setError(null);
    await api(`/api/time-entries/${id}/decision`, { method: "POST", body: JSON.stringify({ approve }) }).catch(
      (err) => setError(err instanceof Error ? err.message : "Karar kaydedilemedi"),
    );
    load();
    onDecide();
  }

  if (!items?.length) return null;

  return (
    <section className="card">
      <div className="card-head">
        <h2>Onay bekleyen zaman kayıtları</h2>
        <span className="hint">eğitim, kesinti ve telafi · telafi ölçülen dolu süre kadar sayılır</span>
      </div>
      <div className="card-body">
        <ul className="te-list">
          {items.map((e) => (
            <li key={e.id} className="te-item bekliyor">
              <span className="name">{e.name}</span>
              <span className="te-kind">{KIND_LABEL[e.kind]}</span>
              <span>
                {e.day.slice(8, 10)}.{e.day.slice(5, 7)} {clock(e.start)}–{clock(e.end)}{" "}
                <span className="muted">{minutes(e.minutes)}</span>
              </span>
              {e.for_day ? <span>→ {dayLabel(e.for_day)} kaybı için</span> : null}
              {e.note ? <span className="muted te-note">{e.note}</span> : null}
              {e.olcum ? (
                <span
                  className={e.olcum.complete ? undefined : "muted"}
                  title={`${e.olcum.arama} arama · ${e.olcum.whatsapp} WhatsApp · ${e.olcum.toplanti} toplantı · ${e.olcum.crm} CRM işlemi`}
                >
                  {e.olcum.complete
                    ? `ölçülen ${minutes(e.olcum.dolu_dk)} / ${minutes(e.minutes)} · ${e.olcum.arama} arama → ${minutes(e.olcum.sayilacak_dk)} sayılır`
                    : "veri henüz gelmedi · sabahki senkrondan sonra onaylanır"}
                </span>
              ) : null}
              <span className="te-actions">
                <button
                  className="btn primary sm"
                  disabled={e.olcum ? !e.olcum.complete : false}
                  onClick={() => decide(e.id, true)}
                >
                  Onayla
                </button>
                <button className="btn sm" onClick={() => decide(e.id, false)}>
                  Reddet
                </button>
              </span>
            </li>
          ))}
        </ul>
        {error ? <div className="warn-text">{error}</div> : null}
      </div>
    </section>
  );
}
