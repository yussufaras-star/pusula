import { useState, type ClipboardEvent } from "react";

import { api, ApiError, usePolling } from "../api";
import type { Me } from "../types";

type Kind = "hata" | "istek";
type Priority = "dusuk" | "normal" | "yuksek";
type Status = "yeni" | "inceleniyor" | "calisiliyor" | "cozuldu" | "reddedildi";

// pusula/tickets.py TICKET_COLS.
interface Ticket {
  id: number;
  created_by: string;
  created_name: string | null;
  kind: Kind;
  priority: Priority;
  status: Status;
  page: string | null;
  title: string;
  body: string;
  // Eski talepte tek görsel (/image); yeniler panel_ticket_images'ta.
  has_image: boolean;
  image_count: number;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
  notes: number;
  // Son yanıtı yönetici mi yazdı (talep sahibine "yanıt var" işareti).
  last_staff: boolean | null;
}

interface HistoryRow {
  id: number;
  author: string;
  author_name: string | null;
  staff: boolean;
  body: string | null;
  status: Status | null;
  created_at: string;
}

interface TicketImage {
  id: number;
  // Boşsa talep açılırken eklendi; doluysa o nota ait.
  note_id: number | null;
}

interface TicketDetail extends Ticket {
  history: HistoryRow[];
  images: TicketImage[];
}

interface TicketList {
  staff: boolean;
  tickets: Ticket[];
}

interface Shot {
  type: string;
  data: string;
  url: string;
}

const KIND_LABEL: Record<Kind, string> = { hata: "Hata", istek: "İstek" };
const PRIORITY_LABEL: Record<Priority, string> = { dusuk: "Düşük", normal: "Normal", yuksek: "Yüksek" };
const STATUS_LABEL: Record<Status, string> = {
  yeni: "Alındı",
  inceleniyor: "İnceleniyor",
  calisiliyor: "Üzerinde çalışılıyor",
  cozuldu: "Çözüldü",
  reddedildi: "Reddedildi",
};
const STATUS_BADGE: Record<Status, string> = {
  yeni: "warning",
  inceleniyor: "neutral",
  calisiliyor: "accent",
  cozuldu: "good",
  reddedildi: "critical",
};
// pusula/tickets.py STAGES: talebin ilerlediği aşamalar (Reddedildi ayrı çıkış).
const STAGES: Status[] = ["yeni", "inceleniyor", "calisiliyor", "cozuldu"];
const OPEN: Status[] = ["yeni", "inceleniyor", "calisiliyor"];
const MAX_IMAGE = 3 * 1024 * 1024;
// pusula/tickets.py MAX_IMAGES: talep başına toplam görsel.
const MAX_IMAGES = 10;

type Filter = "acik" | "kapali" | "hepsi";
const FILTERS: { key: Filter; label: string }[] = [
  { key: "acik", label: "Açık" },
  { key: "kapali", label: "Kapanan" },
  { key: "hepsi", label: "Tümü" },
];

const dateFmt = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Istanbul",
});

function when(iso: string): string {
  return dateFmt.format(new Date(iso));
}

function readShot(file: File): Promise<Shot> {
  return new Promise((resolve, reject) => {
    if (!file.type.startsWith("image/")) return reject(new Error("Yalnız resim eklenebilir"));
    if (file.size > MAX_IMAGE) return reject(new Error("Ekran görüntüsü en çok 3 MB olabilir"));
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result);
      resolve({ type: file.type, data: url.slice(url.indexOf(",") + 1), url });
    };
    reader.onerror = () => reject(new Error("Dosya okunamadı"));
    reader.readAsDataURL(file);
  });
}

function imageFiles(list: FileList | null | undefined): File[] {
  return Array.from(list ?? []).filter((f) => f.type.startsWith("image/"));
}

/** Seçilen ya da yapıştırılan görselleri okur; sınırı aşanı ve okunamayanı hata olarak döner. */
async function readShots(files: File[], room: number): Promise<{ shots: Shot[]; problem: string | null }> {
  const shots: Shot[] = [];
  let problem: string | null = files.length > room ? `Bir talebe en çok ${MAX_IMAGES} görsel eklenebilir` : null;
  for (const file of files.slice(0, Math.max(room, 0))) {
    try {
      shots.push(await readShot(file));
    } catch (e) {
      problem = (e as Error).message;
    }
  }
  return { shots, problem };
}

