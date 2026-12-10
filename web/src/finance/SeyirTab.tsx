import { useState } from "react";

import { api, ApiError } from "../api";
import { addDays, dayS, when } from "./format";
import type { Seyir, SeyirCadence, SeyirCalendar, SeyirHoliday, SeyirStop, SeyirTask } from "./types";
import { Field, Loading, Modal, useFin } from "./ui";

// Finans operasyonunun tekrar eden işleri: bugün yapılacaklar, ayın rotası, iş listesi.
// Renk = sinyal: yapılan yeşil, geciken kırmızı, yaklaşan nötr; indigo yalnız işaretleme.

const WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"];
const CADENCE_LABEL: Record<SeyirCadence, string> = { aylik: "Aylık", haftalik: "Haftalık", gunluk: "Her iş günü" };
const CALENDAR_LABEL: Record<SeyirCalendar, string> = {
  tr: "Türkiye",
  us: "ABD bankası (Mercury, USD transfer)",
  "tr+us": "Türkiye ve ABD",
};
const REGION: Record<SeyirHoliday["region"], string> = { tr: "TR", us: "ABD" };
const EARLY_DAYS = 7; // sunucu da bu kadar erken işaretlemeye izin verir

const longDay = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", weekday: "long", timeZone: "UTC" });
const monthLong = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" });
const weekdayShort = new Intl.DateTimeFormat("tr-TR", { weekday: "short", timeZone: "UTC" });
const utc = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00:00Z`);

// "ayın 10'u": iyelik eki sayının okunuşunun son sesine göre (on → onu, yirmi → yirmisi)
const ONES = ["", "i", "si", "ü", "ü", "i", "sı", "si", "i", "u"];
const TENS = ["", "u", "si", "u"];
const ofMonth = (n: number) => `${n}'${n % 10 ? ONES[n % 10] : TENS[Math.floor(n / 10)]}`;

export function rhythm(t: SeyirTask): string {
  if (t.cadence === "gunluk") return "Her iş günü";
  if (t.cadence === "haftalik") return `Her ${WEEKDAYS[(t.day_from ?? 1) - 1]}`;
  return t.day_to ? `Her ay ${t.day_from}–${t.day_to} arası` : `Her ayın ${ofMonth(t.day_from ?? 1)}`;
}

function shiftMonth(ym: string, n: number): string {
  const d = utc(`${ym}-01`);
  d.setUTCMonth(d.getUTCMonth() + n);
  return d.toISOString().slice(0, 7);
}

const person = (email: string | null) => (email ? email.split("@")[0].split(".")[0].replace(/^./, (c) => c.toUpperCase()) : null);

