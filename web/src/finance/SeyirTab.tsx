import { useState } from "react";

import { api, ApiError } from "../api";
import { StatTile } from "../components/StatTile";
import { addDays, dayS, when } from "./format";
import type { Seyir, SeyirCadence, SeyirCalendar, SeyirHoliday, SeyirStop, SeyirTask } from "./types";
import { Field, Loading, Modal, useFin } from "./ui";

// Finans operasyonunun tekrar eden işleri: özet, bugün yapılacaklar, ay takvimi, ayın rotası, iş listesi.
// Renk = sinyal: yapılan yeşil, geciken kırmızı, planlı nötr, banka tatili sarı; indigo yalnız işaretleme.

const WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"];
const CADENCE_LABEL: Record<SeyirCadence, string> = { aylik: "Aylık", haftalik: "Haftalık", gunluk: "Her iş günü" };
const CALENDAR_LABEL: Record<SeyirCalendar, string> = {
  tr: "Türkiye",
  us: "ABD bankası (Mercury, USD transfer)",
  "tr+us": "Türkiye ve ABD",
};
const CALENDAR_SHORT: Record<SeyirCalendar, string> = { tr: "TR", us: "ABD", "tr+us": "TR + ABD" };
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

const STATUS_LABEL: Record<SeyirStop["status"], string> = { done: "Tamam", gecikti: "Gecikti", bugun: "Bugün", yaklasiyor: "Planlı" };
const STATUS_TONE: Record<SeyirStop["status"], string> = { done: "good", gecikti: "critical", bugun: "neutral strong", yaklasiyor: "neutral" };
const ORDER: Record<SeyirStop["status"], number> = { gecikti: 0, bugun: 1, yaklasiyor: 2, done: 3 };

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
  const monthName = monthLong.format(utc(data.month));
  const todays = [...data.todays].sort((a, b) => ORDER[a.status] - ORDER[b.status]);
  const openToday = todays.filter((s) => s.status !== "done").length;
  const doneToday = todays.length - openToday;
  const late = todays.filter((s) => s.status === "gecikti").length;
  const weekEnd = addDays(data.today, 7);
  const week = data.stops.filter((s) => !s.done && s.shown > data.today && s.shown <= weekEnd);
  const monthDone = data.stops.filter((s) => s.done).length;
  const monthPct = data.stops.length ? Math.round((monthDone / data.stops.length) * 100) : 0;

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

  const check = (s: SeyirStop, t: SeyirTask) => {
    const key = `${s.task_id}:${s.due}`;
    const canMark = s.done !== null || addDays(data.today, EARLY_DAYS) >= s.due;
    return (
      <button
        className="seyir-check"
        role="checkbox"
        aria-checked={s.done !== null}
        aria-label={`${t.title} ${s.done ? "yapıldı, geri al" : "yapıldı olarak işaretle"}`}
        title={canMark ? undefined : `Vadeden en çok ${EARLY_DAYS} gün önce işaretlenebilir`}
        disabled={!canMark || busy === key}
        onClick={() => toggle(s)}
      >
        <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden>
          <path d="M3.5 8.5 6.5 11.5 12.5 4.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
    );
  };

  // Bugünün işleri: geciken önce, yapılan en sonda
  const item = (s: SeyirStop) => {
    const t = tasks.get(s.task_id);
    if (!t) return null;
    return (
      <li key={`${s.task_id}:${s.due}`} className={`seyir-item ${s.status}`}>
        {check(s, t)}
        <div className="seyir-text">
          <div className="seyir-title">{t.title}</div>
          {t.note ? <div className="seyir-note">{t.note}</div> : null}
          {s.status === "gecikti" || (s.status === "bugun" && s.until > data.today) || s.reason || s.done ? (
            <div className="seyir-meta">
              {s.status === "gecikti" ? <span className="badge critical">{dayS(s.due)} vadeli · gecikti</span> : null}
              {s.status === "bugun" && s.until > data.today ? (
                <span className="badge neutral">
                  {span(s)} · {daysLeft(data.today, s.until)}
                </span>
              ) : null}
              {s.reason ? <span className={`seyir-reason${s.reason.startsWith("ABD") ? " us" : ""}`}>{s.reason}</span> : null}
              {s.done ? (
                <span className="seyir-done">
                  {s.done.name ?? person(s.done.by)} · {when(s.done.at)}
                </span>
              ) : null}
            </div>
          ) : null}
        </div>
      </li>
    );
  };

  // Ayın rotası: görünen güne göre sıralı tablo; tatiller kendi satırında, günün ilk satırı tarihi taşır
  type Off = ReturnType<typeof holidayList>[number];
  type Line = { d: string; stop?: SeyirStop; off?: Off };
  const lines: Line[] = [
    ...holidayList(data.holidays).map((off): Line => ({ d: off.date, off })),
    ...data.stops.map((stop): Line => ({ d: stop.shown, stop })),
  ].sort((a, b) => a.d.localeCompare(b.d) || (a.off ? -1 : b.off ? 1 : 0));

  // Sıradaki vade: işaretlenmemiş en erken durak (geciken dahil); günlük işler bugünün listesinden
  const nextOf = new Map<number, SeyirStop>();
  for (const s of [...data.todays, ...data.stops].sort((a, b) => a.shown.localeCompare(b.shown)))
    if (!s.done && (s.status === "gecikti" || s.shown >= data.today) && !nextOf.has(s.task_id)) nextOf.set(s.task_id, s);
  const next = (id: number) => {
    const s = nextOf.get(id);
    if (!s) return <span className="muted">—</span>;
    if (s.status === "gecikti") return <span className="seyir-late">{dayS(s.due)} · gecikti</span>;
    return s.shown === data.today ? "Bugün" : dayS(s.shown);
  };

  return (
    <>
      {err ? <div className="banner error">{err}</div> : null}

      <div className="tiles fin-tiles">
        <StatTile
          label="Bugün açık"
          value={String(openToday)}
          unit={`/ ${todays.length}`}
          expected={todays.length ? (openToday ? `${doneToday} iş tamamlandı` : "bugünün işleri tamam") : "bugün için iş yok"}
          tone="good"
          badge={todays.length && !openToday ? "tamam" : undefined}
        />
        <StatTile
          label="Gecikmiş"
          value={String(late)}
          expected={late ? "vadesi geçti, işaretlenmedi" : "vadesi geçen iş yok"}
        />
        <StatTile
          label="Önümüzdeki 7 gün"
          value={String(week.length)}
          unit="vade"
          expected={week.length ? `ilki ${dayS(week[0].shown)}: ${tasks.get(week[0].task_id)?.title ?? ""}` : "bu hafta başka vade yok"}
        />
        <StatTile label={`${monthName} ilerlemesi`} value={`%${monthPct}`} expected={`${monthDone} / ${data.stops.length} vade tamamlandı`} />
      </div>

      <div className="seyir-grid">
        <section className="card">
          <div className="card-head">
            <h2>Bugünün işleri</h2>
            <span className="muted">{longDay.format(utc(data.today))}</span>
          </div>
          {todays.length ? (
            <div className="seyir-bar" role="progressbar" aria-valuenow={doneToday} aria-valuemax={todays.length} aria-label="Bugünün ilerlemesi">
              <i style={{ width: `${(doneToday / todays.length) * 100}%` }} />
            </div>
          ) : null}
          <div className="card-body">
            {todays.length ? <ul className="seyir-list">{todays.map(item)}</ul> : <div className="empty">Bugün için iş yok.</div>}
          </div>
        </section>

        <div className="seyir-side">
          <section className="card">
            <div className="card-head">
              <h2>Takvim</h2>
              <div className="seg" role="group" aria-label="Ay">
                <button onClick={() => setYm(shiftMonth(viewYm, -1))} aria-label="Önceki ay">
                  ‹
                </button>
                <button onClick={() => setYm(null)} aria-pressed={viewYm === todayYm} title="Bu aya dön">
                  {monthName}
                </button>
                <button onClick={() => setYm(shiftMonth(viewYm, 1))} aria-label="Sonraki ay">
                  ›
                </button>
              </div>
            </div>
            <div className="card-body">
              <MonthGrid data={data} tasks={tasks} />
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>Yaklaşan banka tatilleri</h2>
              <span className="muted">14 gün</span>
            </div>
            <div className="card-body">
              {data.upcoming.length ? (
                <ul className="seyir-offs">
                  {holidayList(data.upcoming).map((h) => (
                    <li key={h.key}>
                      <span className="seyir-off-date">{dayS(h.date)}</span>
                      <span>
                        <b>{h.name}</b>
                        <span className="sub">{h.label}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="muted">İki hafta içinde TR ya da ABD banka tatili yok.</div>
              )}
            </div>
          </section>
        </div>
      </div>

      <section className="card">
        <div className="card-head">
          <h2>{monthName} rotası</h2>
          <span className="muted">
            {monthDone} / {data.stops.length} vade tamam
          </span>
        </div>
        <div className="card-body">
          {data.uncovered.length ? (
            <div className="banner">
              {data.uncovered.join(", ")} için Türkiye'nin bayram tarihleri tabloda yok; Ramazan ve Kurban bayramı bu yıl hesaba katılmıyor.
            </div>
          ) : null}
          {lines.length ? (
            <div className="table-wrap">
              <table className="board fin-table seyir-route">
                <thead>
                  <tr>
                    <th className="seyir-col-check" />
                    <th>Tarih</th>
                    <th>İş</th>
                    <th>Durum</th>
                    <th className="seyir-wide">Tamamlayan</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const first = i === 0 || lines[i - 1].d !== l.d;
                    const date = first ? (
                      <span className="seyir-date">
                        <b>{utc(l.d).getUTCDate()}</b> {weekdayShort.format(utc(l.d))}
                      </span>
                    ) : null;
                    const cls = `${first && i ? " day-start" : ""}${l.d === data.today ? " is-today" : ""}${l.d < data.today ? " is-past" : ""}`;
                    if (l.off)
                      return (
                        <tr key={l.off.key} className={`seyir-off-row${l.off.half ? " half" : ""}${cls}`}>
                          <td className="seyir-col-check" />
                          <td>{date}</td>
                          <td colSpan={3} className="seyir-off-name">
                            <b>{l.off.name}</b> <span className="muted">· {l.off.label}</span>
                          </td>
                        </tr>
                      );
                    const s = l.stop!;
                    const t = tasks.get(s.task_id);
                    if (!t) return null;
                    return (
                      <tr key={`${s.task_id}:${s.due}`} className={`seyir-row ${s.status}${cls}`}>
                        <td className="seyir-col-check">{check(s, t)}</td>
                        <td>{date}</td>
                        <td className="fin-desc">
                          <span className="seyir-title">{t.title}</span>
                          {s.until !== s.due ? <span className="muted"> · {span(s)}</span> : null}
                          {s.reason ? <div className={`seyir-reason${s.reason.startsWith("ABD") ? " us" : ""}`}>{s.reason}</div> : null}
                        </td>
                        <td>
                          <span className={`badge ${STATUS_TONE[s.status]}`}>{STATUS_LABEL[s.status]}</span>
                        </td>
                        <td className="muted seyir-wide">{s.done ? `${s.done.name ?? person(s.done.by)} · ${when(s.done.at)}` : ""}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">Bu ay için aylık ya da haftalık iş yok.</div>
          )}
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Tekrar eden işler</h2>
          <div className="controls">
            <span className="muted">{data.tasks.length} iş</span>
            <button className="btn primary" onClick={() => setEditing("new")}>
              İş ekle
            </button>
          </div>
        </div>
        <div className="card-body">
          {data.tasks.length ? (
            <div className="table-wrap">
              <table className="board fin-table seyir-tasks">
                <thead>
                  <tr>
                    <th>İş</th>
                    <th>Ritim</th>
                    <th className="seyir-wide">Banka takvimi</th>
                    <th>Sıradaki vade</th>
                    <th className="seyir-wide">Sorumlu</th>
                    <th className="seyir-wide" />
                  </tr>
                </thead>
                <tbody>
                  {data.tasks.map((t) => (
                    <tr key={t.id}>
                      <td className="fin-desc">
                        <button className="seyir-link" onClick={() => setEditing(t)} title="Düzenle">
                          {t.title}
                        </button>
                        {t.note ? <div className="sub">{t.note}</div> : null}
                      </td>
                      <td>{rhythm(t)}</td>
                      <td className="seyir-wide" title={CALENDAR_LABEL[t.calendar]}>{CALENDAR_SHORT[t.calendar]}</td>
                      <td>{next(t.id)}</td>
                      <td className="seyir-wide">{person(t.owner) ?? <span className="muted">—</span>}</td>
                      <td className="num seyir-wide">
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

/** Ayın küçük takvimi: her vade bir nokta (yeşil yapıldı, kırmızı gecikti, gri planlı); tam gün tatil sarı zemin. */
function MonthGrid({ data, tasks }: { data: Seyir; tasks: Map<number, SeyirTask> }) {
  const first = utc(data.month);
  const length = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  const lead = (first.getUTCDay() + 6) % 7; // Pazartesi başlar
  const byDay = new Map<string, SeyirStop[]>();
  for (const s of data.stops) byDay.set(s.shown, [...(byDay.get(s.shown) ?? []), s]);
  const offs = new Map<string, SeyirHoliday[]>();
  for (const h of data.holidays) offs.set(h.date, [...(offs.get(h.date) ?? []), h]);

  const cells = Array.from({ length: lead }, (_, i) => <span key={`b${i}`} />);
  for (let n = 1; n <= length; n++) {
    const d = `${data.month.slice(0, 8)}${String(n).padStart(2, "0")}`;
    const stops = byDay.get(d) ?? [];
    const off = offs.get(d) ?? [];
    const tip = [
      ...holidayList(off).map((h) => `${h.name} · ${h.label}`),
      ...stops.map((s) => `${tasks.get(s.task_id)?.title ?? ""} · ${STATUS_LABEL[s.status]}`),
    ].join("\n");
    const cls = [
      "seyir-cell",
      (lead + n - 1) % 7 >= 5 ? "weekend" : "",
      off.some((h) => !h.half) ? "off" : off.length ? "half" : "",
      d === data.today ? "today" : "",
      d < data.today ? "past" : "",
    ]
      .filter(Boolean)
      .join(" ");
    cells.push(
      <span key={d} className={cls} title={tip || undefined}>
        <b>{n}</b>
        <span className="dots">
          {stops.slice(0, 4).map((s) => (
            <i key={`${s.task_id}:${s.due}`} className={s.status} />
          ))}
        </span>
      </span>,
    );
  }
  return (
    <>
      <div className="seyir-cal">
        {["Pt", "Sa", "Ça", "Pe", "Cu", "Ct", "Pz"].map((w) => (
          <span key={w} className="seyir-cal-head">
            {w}
          </span>
        ))}
        {cells}
      </div>
      <div className="seyir-legend">
        <span>
          <i className="done" /> Yapıldı
        </span>
        <span>
          <i className="gecikti" /> Gecikti
        </span>
        <span>
          <i className="yaklasiyor" /> Planlı
        </span>
        <span>
          <i className="off" /> Banka tatili
        </span>
      </div>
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