/** Görseller tek tek yüklenir (Vercel istek gövdesi sınırı); yüklenemeyen sayısı döner. */
async function uploadShots(ticketId: number, shots: Shot[], noteId: number | null = null): Promise<number> {
  let failed = 0;
  for (const s of shots) {
    try {
      await api(`/api/tickets/${ticketId}/images`, {
        method: "POST",
        body: JSON.stringify({ image: { type: s.type, data: s.data }, note_id: noteId }),
      });
    } catch {
      failed += 1;
    }
  }
  return failed;
}

/** Eklenecek görsellerin önizlemesi; her birinin kaldırma düğmesi var. */
function ShotPicker({ shots, onRemove }: { shots: Shot[]; onRemove: (i: number) => void }) {
  if (!shots.length) return null;
  return (
    <div className="ticket-shots">
      {shots.map((s, i) => (
        // Aynı görsel iki kez yapıştırılabilir; anahtar sıradan.
        <figure key={i}>
          <img src={s.url} alt={`Eklenen görsel ${i + 1}`} />
          <button type="button" aria-label="Görseli kaldır" onClick={() => onRemove(i)}>
            ×
          </button>
        </figure>
      ))}
    </div>
  );
}

function ImageLinks({ ticketId, images }: { ticketId: number; images: TicketImage[] }) {
  if (!images.length) return null;
  return (
    <div className="ticket-shots">
      {images.map((img) => (
        <a key={img.id} href={`/api/tickets/${ticketId}/images/${img.id}`} target="_blank" rel="noreferrer">
          <img src={`/api/tickets/${ticketId}/images/${img.id}`} alt="Ekran görüntüsü" loading="lazy" />
        </a>
      ))}
    </div>
  );
}

function StatusBadge({ s }: { s: Status }) {
  return <span className={`badge ${STATUS_BADGE[s]}`}>{STATUS_LABEL[s]}</span>;
}

