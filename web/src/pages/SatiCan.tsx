import { useRef, useState } from "react";

import { api, ApiError, usePolling } from "../api";
import type { Me } from "../types";
import { Recording } from "./SatiCanQueue";

// SatıCan: yapay zekâ satışçı. Bilgi (beyin), Antrenman (deneme görüşmeleri), Karne (SONAR-41).
// Antrenman Claude Code oturumunda yapılır (scripts/satican_session.py); bu sayfa sonucu gösterir.
// Kör test: SatıCan ve temsilci kesitleri karışık; hakem yönetici (yapay zekâ değil).
// Yol haritası her sekmenin üstünde: 1 Ocak'taki ilk canlı görüşmeye kadar aşamalar, biten yeşil.

type View = "bilgi" | "antrenman" | "karne" | "kor";
const VIEW_LABEL: Record<View, string> = { bilgi: "Bilgi", antrenman: "Antrenman", karne: "Karne", kor: "Kör test" };

function personaName(key: string, personas: Record<string, Persona>) {
  if (key.startsWith("gercek:")) return `Gerçek müşteri #${key.slice(7)}`;
  return personas[key]?.ad ?? key;
}

interface Knowledge {
  id: number;
  section: string;
  title: string;
  body: string;
  source: string | null;
  status: "onayli" | "taslak";
  origin_session: number | null;
  // Birleşik ders: onaylanınca yerine geçtiği eski dersler (bir davranış, tek ders).
  merges: number[] | null;
}

interface Persona {
  ad: string;
  itiraz: string;
  durum: string;
}

interface SessionRow {
  id: number;
  persona: string;
  score: number | null;
  dims: Record<string, number>;
  lessons: number;
  note: string | null;
  created_at: string;
  ref_conv: number | null;
  benchmark: number | null;
}

interface SonarRow {
  kod: string;
  puan: number;
  alinti: string;
  dogrusu: string;
  konusan?: string;
}

interface SessionDetail extends SessionRow {
  transcript: string;
  analysis: { ozet?: string; sonar?: SonarRow[] };
}

interface Live {
  aktif_satici?: number;
  adet_12ay?: number;
  adet_toplam?: number;
  satici_30g?: number;
  siparis_30g?: number;
  siparis_saniye?: number;
  siparis_gunluk?: number;
  tarih?: string;
}

interface Stage {
  key: string;
  ad: string;
  detay: string;
  sahip: string;
  hedef: string;
  durum: "bitti" | "suruyor" | "bekliyor";
  bitti: string | null;
  oto: boolean;
  elle: boolean;
  gecikti: boolean;
}

interface Roadmap {
  stages: Stage[];
  done: number;
  total: number;
  yuzde: number;
  hedef: string;
  kalan_gun: number;
}

interface Overview {
  live: Live;
  roadmap: Roadmap;
  sections: Record<string, string>;
  personas: Record<string, Persona>;
  knowledge: Knowledge[];
  sessions: SessionRow[];
  report: {
    personas: { key: string; ad: string; count: number; last: number | null; avg: number | null }[];
    sessions: number;
    avg: number | null;
    pending_lessons: number;
    approved: number;
    real: { session: number; conv: number; temsilci: number; satican: number }[];
    real_diff: number | null;
  };
}

type Kind = "satican" | "temsilci";
const KIND_LABEL: Record<Kind, string> = { satican: "SatıCan", temsilci: "Temsilci" };

interface BlindItem {
  id: number;
  round: number;
  excerpt: string;
  rating: number | null;
  guess: Kind | null;
  kind?: Kind;
}

interface Blind {
  items: BlindItem[];
  summary: {
    rated: number;
    pending: number;
    satican: { n: number; avg: number | null };
    temsilci: { n: number; avg: number | null };
    isabet: number | null;
    ayirt_edilemiyor: boolean;
  };
}

const EMPTY = { section: "urun", title: "", body: "", source: "" };

function scoreBadge(score: number | null) {
  if (score === null) return <span className="badge neutral">—</span>;
  const tone = score >= 4 ? "good" : score >= 3 ? "warning" : "critical";
  return <span className={`badge ${tone}`}>{score.toFixed(1)}</span>;
}

// Ayrı sekme: ekip (temsilciler dahil) yalnız SatıCan'la konuşur; beyne, antrenmana ve karneye erişmez.
// Görüşmeler yine SONAR-41 ile puanlanır, çıkan dersler yönetici onayıyla beyne girer.
export function SatiCanTalkPage({ me }: { me: Me }) {
  return (
    <>
      <div className="page-head">
        <div>
          <h1>SatıCan'la Görüş</h1>
          <div className="sub">Müşteri rolünde SatıCan'la konuşun · her görüşme puanlanır ve SatıCan'ı geliştirir</div>
        </div>
      </div>
      <VoiceTry
        base="/api/satican-gorus"
        userId={me.email}
        canListen={(me.perms ?? []).some((p) => p === "*" || p === "satis/satican-arama")}
      />
    </>
  );
}