export function SeyirTab({ tick }: { tick: number }) {
  const [local, setLocal] = useState(0);
  const [ym, setYm] = useState<string | null>(null);
  const [editing, setEditing] = useState<SeyirTask | "new" | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const { data, error } = useFin<Seyir>(`/api/finance/seyir${ym ? `?month=${ym}` : ""}`, tick + local);
  const refresh = () => setLocal((n) => n + 1);
  if (!data) return <Loading error={error} />;

  const tasks = new Map(data.tasks.map((t) => [t.id, t]));
  const viewYm = data.month.slice(0, 7);
  const todayYm = data.today.slice(0, 7);
  const openToday = data.todays.filter((s) => s.status !== "done").length;
  const doneToday = data.todays.length - openToday;
  const late = data.todays.filter((s) => s.status === "gecikti").length;

  async function toggle(s: SeyirStop) {
    const key = `${s.task_id}:${s.due}`;
    setBusy(key);
    setErr(null);
    try {
      if (s.done) await api(`/api/finance/seyir/tasks/${s.task_id}/done/${s.due}`, { method: "DELETE" });
      else await api(`/api/finance/seyir/tasks/${s.task_id}/done`, { method: "POST", body: JSON.stringify({ due: s.due }) });
      refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
    } finally {
      setBusy(null);
    }
  }

  const row = (s: SeyirStop, showWhen: boolean) => {
    const t = tasks.get(s.task_id);
    if (!t) return null;
    const key = `${s.task_id}:${s.due}`;
    const canMark = s.done !== null || addDays(data.today, EARLY_DAYS) >= s.due;
    return (
      <li key={key} className={`seyir-item ${s.status}`}>
        <button
          className="seyir-check"
          role="checkbox"
          aria-checked={s.done !== null}
          aria-label={`${t.title} ${s.done ? "yapıldı, geri al" : "yapıldı olarak işaretle"}`}
          disabled={!canMark || busy === key}
          onClick={() => toggle(s)}
        >
          <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden>
            <path d="M3.5 8.5 6.5 11.5 12.5 4.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
        <div className="seyir-text">
          <div className="seyir-title">{t.title}</div>
          {t.note ? <div className="seyir-note">{t.note}</div> : null}
          <div className="seyir-meta">
            {showWhen ? <span>{span(s)}</span> : null}
            {s.status === "gecikti" ? <span className="badge critical">gecikti</span> : null}
            {s.status === "bugun" && s.until > data.today ? <span className="badge neutral">{daysLeft(data.today, s.until)}</span> : null}
            {s.reason ? (
              <span className={`seyir-reason${s.reason.startsWith("ABD") ? " us" : ""}`}>{s.reason}</span>
            ) : s.shown !== s.due ? (
              <span className="muted">hafta sonundan öne alındı</span>
            ) : null}
            {s.done ? (
              <span className="seyir-done">
                ✓ {s.done.name ?? person(s.done.by)} · {when(s.done.at)}
              </span>
            ) : null}
          </div>
        </div>
      </li>
    );
  };

  // Ayın rotası: görünen güne göre gruplu; tatil günleri de kendi satırında
  const days = new Map<string, SeyirStop[]>();
  for (const s of data.stops) days.set(s.shown, [...(days.get(s.shown) ?? []), s]);
  const offs = new Map<string, SeyirHoliday[]>();
  for (const h of data.holidays) offs.set(h.date, [...(offs.get(h.date) ?? []), h]);
  const routeDays = [...new Set([...days.keys(), ...offs.keys()])].sort();
  const monthDone = data.stops.filter((s) => s.done).length;

  return (
    <>
      {err ? <div className="banner error">{err}</div> : null}

      <section className="card seyir-today">
        <div className="seyir-today-head">
          <div>
            <span className="fin-eyebrow">Bugün</span>
            <h2>{longDay.format(utc(data.today))}</h2>
            <div className="sub">
              {data.todays.length === 0
                ? "Bugün için iş yok."
                : openToday === 0
                  ? "Bugünün işleri tamam. Rota temiz."
                  : `${openToday} iş bekliyor${late ? ` · ${late} gecikmiş` : ""}`}
            </div>
          </div>
          {data.todays.length ? (
            <div className="seyir-progress" aria-label={`${doneToday} / ${data.todays.length} tamamlandı`}>
              <b>
                {doneToday}
                <span>/{data.todays.length}</span>
              </b>
              <div className="seyir-bar">
                <i style={{ width: `${(doneToday / data.todays.length) * 100}%` }} />
              </div>
            </div>
          ) : null}
        </div>
        {data.upcoming.length ? (
          <div className="seyir-upcoming">
            <span className="fin-eyebrow">Yaklaşan tatiller</span>
            {holidayList(data.upcoming).map((h) => (
              <span key={h.key} className="seyir-off-chip">
                <b>{dayS(h.date)}</b> {h.name}
                <span className="muted"> · {h.label}</span>
              </span>
            ))}
          </div>
        ) : null}
        {data.todays.length ? <ul className="seyir-list">{data.todays.map((s) => row(s, s.status === "gecikti" || s.until !== s.due))}</ul> : null}
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Ayın rotası</h2>
          <div className="controls">
            <span className="muted">
              {monthDone}/{data.stops.length} durak tamam
            </span>
            <div className="seg" role="group" aria-label="Ay">
              <button onClick={() => setYm(shiftMonth(viewYm, -1))} aria-label="Önceki ay">
                ‹
              </button>
              <button onClick={() => setYm(null)} aria-pressed={viewYm === todayYm}>
                {monthLong.format(utc(data.month))}
              </button>
              <button onClick={() => setYm(shiftMonth(viewYm, 1))} aria-label="Sonraki ay">
                ›
              </button>
            </div>
          </div>
        </div>
        <div className="card-body">
          {data.uncovered.length ? (
            <div className="banner">
              {data.uncovered.join(", ")} için Türkiye'nin bayram tarihleri tabloda yok; Ramazan ve Kurban bayramı bu yıl hesaba katılmıyor.
            </div>
          ) : null}
          {routeDays.length ? (
            <ol className="seyir-route">
              {routeDays.map((d) => (
                <li key={d} className={`seyir-day${d === data.today ? " is-today" : ""}${d < data.today ? " is-past" : ""}`}>
                  <div className="seyir-date">
                    <b>{utc(d).getUTCDate()}</b>
                    <span>{weekdayShort.format(utc(d))}</span>
                  </div>
                  <div>
                    {holidayList(offs.get(d) ?? []).map((h) => (
                      <div key={h.key} className={`seyir-off${h.half ? " half" : ""}`}>
                        {h.name}
                        <span className="muted"> · {h.label}</span>
                      </div>
                    ))}
                    {days.has(d) ? <ul className="seyir-list">{days.get(d)!.map((s) => row(s, s.until !== s.due))}</ul> : null}
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <div className="empty">Bu ay için aylık ya da haftalık iş yok.</div>
          )}
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>İşler</h2>
          <div className="controls">
            <button className="btn primary" onClick={() => setEditing("new")}>
              İş ekle
            </button>
          </div>
        </div>
        <div className="card-body">
          {data.tasks.length ? (
            <div className="table-wrap">
              <table className="board fin-table">
                <thead>
                  <tr>
                    <th>İş</th>
                    <th>Ritim</th>
                    <th>Sorumlu</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.tasks.map((t) => (
                    <tr key={t.id}>
                      <td className="fin-desc">
                        <b>{t.title}</b>
                        {t.note ? <div className="sub">{t.note}</div> : null}
                      </td>
                      <td>
                        {rhythm(t)}
                        {t.calendar !== "tr" ? <div className="sub">{CALENDAR_LABEL[t.calendar]} takvimi</div> : null}
                      </td>
                      <td>{person(t.owner) ?? <span className="muted">—</span>}</td>
                      <td>
                        <button className="btn sm" onClick={() => setEditing(t)}>
                          Düzenle
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">Henüz iş yok. Tekrar eden ilk işi ekleyerek başla.</div>
          )}
        </div>
      </section>

      {editing ? (
        <TaskForm
          task={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            refresh();
          }}
        />
      ) : null}
    </>
  );
}

/** Aynı gün iki bölgede aynı tatil (Yılbaşı) tek satır: "TR, ABD bankaları kapalı". */
function holidayList(list: SeyirHoliday[]) {
  const out = new Map<string, { key: string; date: string; name: string; half: boolean; regions: string[] }>();
  for (const h of list) {
    const key = `${h.date}:${h.name}`;
    const item = out.get(key) ?? { key, date: h.date, name: h.name, half: h.half, regions: [] };
    item.regions.push(REGION[h.region]);
    out.set(key, item);
  }
  return [...out.values()].map((h) => ({
    ...h,
    label: h.half ? `${h.regions.join(", ")} bankaları öğlene kadar` : `${h.regions.join(", ")} bankaları kapalı`,
  }));
}

function span(s: SeyirStop): string {
  return s.until !== s.due ? `${dayS(s.due)} – ${dayS(s.until)}` : dayS(s.due);
}

function daysLeft(today: string, until: string): string {
  const n = Math.round((utc(until).getTime() - utc(today).getTime()) / 86_400_000);
  return n === 1 ? "yarın son gün" : `${n} gün kaldı`;
}

function TaskForm({ task, onClose, onSaved }: { task: SeyirTask | null; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({
    title: task?.title ?? "",
    note: task?.note ?? "",
    cadence: task?.cadence ?? ("aylik" as SeyirCadence),
    day_from: task?.day_from ? String(task.day_from) : "1",
    day_to: task?.day_to ? String(task.day_to) : "",
    owner: task?.owner ?? "",
    calendar: task?.calendar ?? ("tr" as SeyirCalendar),
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: keyof typeof f, v: string) => setF({ ...f, [k]: v });

  async function save() {
    setBusy(true);
    setErr(null);
    const body = {
      title: f.title.trim(),
      note: f.note.trim() || null,
      cadence: f.cadence,
      day_from: f.cadence === "gunluk" ? null : Number(f.day_from),
      day_to: f.cadence === "aylik" && f.day_to ? Number(f.day_to) : null,
      owner: f.owner.trim() || null,
      calendar: f.calendar,
    };
    try {
      await api(task ? `/api/finance/seyir/tasks/${task.id}` : "/api/finance/seyir/tasks", {
        method: task ? "PATCH" : "POST",
        body: JSON.stringify(body),
      });
      onSaved();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaydedilemedi");
      setBusy(false);
    }
  }

  async function archive() {
    if (!task || !window.confirm("İş listeden kaldırılsın mı? Geçmiş işaretler korunur.")) return;
    setBusy(true);
    try {
      await api(`/api/finance/seyir/tasks/${task.id}`, { method: "DELETE" });
      onSaved();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Kaldırılamadı");
      setBusy(false);
    }
  }

  const days = Array.from({ length: 31 }, (_, i) => String(i + 1));
  return (
    <Modal title={task ? "İşi düzenle" : "Yeni iş"} onClose={onClose}>
      {err ? <div className="banner error">{err}</div> : null}
      <div className="f-grid">
        <Field label="İş">
          <input className="f-input" value={f.title} onChange={(e) => set("title", e.target.value)} placeholder="ör. KDV ödemesi" autoFocus />
        </Field>
        <Field label="Ritim">
          <select className="f-input" value={f.cadence} onChange={(e) => setF({ ...f, cadence: e.target.value as SeyirCadence, day_from: e.target.value === "haftalik" ? "1" : f.day_from })}>
            {(Object.keys(CADENCE_LABEL) as SeyirCadence[]).map((c) => (
              <option key={c} value={c}>
                {CADENCE_LABEL[c]}
              </option>
            ))}
          </select>
        </Field>
        {f.cadence === "aylik" ? (
          <>
            <Field label="Ayın günü" hint="Ayda o gün yoksa son gün; hafta sonuysa Cuma'ya alınır">
              <select className="f-input" value={f.day_from} onChange={(e) => set("day_from", e.target.value)}>
                {days.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </Field>
            <Field label="Aralık sonu" hint="Boş: tek gün. Dolu: o güne kadar süren iş (ör. 10–15)">
              <select className="f-input" value={f.day_to} onChange={(e) => set("day_to", e.target.value)}>
                <option value="">—</option>
                {days.filter((d) => Number(d) > Number(f.day_from)).map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </Field>
          </>
        ) : f.cadence === "haftalik" ? (
          <Field label="Gün">
            <select className="f-input" value={f.day_from} onChange={(e) => set("day_from", e.target.value)}>
              {WEEKDAYS.map((w, i) => (
                <option key={w} value={String(i + 1)}>
                  {w}
                </option>
              ))}
            </select>
          </Field>
        ) : null}
        <Field label="Banka takvimi" hint="Vade bu takvimin tatiline denk gelirse iş bir önceki iş gününe alınır">
          <select className="f-input" value={f.calendar} onChange={(e) => set("calendar", e.target.value)}>
            {(Object.keys(CALENDAR_LABEL) as SeyirCalendar[]).map((c) => (
              <option key={c} value={c}>
                {CALENDAR_LABEL[c]}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Sorumlu (e-posta)" hint="İsteğe bağlı">
          <input className="f-input" type="email" value={f.owner} onChange={(e) => set("owner", e.target.value)} placeholder="ad.soyad@rexven.com" />
        </Field>
        <Field label="Not" hint="Kontrol listesi, dikkat edilecekler">
          <textarea className="f-input" rows={3} value={f.note} onChange={(e) => set("note", e.target.value)} />
        </Field>
      </div>
      <div className="f-actions">
        {task ? (
          <button className="btn danger" onClick={archive} disabled={busy}>
            Kaldır
          </button>
        ) : null}
        <span className="spacer" />
        <button className="btn" onClick={onClose} disabled={busy}>
          Vazgeç
        </button>
        <button className="btn primary" onClick={save} disabled={busy || f.title.trim().length < 2}>
          {busy ? "Kaydediliyor…" : "Kaydet"}
        </button>
      </div>
    </Modal>
  );
}