/** Yeni talep formu. Ekran görüntüleri yapıştırılabilir (Ctrl+V) ya da seçilebilir. */
function NewTicket({ pages, onDone }: { pages: string[]; onDone: (t: Ticket) => void }) {
  const [kind, setKind] = useState<Kind>("hata");
  const [priority, setPriority] = useState<Priority>("normal");
  const [page, setPage] = useState("");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [shots, setShots] = useState<Shot[]>([]);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  async function attach(files: File[]) {
    if (!files.length) return;
    const { shots: added, problem } = await readShots(files, MAX_IMAGES - shots.length);
    setShots((prev) => [...prev, ...added]);
    setFailure(problem);
  }

  function onPaste(e: ClipboardEvent) {
    const files = imageFiles(e.clipboardData.files);
    if (files.length) {
      e.preventDefault();
      void attach(files);
    }
  }

  async function submit() {
    setBusy(true);
    setFailure(null);
    try {
      const out = await api<Ticket>("/api/tickets", {
        method: "POST",
        body: JSON.stringify({ kind, priority, page: page || null, title, body }),
      });
      const failed = await uploadShots(out.id, shots);
      setTitle("");
      setBody("");
      setPage("");
      setShots([]);
      onDone(out);
      if (failed) setFailure(`Talep açıldı ama ${failed} görsel yüklenemedi; talebe yanıt olarak yeniden ekleyebilirsiniz.`);
    } catch (err) {
      setFailure(err instanceof ApiError ? err.message : "Bağlantı hatası");
    } finally {
      setBusy(false);
    }
  }

  const ready = title.trim().length >= 3 && body.trim().length >= 3;
  return (
    <div className="card">
      <div className="card-head">
        <h2>Yeni talep</h2>
        <span className="hint">
          Birden fazla ekran görüntüsü ekleyebilirsiniz: Ctrl+V ile art arda yapıştırın ya da dosya seçerken birkaçını
          birlikte işaretleyin (en çok {MAX_IMAGES})
        </span>
      </div>
      <div className="card-body ticket-form" onPaste={onPaste}>
        <div className="ticket-row">
          <div className="seg" role="radiogroup" aria-label="Tür">
            {(Object.keys(KIND_LABEL) as Kind[]).map((k) => (
              <button key={k} role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>
                {k === "hata" ? "Hata bildir" : "İstek / öneri"}
              </button>
            ))}
          </div>
          <label className="field">
            Sekme
            <select value={page} onChange={(e) => setPage(e.target.value)}>
              <option value="">Genel / bilmiyorum</option>
              {pages.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Öncelik
            <select value={priority} onChange={(e) => setPriority(e.target.value as Priority)}>
              {(Object.keys(PRIORITY_LABEL) as Priority[]).map((p) => (
                <option key={p} value={p}>
                  {PRIORITY_LABEL[p]}
                </option>
              ))}
            </select>
          </label>
        </div>
        <input
          className="ticket-input"
          placeholder={kind === "hata" ? "Kısa başlık: ör. Canlı sekmesinde süreler boş geliyor" : "Kısa başlık: ör. Raporlara haftalık filtre"}
          value={title}
          maxLength={160}
          onChange={(e) => setTitle(e.target.value)}
        />
        <textarea
          className="ticket-input"
          rows={5}
          maxLength={5000}
          placeholder={
            kind === "hata"
              ? "Ne yaptınız, ne bekliyordunuz, ne oldu? Hangi tarih / temsilci seçiliydi?"
              : "Ne istiyorsunuz ve size ne kazandırır?"
          }
          value={body}
          onChange={(e) => setBody(e.target.value)}
        />
        <ShotPicker shots={shots} onRemove={(i) => setShots((prev) => prev.filter((_, j) => j !== i))} />
        {failure ? <div className="banner error">{failure}</div> : null}
        <div className="ticket-row">
          {shots.length < MAX_IMAGES ? (
            <label className="btn">
              {shots.length ? "Bir görsel daha ekle" : "Ekran görüntüsü ekle"}
              <input
                type="file"
                accept="image/*"
                multiple
                hidden
                onChange={(e) => {
                  void attach(imageFiles(e.target.files));
                  e.target.value = "";
                }}
              />
            </label>
          ) : null}
          {shots.length ? (
            <span className="hint">
              {shots.length}/{MAX_IMAGES} görsel
            </span>
          ) : null}
          <button className="btn primary" disabled={!ready || busy} onClick={submit}>
            {busy ? "Gönderiliyor…" : "Talebi gönder"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Aşama çizelgesi: Alındı → İnceleniyor → Üzerinde çalışılıyor → Çözüldü, her aşamanın tarihiyle. */
function Stages({ t }: { t: TicketDetail }) {
  if (t.status === "reddedildi") {
    const at = [...t.history].reverse().find((h) => h.status === "reddedildi");
    return (
      <div className="ticket-stages rejected">
        <span className="badge critical">Reddedildi</span>
        {at ? <span className="muted">{when(at.created_at)}</span> : null}
      </div>
    );
  }
  const current = STAGES.indexOf(t.status);
  // Yeniden açılan talepte sonraki aşamaların eski tarihi gösterilmez.
  const reached = (i: number) =>
    i === 0 ? t.created_at : i <= current ? [...t.history].reverse().find((h) => h.status === STAGES[i])?.created_at : undefined;
  return (
    <ol className="ticket-stages" aria-label="Aşamalar">
      {STAGES.map((s, i) => {
        const state = t.status === "cozuldu" || i < current ? "done" : i === current ? "now" : "todo";
        const at = reached(i);
        return (
          <li key={s} className={state} aria-current={state === "now" ? "step" : undefined}>
            <span className="stage-dot">{state === "done" ? "✓" : i + 1}</span>
            <span className="stage-label">{STATUS_LABEL[s]}</span>
            <span className="stage-at muted">{at ? when(at) : ""}</span>
          </li>
        );
      })}
    </ol>
  );
}

// Yöneticinin bir sonraki aşama düğmesi.
const NEXT: Partial<Record<Status, { to: Status; label: string }>> = {
  yeni: { to: "inceleniyor", label: "İncelemeye al" },
  inceleniyor: { to: "calisiliyor", label: "Çalışmaya başla" },
  calisiliyor: { to: "cozuldu", label: "Çözüldü olarak işaretle" },
};

/** Talebin ayrıntısı, aşamaları, geçmişi ve yanıt kutusu. Yönetici aşamayı ilerletir. */
function TicketView({ id, staff, mine, onChanged }: { id: number; staff: boolean; mine: boolean; onChanged: () => void }) {
  const { data, error, refresh } = usePolling<TicketDetail>(`/api/tickets/${id}`, 0);
  const [text, setText] = useState("");
  const [shots, setShots] = useState<Shot[]>([]);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  async function attach(files: File[]) {
    if (!files.length) return;
    const used = (data?.images.length ?? 0) + shots.length;
    const { shots: added, problem } = await readShots(files, MAX_IMAGES - used);
    setShots((prev) => [...prev, ...added]);
    setFailure(problem);
  }

  function onPaste(e: ClipboardEvent) {
    const files = imageFiles(e.clipboardData.files);
    if (files.length) {
      e.preventDefault();
      void attach(files);
    }
  }

  async function send(extra: { status?: Status; priority?: Priority } = {}, confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return;
    setBusy(true);
    setFailure(null);
    try {
      const out = await api<{ note_id: number | null }>(`/api/tickets/${id}/notes`, {
        method: "POST",
        body: JSON.stringify({ body: text.trim() || null, images: shots.length, ...extra }),
      });
      const failed = out.note_id && shots.length ? await uploadShots(id, shots, out.note_id) : 0;
      setText("");
      setShots([]);
      if (failed) setFailure(`${failed} görsel yüklenemedi; yeniden deneyin.`);
      refresh();
      onChanged();
    } catch (err) {
      setFailure(err instanceof ApiError ? err.message : "Bağlantı hatası");
    } finally {
      setBusy(false);
    }
  }

  if (error) return <div className="banner error">Talep alınamadı: {error.message}</div>;
  if (!data) return <div className="muted ticket-detail">Yükleniyor…</div>;
  const next = NEXT[data.status];
  const closed = !OPEN.includes(data.status);
  return (
    <div className="ticket-detail">
      <Stages t={data} />
      <div className="ticket-meta muted">
        {data.created_name ?? data.created_by} · {when(data.created_at)} · {KIND_LABEL[data.kind]}
        {data.page ? ` · ${data.page}` : ""} · öncelik {PRIORITY_LABEL[data.priority].toLocaleLowerCase("tr")}
      </div>
      <p className="ticket-text">{data.body}</p>
      {data.has_image ? (
        <a href={`/api/tickets/${id}/image`} target="_blank" rel="noreferrer" className="ticket-shot">
          <img src={`/api/tickets/${id}/image`} alt="Ekran görüntüsü" />
        </a>
      ) : null}
      <ImageLinks ticketId={id} images={data.images.filter((img) => img.note_id === null)} />
      {data.history.length ? (
        <ol className="ticket-history">
          {data.history.map((h) => (
            <li key={h.id} className={h.staff ? "staff" : ""}>
              <div className="muted">
                <strong>{h.author_name ?? h.author}</strong>
                {h.staff ? " · Pusula ekibi" : ""} · {when(h.created_at)}
                {h.status ? (
                  <>
                    {" "}
                    · <StatusBadge s={h.status} />
                  </>
                ) : null}
              </div>
              {h.body ? <p className="ticket-text">{h.body}</p> : null}
              <ImageLinks ticketId={id} images={data.images.filter((img) => img.note_id === h.id)} />
            </li>
          ))}
        </ol>
      ) : null}
      {failure ? <div className="banner error">{failure}</div> : null}
      <textarea
        className="ticket-input"
        rows={3}
        maxLength={5000}
        placeholder={
          staff
            ? "Not ekleyin: ne bulduğunuzu, ne yaptığınızı yazın. Aşama düğmesiyle birlikte talep sahibine Cliq'ten gider."
            : data.status === "cozuldu"
              ? "Sorun devam ediyorsa ne olduğunu yazın"
              : "Ek bilgi ya da soru yazın"
        }
        value={text}
        onChange={(e) => setText(e.target.value)}
        onPaste={onPaste}
      />
      <ShotPicker shots={shots} onRemove={(i) => setShots((prev) => prev.filter((_, j) => j !== i))} />
      <div className="ticket-row">
        {staff ? (
          <label className="field">
            Öncelik
            <select value={data.priority} disabled={busy} onChange={(e) => send({ priority: e.target.value as Priority })}>
              {(Object.keys(PRIORITY_LABEL) as Priority[]).map((p) => (
                <option key={p} value={p}>
                  {PRIORITY_LABEL[p]}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <div className="ticket-actions">
          {data.images.length + shots.length < MAX_IMAGES ? (
            <label className="btn">
              {shots.length ? "Bir görsel daha ekle" : "Görsel ekle"}
              <input
                type="file"
                accept="image/*"
                multiple
                hidden
                onChange={(e) => {
                  void attach(imageFiles(e.target.files));
                  e.target.value = "";
                }}
              />
            </label>
          ) : null}
          <button className="btn" disabled={busy || (!text.trim() && !shots.length)} onClick={() => send()}>
            {staff ? "Yalnız not ekle" : "Yanıtla"}
          </button>
          {staff && !closed ? (
            <button className="btn" disabled={busy} onClick={() => send({ status: "reddedildi" }, "Talep reddedilsin mi? Talep sahibine haber gider.")}>
              Reddet
            </button>
          ) : null}
          {staff && closed ? (
            <button className="btn" disabled={busy} onClick={() => send({ status: "inceleniyor" })}>
              Yeniden aç
            </button>
          ) : null}
          {staff && next ? (
            <button className="btn primary" disabled={busy} onClick={() => send({ status: next.to })}>
              {busy ? "Kaydediliyor…" : next.label}
            </button>
          ) : null}
          {!staff && mine && data.status === "cozuldu" ? (
            <button className="btn primary" disabled={busy} onClick={() => send({ status: "inceleniyor" })}>
              Sorun devam ediyor
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/** Destek talepleri: herkes hata / istek bildirir ve durumunu izler; Pusula yöneticisi tümünü yönetir. */
export function TicketsPage({ me, pages }: { me: Me; pages: string[] }) {
  const { data, error, refresh } = usePolling<TicketList>("/api/tickets", 60_000);
  const [filter, setFilter] = useState<Filter>("acik");
  const [openId, setOpenId] = useState<number | null>(null);
  const [created, setCreated] = useState<number | null>(null);
  const staff = Boolean(data?.staff);

  const all = data?.tickets ?? [];
  const shown = all.filter((t) => (filter === "hepsi" ? true : filter === "acik" ? OPEN.includes(t.status) : !OPEN.includes(t.status)));
  const openCount = all.filter((t) => OPEN.includes(t.status)).length;

  return (
    <div className="tickets">
      <div className="page-head">
        <div>
          <h1>Destek talepleri</h1>
          <div className="sub">
            {staff
              ? `Pusula'daki hata bildirimleri ve istekler · ${openCount} açık talep. Aşamayı ilerlettiğinizde ya da not yazdığınızda talep sahibine Cliq'ten haber gider.`
              : "Pusula'da bir hata gördüğünüzde ya da bir isteğiniz olduğunda buradan yazın. Talebiniz Alındı → İnceleniyor → Üzerinde çalışılıyor → Çözüldü aşamalarından geçer; her aşamada Cliq'ten haber gelir."}
          </div>
        </div>
      </div>
      {me.viewer ? null : (
        <NewTicket
          pages={pages}
          onDone={(t) => {
            setCreated(t.id);
            setFilter("acik");
            setOpenId(t.id);
            refresh();
          }}
        />
      )}
      {created ? (
        <div className="banner" role="status">
          #{created} numaralı talebiniz alındı. Durumunu aşağıdan izleyebilirsiniz.
        </div>
      ) : null}
      {error ? <div className="banner error">Talepler alınamadı: {error.message}</div> : null}
      <div className="card">
        <div className="card-head">
          <h2>{staff ? "Tüm talepler" : "Taleplerim"}</h2>
          <div className="chips" role="group" aria-label="Süzgeç">
            {FILTERS.map((f) => (
              <button key={f.key} className={`chip${filter === f.key ? " on" : ""}`} aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
                {f.label}
              </button>
            ))}
          </div>
        </div>
        <div className="card-body">
          {!data ? (
            <div className="muted">Yükleniyor…</div>
          ) : !shown.length ? (
            <div className="muted">{filter === "acik" ? "Açık talep yok." : "Talep yok."}</div>
          ) : (
            <ul className="ticket-list">
              {shown.map((t) => (
                <li key={t.id} className={openId === t.id ? "open" : ""}>
                  <button className="ticket-head" aria-expanded={openId === t.id} onClick={() => setOpenId(openId === t.id ? null : t.id)}>
                    <span className="ticket-id tabular">#{t.id}</span>
                    <span className="ticket-title">
                      <strong>{t.title}</strong>
                      <span className="muted">
                        {staff ? `${t.created_name ?? t.created_by} · ` : ""}
                        {KIND_LABEL[t.kind]}
                        {t.page ? ` · ${t.page}` : ""} · {when(t.updated_at)}
                        {t.notes ? ` · ${t.notes} yanıt` : ""}
                      </span>
                    </span>
                    <span className="ticket-badges">
                      {!staff && t.last_staff && OPEN.includes(t.status) ? <span className="badge neutral">Yanıt var</span> : null}
                      {staff && t.last_staff === false && OPEN.includes(t.status) ? <span className="badge neutral">Yanıt bekliyor</span> : null}
                      {t.priority === "yuksek" ? <span className="badge critical">Yüksek</span> : null}
                      <StatusBadge s={t.status} />
                    </span>
                  </button>
                  {openId === t.id ? <TicketView id={t.id} staff={staff} mine={t.created_by === me.email.toLowerCase()} onChanged={refresh} /> : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