export function SatiCanPage() {
  const [view, setView] = useState<View>("bilgi");
  const { data, error, refresh } = usePolling<Overview>("/api/satican", 0);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Gelişim</h1>
          <div className="sub">SatıCan, Rexven'in yapay zekâ satışçısı · yol haritası, beyni, antrenmanı ve SONAR-41 karnesi</div>
        </div>
        <div className="seg" role="tablist" aria-label="SatıCan">
          {(Object.keys(VIEW_LABEL) as View[]).map((v) => (
            <button key={v} role="tab" aria-selected={view === v} className={view === v ? "on" : ""} onClick={() => setView(v)}>
              {VIEW_LABEL[v]}
            </button>
          ))}
        </div>
      </div>
      {error ? <div className="banner">{error.message}</div> : null}
      {data ? <RoadmapCard roadmap={data.roadmap} refresh={refresh} /> : null}
      {!data ? (
        <div className="empty">Yükleniyor…</div>
      ) : view === "bilgi" ? (
        <Brain data={data} refresh={refresh} />
      ) : view === "antrenman" ? (
        <Training data={data} />
      ) : view === "karne" ? (
        <Report data={data} />
      ) : (
        <BlindTest />
      )}
    </>
  );
}

const dayLabel = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("tr-TR", { day: "numeric", month: "short" });

function RoadmapCard({ roadmap, refresh }: { roadmap: Roadmap; refresh: () => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const current = roadmap.stages.find((s) => s.durum === "suruyor");
  const live = roadmap.stages.find((s) => s.key === "canli");

  const toggle = async (s: Stage) => {
    setBusy(true);
    setMsg(null);
    try {
      await api(`/api/satican/roadmap/${s.key}`, { method: "POST", body: JSON.stringify({ done: s.durum !== "bitti" }) });
      refresh();
    } catch (err) {
      setMsg(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card">
      <div className="card-head">
        <h2>Canlıya giden yol · {roadmap.done}/{roadmap.total}</h2>
        <span className="hint">
          {live?.bitti
            ? `canlıda · ilk canlı görüşme ${dayLabel(live.bitti)} · telefon Verimor'dan`
            : `ilk canlı görüşme ${dayLabel(roadmap.hedef)} · ${roadmap.kalan_gun > 0 ? `${roadmap.kalan_gun} gün kaldı` : "bugün"} · telefon Verimor'dan`}
        </span>
        <button className="btn sm" onClick={() => setOpen(!open)}>{open ? "Kapat" : "Ayrıntı"}</button>
      </div>
      <div className="card-body">
        <div className="sc-road" role="list" aria-label={`Yol haritası, ${roadmap.done} / ${roadmap.total} aşama bitti`}>
          {roadmap.stages.map((s) => (
            <div key={s.key} role="listitem" className={`sc-step ${s.durum}${s.gecikti ? " late" : ""}`} title={`${s.ad} · ${s.detay}`}>
              <span className="sc-bar" />
              <span className="sc-name">{s.ad}</span>
              <span className="sc-date">{s.bitti ? `✓ ${dayLabel(s.bitti)}` : dayLabel(s.hedef)}</span>
            </div>
          ))}
        </div>
        {current ? (
          <div className="sc-now">
            <strong>Şimdi: {current.ad}</strong> · {current.sahip}
            {current.gecikti ? <span className="badge critical">hedef {dayLabel(current.hedef)} geçti</span> : null}
            <div className="muted">{current.detay}</div>
          </div>
        ) : (
          <div className="sc-now"><strong>Tüm aşamalar bitti. SatıCan canlıda.</strong></div>
        )}
        {open ? (
          <table className="board">
            <thead>
              <tr><th>Aşama</th><th>Ne olacak</th><th>Kim</th><th>Hedef</th><th>Durum</th><th /></tr>
            </thead>
            <tbody>
              {roadmap.stages.map((s) => (
                <tr key={s.key}>
                  <td><strong>{s.ad}</strong></td>
                  <td>{s.detay}</td>
                  <td>{s.sahip}</td>
                  <td>{dayLabel(s.hedef)}</td>
                  <td>
                    {s.durum === "bitti" ? <span className="badge good">Bitti {s.bitti ? dayLabel(s.bitti) : ""}</span>
                      : s.durum === "suruyor" ? <span className={`badge ${s.gecikti ? "critical" : "warning"}`}>Sürüyor</span>
                      : <span className="badge neutral">Sırada</span>}
                  </td>
                  <td>
                    {s.durum !== "bitti" || s.elle ? (
                      <button className="btn sm" disabled={busy} onClick={() => toggle(s)}>
                        {s.durum === "bitti" ? "Geri al" : "Bitti"}
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        {msg ? <div className="muted">{msg}</div> : null}
      </div>
    </section>
  );
}

type Line = { who: "SatıCan" | "Siz"; text: string };
// Gelen: müşteri Rexven'i arar (telefon hattının varsayılanı); giden: SatıCan eğitime kaydolan kişiyi arar.
type Direction = "gelen" | "giden";
const DIRECTION_LABEL: Record<Direction, string> = { gelen: "Inbound", giden: "Outbound" };
const DIRECTION_SUB: Record<Direction, string> = { gelen: "Gelen arama", giden: "Giden arama" };
const DIRECTION_HINT: Record<Direction, string> = {
  gelen: "Siz Rexven'i ararsınız: yeni müşteri, üye, şikâyet ya da tedarikçi olabilirsiniz.",
  giden: "SatıCan sizi ücretsiz Etsy eğitimine kaydolmuş biri gibi arar.",
};

// Telefon + ok: gelen aramada ok telefona doğru, giden aramada dışarı.
function DirectionIcon({ dir }: { dir: Direction }) {
  const arrow = dir === "gelen" ? ["M21 3l-6 6", "M15 4v5h5"] : ["M15 9l6-6", "M16 3h5v5"];
  return (
    <svg className="sc-dir-ico" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z" />
      {arrow.map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
type Session = { endSession: () => Promise<void>; getId: () => string };

// Sesli deneme: tarayıcı mikrofonla SatıCan'ın ElevenLabs ajanına bağlanır (WebRTC). Anahtar sunucuda kalır;
// sayfa tek görüşmelik token alır. Kütüphane yalnız "Görüşmeyi başlat"a basılınca yüklenir.
function VoiceTry({ base, userId, canListen }: { base: string; userId: string; canListen: boolean }) {
  const [status, setStatus] = useState<"kapalı" | "bağlanıyor" | "açık">("kapalı");
  const [speaking, setSpeaking] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [convId, setConvId] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [callsKey, setCallsKey] = useState(0);
  const [dir, setDir] = useState<Direction>("gelen");
  const session = useRef<Session | null>(null);

  const start = async () => {
    setMsg(null);
    setLines([]);
    setConvId(null);
    setStatus("bağlanıyor");
    try {
      await navigator.mediaDevices.getUserMedia({ audio: true });
      const { token, acilis } = await api<{ token: string; acilis: string }>(`${base}/token?yon=${dir}`);
      const { Conversation } = await import("@elevenlabs/client");
      const conv = await Conversation.startSession({
        conversationToken: token,
        userId,
        overrides: { agent: { firstMessage: acilis } },
        connectionType: "webrtc",
        onConnect: () => setStatus("açık"),
        onDisconnect: () => {
          setStatus("kapalı");
          setSpeaking(false);
          session.current = null;
          // ElevenLabs görüşmeyi birkaç saniyede kapatır; süreler ondan sonra okunur.
          window.setTimeout(() => setCallsKey((k) => k + 1), 6000);
        },
        onModeChange: ({ mode }) => setSpeaking(mode === "speaking"),
        onMessage: ({ message, role }) =>
          setLines((prev) => [...prev, { who: role === "agent" ? "SatıCan" : "Siz", text: message }]),
        onError: (message) => setMsg(message),
      });
      session.current = conv;
      setConvId(conv.getId());
    } catch (err) {
      setStatus("kapalı");
      setMsg(err instanceof ApiError ? err.message : err instanceof DOMException ? "Mikrofon izni verilmedi." : String(err));
    }
  };

  const stop = async () => {
    await session.current?.endSession();
  };

  const live = status !== "kapalı";
  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Yeni görüşme</h2>
          <span className="hint">Müşteri rolünü siz oynarsınız · kulaklık önerilir</span>
        </div>
        <div className="card-body">
          <div className="sc-dirs" role="radiogroup" aria-label="Arama yönü">
            {(Object.keys(DIRECTION_LABEL) as Direction[]).map((d) => (
              <button
                key={d}
                role="radio"
                aria-checked={dir === d}
                className={`sc-dir${dir === d ? " on" : ""}`}
                disabled={live}
                onClick={() => setDir(d)}
              >
                <DirectionIcon dir={d} />
                <span className="sc-dir-text">
                  <strong>{DIRECTION_LABEL[d]}</strong>
                  <span className="muted">{DIRECTION_SUB[d]}</span>
                  <span className="sc-dir-hint">{DIRECTION_HINT[d]}</span>
                </span>
              </button>
            ))}
          </div>
          <div className="sc-start">
            {live ? (
              <button className="btn" disabled={status === "bağlanıyor"} onClick={stop}>Görüşmeyi bitir</button>
            ) : (
              <button className="btn primary" onClick={start}>Görüşmeyi başlat</button>
            )}
            {live || lines.length ? (
              <span className="sc-state">
                <strong>
                  {status === "bağlanıyor" ? "Bağlanıyor…" : status === "açık" ? (speaking ? "SatıCan konuşuyor" : "Sizi dinliyor") : "Görüşme bitti"}
                </strong>
                {convId ? <span className="muted"> · görüşme {convId}</span> : null}
              </span>
            ) : null}
          </div>
          {lines.length ? (
            <div className="sc-voice-log">
              {lines.map((l, i) => (
                <p key={i}><strong>{l.who}:</strong> {l.text}</p>
              ))}
            </div>
          ) : null}
          {msg ? <div className="banner">{msg}</div> : null}
        </div>
      </section>
      <section className="card">
        <div className="card-body">
          <CallTimes key={callsKey} path={`${base}/calls`} canListen={canListen} />
        </div>
      </section>
    </>
  );
}

type Call = {
  id: string;
  yon: Direction;
  kim: string | null;
  model: string | null;
  baslangic: number | null;
  sure_sn: number | null;
  cevaplar: number[];
  medyan: number | null;
  en_uzun: number | null;
  hizli_oran: number | null;
  maliyet_usd: number | null;
  puanlanir: boolean;
  oturum: number | null;
  sonar: number | null;
  ders: number | null;
};

const sec = (v: number) => `${v.toLocaleString("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} sn`;
const callWhen = (unix: number) =>
  new Date(unix * 1000).toLocaleString("tr-TR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

// Cevap süresi: müşteri sustuktan SatıCan'ın ilk sesine kadar, ElevenLabs'in her cevap için ölçtüğü değer.
function CallTimes({ path, canListen }: { path: string; canListen: boolean }) {
  const { data, error } = usePolling<{ calls: Call[]; iyi: number; orta: number }>(path, 0);
  if (error) return <div className="muted">Cevap süreleri okunamadı: {error.message}</div>;
  if (!data) return <div className="muted">Cevap süreleri yükleniyor…</div>;
  const tone = (v: number | null) => (v == null ? "neutral" : v <= data.iyi ? "good" : v <= data.orta ? "warning" : "critical");
  const all = data.calls.flatMap((c) => c.cevaplar).sort((a, b) => a - b);
  return (
    <div className="sc-calls">
      <h3>
        Cevap süreleri
        {all.length ? (
          <span className="muted"> · son {data.calls.length} görüşmede ortanca {sec(all[Math.floor(all.length / 2)])}, hedef {sec(data.iyi)} altı</span>
        ) : null}
      </h3>
      {data.calls.length ? (
        <div className="table-wrap">
          <table className="board">
          <thead>
            <tr><th>Ne zaman</th><th>Yön</th><th>Kim</th><th>Süre</th><th>Ortanca</th><th>En uzun</th><th>1 sn altı</th><th>Her cevap</th><th>SONAR-41</th><th>Maliyet</th>{canListen ? <th>Kayıt</th> : null}</tr>
          </thead>
          <tbody>
            {data.calls.map((c) => (
              <tr key={c.id} title={`${c.id} · ${c.model ?? "model yok"}`}>
                <td>{c.baslangic ? callWhen(c.baslangic) : "-"}</td>
                <td>{DIRECTION_LABEL[c.yon]}</td>
                <td>{c.kim ? c.kim.split("@")[0] : "-"}</td>
                <td>{c.sure_sn != null ? `${Math.floor(c.sure_sn / 60)}:${String(c.sure_sn % 60).padStart(2, "0")}` : "-"}</td>
                <td><span className={`badge ${tone(c.medyan)}`}>{c.medyan != null ? sec(c.medyan) : "-"}</span></td>
                <td>{c.en_uzun != null ? sec(c.en_uzun) : "-"}</td>
                <td>{c.hizli_oran != null ? `%${Math.round(c.hizli_oran * 100)}` : "-"}</td>
                <td className="wrap">{c.cevaplar.map((v) => v.toLocaleString("tr-TR", { maximumFractionDigits: 1 })).join(" · ") || "-"}</td>
                <td>
                  {c.oturum != null ? (
                    <>{c.sonar != null ? <strong>{c.sonar.toLocaleString("tr-TR", { maximumFractionDigits: 1 })}</strong> : "-"}{c.ders ? <span className="muted"> · {c.ders} ders onayda</span> : null}</>
                  ) : c.puanlanir ? <span className="badge neutral">puanlanacak</span> : <span className="muted">kısa</span>}
                </td>
                <td>{c.maliyet_usd != null ? `${c.maliyet_usd.toLocaleString("tr-TR", { minimumFractionDigits: 2 })} $` : "-"}</td>
                {canListen ? <td>{c.sure_sn ? <Recording id={c.id} /> : "-"}</td> : null}
              </tr>
            ))}
          </tbody>
        </table>
          </div>
      ) : (
        <div className="muted">Henüz görüşme yok.</div>
      )}
      <div className="muted">
        Her görüşme SONAR-41 ile puanlanır; hatalar Bilgi sekmesine taslak ders olarak düşer. Doğrusunu düzeltip onayladığınız ders beyne girer, onaysız hiçbir şey girmez.
      </div>
    </div>
  );
}

function Brain({ data, refresh }: { data: Overview; refresh: () => void }) {
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const formRef = useRef<HTMLElement>(null);

  const edit = (k: Knowledge) => {
    setEditing(k.id);
    setForm({ section: k.section, title: k.title, body: k.body, source: k.source ?? "" });
    formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      refresh();
    } catch (err) {
      setMsg(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const save = () =>
    run(async () => {
      const body = JSON.stringify({ ...form, source: form.source || null, status: "onayli" });
      if (editing) await api(`/api/satican/knowledge/${editing}`, { method: "PATCH", body });
      else await api("/api/satican/knowledge", { method: "POST", body });
      setForm(EMPTY);
      setEditing(null);
    });

  const drafts = data.knowledge.filter((k) => k.status === "taslak");
  const titleOf = new Map(data.knowledge.map((k) => [k.id, k.title]));
  const live = data.live;
  const n = (v?: number) => (v === undefined ? "—" : v.toLocaleString("tr-TR"));

  return (
    <>
      <section className="card" ref={formRef}>
        <div className="card-head">
          <h2>{editing ? "Bilgiyi düzenle" : "SatıCan'a öğret"}</h2>
          <span className="hint">ürün, fiyat, itiraz cevabı, rakip, güçlü/zayıf yön · kaydedilen bilgi onaylı girer</span>
        </div>
        <div className="card-body">
          <div className="f-grid">
            <label className="f-field">
              <span>Bölüm</span>
              <select className="f-input" value={form.section} onChange={(e) => setForm({ ...form, section: e.target.value })}>
                {Object.entries(data.sections).map(([k, v]) => (
                  <option key={k} value={k}>{v}</option>
                ))}
              </select>
            </label>
            <label className="f-field">
              <span>Başlık</span>
              <input className="f-input" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            </label>
            <label className="f-field">
              <span>Kaynak (bağlantı ya da not)</span>
              <input className="f-input" value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })} />
            </label>
          </div>
          <label className="f-field">
            <span>İçerik · canlı rakam için yaz: {"{aktif_satici} {adet_12ay} {adet_toplam} {satici_30g} {siparis_30g} {siparis_saniye} {siparis_gunluk}"}</span>
            <textarea className="f-input" rows={5} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
          </label>
          <div className="f-actions">
            <button className="btn primary" disabled={busy || form.title.trim().length < 2 || form.body.trim().length < 2} onClick={save}>
              {editing ? "Kaydet" : "Öğret"}
            </button>
            {editing ? <button className="btn" onClick={() => { setEditing(null); setForm(EMPTY); }}>Vazgeç</button> : null}
            {msg ? <span className="muted">{msg}</span> : null}
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Pusula'dan canlı rakamlar</h2>
          <span className="hint">SatıCan'ın talimatına her görüşmede güncel girer · sitedeki rakamlardan önceliklidir</span>
        </div>
        <div className="card-body">
          <table className="board">
            <tbody>
              <tr><td>Aktif satıcı (son 12 ayda en az bir satış)</td><td>{n(live.aktif_satici)}</td></tr>
              <tr><td>Üyelerin son 12 ayda sattığı ürün</td><td>{n(live.adet_12ay)}</td></tr>
              <tr><td>Üyelerin toplam sattığı ürün</td><td>{n(live.adet_toplam)}</td></tr>
              <tr><td>Son 30 günde Rexven'den sipariş gönderen üye · sipariş</td><td>{n(live.satici_30g)} · {n(live.siparis_30g)}</td></tr>
              <tr><td>Sipariş hızı (son 30 gün)</td><td>{live.siparis_saniye ? `her ${live.siparis_saniye} saniyede bir · günde ${n(live.siparis_gunluk)}` : "—"}</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      {drafts.length ? (
        <section className="card">
          <div className="card-head">
            <h2>Onay bekleyen · {drafts.length}</h2>
            <span className="hint">antrenman hataları ve içe aktarılan bilgi · onaylanan SatıCan'ın beynine girer</span>
            <button className="btn sm primary" disabled={busy} onClick={() => run(() => api("/api/satican/knowledge/approve", { method: "POST", body: JSON.stringify({ ids: drafts.map((d) => d.id) }) }))}>
              Tümünü onayla
            </button>
          </div>
          <div className="card-body">
            {drafts.map((k) => (
              <KnowledgeItem key={k.id} k={k} live={data.live} sections={data.sections} busy={busy}
                replaces={(k.merges ?? []).map((id) => titleOf.get(id) ?? `#${id}`)}
                onApprove={() => run(() => api("/api/satican/knowledge/approve", { method: "POST", body: JSON.stringify({ ids: [k.id] }) }))}
                onEdit={() => edit(k)}
                onRemove={() => run(() => api(`/api/satican/knowledge/${k.id}`, { method: "DELETE" }))} />
            ))}
          </div>
        </section>
      ) : null}

      {Object.entries(data.sections).map(([key, label]) => {
        const items = data.knowledge.filter((k) => k.section === key && k.status === "onayli");
        return (
          <section className="card" key={key}>
            <div className="card-head">
              <h2>{label}</h2>
              <span className="hint">{items.length ? `${items.length} bilgi` : "henüz bilgi yok"}</span>
            </div>
            {items.length ? (
              <div className="card-body">
                {items.map((k) => (
                  <KnowledgeItem key={k.id} k={k} live={data.live} sections={data.sections} busy={busy}
                    onEdit={() => edit(k)}
                    onRemove={() => run(() => api(`/api/satican/knowledge/${k.id}`, { method: "DELETE" }))} />
                ))}
              </div>
            ) : null}
          </section>
        );
      })}
    </>
  );
}

// Talimattaki gibi yuvarlak alt sınır (pusula/satican.py spoken): 1.042 → "1.000", 717.654 → "710 bin".
function spoken(v: number): string {
  if (v >= 1_000_000) return `${Math.floor(v / 1_000_000)} milyon`;
  if (v >= 10_000) return `${Math.floor(v / 10_000) * 10} bin`;
  if (v >= 1_000) return (Math.floor(v / 1_000) * 1_000).toLocaleString("tr-TR");
  return String(v);
}

const LIVE_KEYS = ["aktif_satici", "adet_12ay", "adet_toplam", "satici_30g", "siparis_30g", "siparis_saniye", "siparis_gunluk"] as const;

// Bilgi metnindeki {adet_toplam} gibi yer tutucular Pusula'daki güncel rakamla gösterilir
function fillLive(body: string, live: Live): string {
  return LIVE_KEYS.reduce((s, key) => {
    const v = live[key];
    return s.split(`{${key}}`).join(v === undefined ? "[rakam yok]" : spoken(v));
  }, body);
}

function KnowledgeItem({ k, live, sections, busy, replaces, onApprove, onEdit, onRemove }: {
  k: Knowledge;
  replaces?: string[];
  live: Live;
  sections: Record<string, string>;
  busy: boolean;
  onApprove?: () => void;
  onEdit: () => void;
  onRemove: () => void;
}) {
  return (
    <div className="cv-detail-row">
      <div className="cv-detail-head">
        <strong>{k.title}</strong>
        {k.status === "taslak" ? <span className="badge neutral">{sections[k.section]}</span> : null}
        {k.source ? <span className="muted"> · {k.source}</span> : null}
      </div>
      <div style={{ whiteSpace: "pre-wrap" }}>{fillLive(k.body, live)}</div>
      {replaces?.length ? (
        <div className="muted">Onaylarsan şu dersler bunun içinde birleşir ve beyinden çıkar: {replaces.join(" · ")}</div>
      ) : null}
      <div className="card-actions">
        {onApprove ? <button className="btn sm primary" disabled={busy} onClick={onApprove}>Onayla</button> : null}
        <button className="btn sm" disabled={busy} onClick={onEdit}>Düzenle</button>
        <button className="btn sm" disabled={busy} onClick={onRemove}>Sil</button>
      </div>
    </div>
  );
}

function Training({ data }: { data: Overview }) {
  const [open, setOpen] = useState<number | null>(null);
  const detail = usePolling<SessionDetail>(open ? `/api/satican/sessions/${open}` : null, 0);

  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Sanal müşteriler</h2>
          <span className="hint">hazır tipler; ayrıca gerçek görüşmelerden müşteriler (gercek:&lt;no&gt;) · her biriyle deneme görüşmesi yapılır</span>
        </div>
        <div className="card-body">
          <table className="board">
            <tbody>
              {Object.entries(data.personas).map(([k, p]) => (
                <tr key={k}>
                  <td><strong>{p.ad}</strong></td>
                  <td>{p.durum}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Deneme görüşmeleri</h2>
          <span className="hint">SONAR-41 ile puanlanır · satıra tıkla: transkript ve hatalar</span>
        </div>
        <div className="card-body">
          {data.sessions.length ? (
            <table className="board">
              <thead>
                <tr><th>#</th><th>Müşteri</th><th>Puan</th><th>Aynı müşteride temsilci</th><th>Yeni ders</th><th>Tarih</th></tr>
              </thead>
              <tbody>
                {data.sessions.map((s) => (
                  <tr key={s.id} onClick={() => setOpen(open === s.id ? null : s.id)} style={{ cursor: "pointer" }}>
                    <td>{s.id}</td>
                    <td>{personaName(s.persona, data.personas)}</td>
                    <td>{scoreBadge(s.score === null ? null : Number(s.score))}</td>
                    <td>{s.benchmark === null ? "—" : scoreBadge(Number(s.benchmark))}</td>
                    <td>{s.lessons}</td>
                    <td>{new Date(s.created_at).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" })}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="empty">Henüz deneme görüşmesi yok. Antrenman Claude Code oturumunda başlatılır.</div>
          )}
        </div>
      </section>

      {open && detail.data ? (
        <section className="card">
          <div className="card-head">
            <h2>Görüşme #{detail.data.id}</h2>
            <span className="hint">{detail.data.analysis.ozet}</span>
          </div>
          <div className="card-body">
            {(detail.data.analysis.sonar ?? []).filter((r) => r.puan <= 2).map((r) => (
              <div key={r.kod} className="cv-detail-row">
                <strong>{r.kod}</strong> {scoreBadge(r.puan)}
                {r.alinti ? (
                  <div className="cv-quote">
                    {r.konusan === "musteri" ? "Müşteri: " : ""}“{r.alinti}”
                  </div>
                ) : null}
                {r.dogrusu ? <div>Doğrusu: {r.dogrusu}</div> : null}
              </div>
            ))}
            <pre className="cv-transcript" style={{ whiteSpace: "pre-wrap" }}>{detail.data.transcript}</pre>
          </div>
        </section>
      ) : null}
    </>
  );
}

function Report({ data }: { data: Overview }) {
  const r = data.report;
  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Genel</h2>
          <span className="hint">telefona çıkma eşiği: ortalama SONAR puanı en iyi temsilcinin seviyesinde</span>
        </div>
        <div className="card-body">
          <table className="board">
            <tbody>
              <tr><td>Deneme görüşmesi</td><td>{r.sessions}</td></tr>
              <tr><td>Ortalama SONAR puanı</td><td>{scoreBadge(r.avg)}</td></tr>
              <tr><td>Beyindeki onaylı bilgi</td><td>{r.approved}</td></tr>
              <tr><td>Onay bekleyen ders</td><td>{r.pending_lessons}</td></tr>
            </tbody>
          </table>
        </div>
      </section>
      <section className="card">
        <div className="card-head">
          <h2>Aynı müşteride SatıCan ve temsilci</h2>
          <span className="hint">gerçek görüşmelerden müşteriler · SONAR-41 puanı · asıl ölçü bu fark</span>
        </div>
        <div className="card-body">
          {r.real.length ? (
            <table className="board">
              <thead>
                <tr><th>Gerçek görüşme</th><th>Temsilci</th><th>SatıCan</th><th>Fark</th></tr>
              </thead>
              <tbody>
                {r.real.map((x) => (
                  <tr key={x.session}>
                    <td>#{x.conv}</td>
                    <td>{scoreBadge(x.temsilci)}</td>
                    <td>{scoreBadge(x.satican)}</td>
                    <td>{(x.satican - x.temsilci > 0 ? "+" : "") + (x.satican - x.temsilci).toFixed(1)}</td>
                  </tr>
                ))}
                <tr>
                  <td><strong>Ortalama fark</strong></td><td /><td />
                  <td><strong>{r.real_diff === null ? "—" : (r.real_diff > 0 ? "+" : "") + r.real_diff.toFixed(2)}</strong></td>
                </tr>
              </tbody>
            </table>
          ) : (
            <div className="empty">Henüz gerçek müşteriyle antrenman yok.</div>
          )}
        </div>
      </section>
      <section className="card">
        <div className="card-head">
          <h2>Müşteri tipine göre</h2>
          <span className="hint">son görüşme ve ortalama · her müşteri tipinde geçer not 4</span>
        </div>
        <div className="card-body">
          <table className="board">
            <thead>
              <tr><th>Müşteri</th><th>Görüşme</th><th>Son</th><th>Ortalama</th></tr>
            </thead>
            <tbody>
              {r.personas.map((p) => (
                <tr key={p.key}>
                  <td>{p.ad}</td>
                  <td>{p.count}</td>
                  <td>{scoreBadge(p.last)}</td>
                  <td>{scoreBadge(p.avg)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function BlindTest() {
  const { data, error, refresh } = usePolling<Blind>("/api/satican/blind", 0);
  const [rating, setRating] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [reveal, setReveal] = useState<{ kind: Kind; guess: Kind } | null>(null);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
    } catch (err) {
      setMsg(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  if (error) return <div className="banner">{error.message}</div>;
  if (!data) return <div className="empty">Yükleniyor…</div>;
  const next = data.items.find((i) => i.rating === null);
  const sm = data.summary;

  const submit = (guess: Kind) =>
    run(async () => {
      if (!next || rating === null) return;
      const res = await api<{ kind: Kind }>(`/api/satican/blind/${next.id}`, { method: "POST", body: JSON.stringify({ rating, guess }) });
      setReveal({ kind: res.kind, guess });
      setRating(null);
      refresh();
    });

  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Sonuç</h2>
          <span className="hint">hakem sensin · yapay zekâyı ayırt edemiyor ve aynı puanı veriyorsan SatıCan telefona hazır</span>
          <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api("/api/satican/blind/round", { method: "POST", body: JSON.stringify({ n: 10 }) }); refresh(); })}>
            Yeni tur
          </button>
        </div>
        <div className="card-body">
          <table className="board">
            <tbody>
              <tr><td>"Bu kişiden alır mıydım" · SatıCan</td><td>{scoreBadge(sm.satican.avg)} <span className="muted">({sm.satican.n})</span></td></tr>
              <tr><td>"Bu kişiden alır mıydım" · Temsilci</td><td>{scoreBadge(sm.temsilci.avg)} <span className="muted">({sm.temsilci.n})</span></td></tr>
              <tr><td>Tahmin isabetin (yazı tura %50)</td><td>{sm.isabet === null ? "—" : `%${Math.round(sm.isabet * 100)}`}</td></tr>
              <tr><td>Yapay zekâ ayırt edilemiyor mu</td><td>{sm.ayirt_edilemiyor ? <span className="badge good">Evet</span> : <span className="badge neutral">Henüz değil</span>}</td></tr>
            </tbody>
          </table>
          {msg ? <div className="muted">{msg}</div> : null}
        </div>
      </section>

      {reveal ? (
        <div className="banner">
          Bu kesit <strong>{KIND_LABEL[reveal.kind]}</strong> görüşmesiydi · tahminin {reveal.kind === reveal.guess ? "doğru" : "yanlış"}.
        </div>
      ) : null}

      {next ? (
        <section className="card">
          <div className="card-head">
            <h2>Kesit {data.items.filter((i) => i.rating !== null).length + 1} / {data.items.length}</h2>
            <span className="hint">isimler ve açılış silindi · önce puan ver, sonra tahmin et</span>
          </div>
          <div className="card-body">
            <pre className="cv-transcript" style={{ whiteSpace: "pre-wrap" }}>{next.excerpt}</pre>
            <div className="f-actions">
              <span>Bu temsilciden alır mıydın?</span>
              <div className="chips" role="group" aria-label="Puan">
                {[1, 2, 3, 4, 5].map((v) => (
                  <button key={v} className={`chip${rating === v ? " on" : ""}`} aria-pressed={rating === v} onClick={() => setRating(v)}>{v}</button>
                ))}
              </div>
            </div>
            <div className="f-actions">
              <span>Kim konuşuyor?</span>
              <button className="btn" disabled={busy || rating === null} onClick={() => submit("temsilci")}>İnsan temsilci</button>
              <button className="btn" disabled={busy || rating === null} onClick={() => submit("satican")}>Yapay zekâ</button>
            </div>
          </div>
        </section>
      ) : (
        <div className="empty">Puanlanacak kesit yok. Antrenmandan sonra "Yeni tur" ile 10 kesitlik tur aç.</div>
      )}
    </>
  );
}
