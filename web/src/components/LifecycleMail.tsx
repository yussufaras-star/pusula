import { useEffect, useMemo, useState } from "react";

import { api, ApiError } from "../api";
import { crmContact, int } from "../format";
import { type Anchor, type Audience, type Preset, PRESETS } from "./lifecycleDrafts";

// Müşteriyi elde tutma ekibi (Retention.tsx ile aynı).
const TEAM = ["Nihat Kemer", "Burcu Özkan"];

const AUDIENCE_LABEL: Record<Audience, string> = {
  hepsi: "Tüm aboneler",
  yeni: "Yalnız yeni müşteriler",
  yenileyen: "Yalnız yenileyenler",
};

interface Template {
  id: string;
  name: string;
  subject: string;
  folder: string;
}

interface Coming {
  contact_id: string;
  name: string | null;
  owner: string | null;
  tarih: string;
  bitis: string;
}

interface Step {
  id: number;
  created_by: string;
  name: string;
  anchor: Anchor;
  days: number;
  audience: Audience;
  owner_name: string | null;
  template_id: string;
  template_name: string | null;
  subject: string | null;
  active: boolean;
  zaman: string;
  sonuc: { teslim: number; atlandi: number; hata: number; son: string | null };
  yaklasan: Coming[];
  yaklasan_sayi: number;
}

interface SendRow {
  contact_id: string;
  name: string | null;
  email: string | null;
  status: "teslim" | "atlandi" | "hata";
  detail: string | null;
  sent_at: string;
}

interface Draft {
  name: string;
  anchor: Anchor;
  days: number;
  audience: Audience;
  owner_name: string;
  template_id: string;
  active: boolean;
}

const EMPTY: Draft = { name: "", anchor: "baslangic", days: 0, audience: "hepsi", owner_name: "", template_id: "", active: true };
const STATUS: Record<SendRow["status"], [string, string]> = {
  teslim: ["good", "Gönderildi"],
  atlandi: ["neutral", "Atlandı"],
  hata: ["critical", "Hata · yeniden denenecek"],
};
const dt = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const day = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "short" });

/** Aboneliğin belli günlerinde kendiliğinden giden Zoho şablonları: onboarding,
 * ara kontroller, bitişe kala yenileme teklifi. Gönderimi saatlik akış yapar. */
export function LifecycleMail() {
  const [steps, setSteps] = useState<Step[] | null>(null);
  const [grace, setGrace] = useState(7);
  const [templates, setTemplates] = useState<Template[] | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [preset, setPreset] = useState<Preset | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [sends, setSends] = useState<SendRow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = () =>
    api<{ adimlar: Step[]; gun: number }>("/api/mail/lifecycle")
      .then((r) => {
        setSteps(r.adimlar);
        setGrace(r.gun);
      })
      .catch((e) => {
        setSteps([]);
        setErr(e instanceof ApiError ? e.message : "Adımlar okunamadı");
      });

  useEffect(() => {
    load();
    api<Template[]>("/api/mail/templates")
      .then(setTemplates)
      .catch(() => setTemplates([]));
  }, []);

  useEffect(() => {
    setSends(null);
    if (open !== null)
      api<SendRow[]>(`/api/mail/lifecycle/${open}/sends`)
        .then(setSends)
        .catch(() => setSends([]));
  }, [open]);

  const folders = useMemo(() => {
    const out = new Map<string, Template[]>();
    for (const t of templates ?? []) out.set(t.folder || "Diğer", [...(out.get(t.folder || "Diğer") ?? []), t]);
    return [...out.entries()];
  }, [templates]);

  function startNew(p?: Preset) {
    setEditing(null);
    setPreset(p ?? null);
    setErr(null);
    // Yeni müşterinin sahibi çoğu zaman satan temsilcidir: varsayılan tüm sahipler.
    setDraft({ ...EMPTY, ...(p?.draft ?? {}) });
  }

  function startEdit(s: Step) {
    setEditing(s.id);
    setPreset(null);
    setErr(null);
    setDraft({
      name: s.name,
      anchor: s.anchor,
      days: s.days,
      audience: s.audience,
      owner_name: s.owner_name ?? "",
      template_id: s.template_id,
      active: s.active,
    });
  }

  async function save() {
    if (!draft) return;
    setBusy(true);
    setErr(null);
    try {
      await api(editing === null ? "/api/mail/lifecycle" : `/api/mail/lifecycle/${editing}`, {
        method: editing === null ? "POST" : "PUT",
        body: JSON.stringify({ ...draft, owner_name: draft.owner_name || null }),
      });
      setDraft(null);
      setEditing(null);
      await load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Adım kaydedilemedi");
    } finally {
      setBusy(false);
    }
  }

  async function toggle(s: Step) {
    await api(`/api/mail/lifecycle/${s.id}/active`, { method: "POST", body: JSON.stringify({ active: !s.active }) });
    load();
  }

  async function remove(s: Step) {
    if (!window.confirm(`"${s.name}" adımı silinsin mi? Gönderim geçmişi de silinir.`)) return;
    await api(`/api/mail/lifecycle/${s.id}`, { method: "DELETE" });
    if (open === s.id) setOpen(null);
    load();
  }

  const ready = !!draft && draft.name.trim() !== "" && draft.template_id !== "" && draft.days >= 0 && draft.days <= 365;
  const shown = steps?.find((s) => s.id === open);

  return (
    <section className="card">
      <div className="card-head">
        <h2>Otomatik takip mailleri</h2>
        <span className="hint">
          aboneliğin belli günlerinde kendiliğinden gider · her müşteriye dönemde bir kez · satıra tıkla: kimlere gidecek, kimlere gitti
        </span>
      </div>
      <div className="card-body mail-composer">
        <p className="muted fn-note">
          Müşteri yalnız ödeme zamanı aranmasın: abonelik başlarken onboarding, aralarda “her şey yolunda mı”, bitişe yakın
          yenileme teklifi. Abonelik başlangıcı ve bitişi churn kartındaki kuraldan gelir (erken yenileyenin dönemi yeni satıştan
          başlar, free'ye çekilen müşteriye gitmez). Mail adımı kuranın Zoho adresinden, 09:00–19:00 arası saatlik gider; günü
          kaçarsa {int(grace)} gün içinde yine gider.
        </p>

        {err ? <div className="banner error">{err}</div> : null}

        {steps === null ? (
          <p className="muted">Yükleniyor…</p>
        ) : !steps.length ? (
          <p className="muted">Henüz adım yok. Aşağıdan hazır bir adımla başlayın.</p>
        ) : (
          <div className="table-wrap">
            <table className="board">
              <thead>
                <tr>
                  <th>Adım</th>
                  <th>Ne zaman</th>
                  <th>Kimlere</th>
                  <th>Şablon</th>
                  <th className="num">14 günde</th>
                  <th className="num">Gönderildi</th>
                  <th className="num">Atlandı</th>
                  <th className="num">Hata</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {steps.map((s) => (
                  <tr key={s.id} className={`mail-pick${s.active ? "" : " lc-off"}`} onClick={() => setOpen(open === s.id ? null : s.id)}>
                    <td className="name">
                      {s.name}
                      {!s.active ? <span className="sub"> durdu</span> : null}
                    </td>
                    <td>{s.zaman}</td>
                    <td className="muted">
                      {AUDIENCE_LABEL[s.audience]}
                      {s.owner_name ? ` · ${s.owner_name}` : ""}
                    </td>
                    <td className="muted" title={s.subject ?? ""}>
                      {s.template_name || "—"}
                    </td>
                    <td className="num">{int(s.yaklasan_sayi)}</td>
                    <td className="num">{int(s.sonuc.teslim)}</td>
                    <td className="num">{s.sonuc.atlandi ? int(s.sonuc.atlandi) : "—"}</td>
                    <td className="num">{s.sonuc.hata ? <b className="warn-text">{int(s.sonuc.hata)}</b> : "—"}</td>
                    <td className="lc-actions" onClick={(e) => e.stopPropagation()}>
                      <button className="link-btn" onClick={() => toggle(s)}>
                        {s.active ? "durdur" : "başlat"}
                      </button>
                      <button className="link-btn" onClick={() => startEdit(s)}>
                        düzenle
                      </button>
                      <button className="link-btn" onClick={() => remove(s)}>
                        sil
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {shown ? (
          <div className="lc-detail">
            <div>
              <h3>Önümüzdeki 14 gün</h3>
              {!shown.yaklasan.length ? (
                <p className="muted">Bu adıma 14 gün içinde düşen müşteri yok.</p>
              ) : (
                <div className="table-wrap mail-people">
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Gün</th>
                        <th>Müşteri</th>
                        <th>Sahip</th>
                        <th>Abonelik bitişi</th>
                      </tr>
                    </thead>
                    <tbody>
                      {shown.yaklasan.map((r) => (
                        <tr key={r.contact_id}>
                          <td>{day.format(new Date(r.tarih))}</td>
                          <td className="name">
                            <a href={crmContact(r.contact_id)} target="_blank" rel="noreferrer">
                              {r.name || "—"}
                            </a>
                          </td>
                          <td className="muted">{r.owner || "—"}</td>
                          <td className="muted">{day.format(new Date(r.bitis))}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div>
              <h3>Son gönderimler</h3>
              {sends === null ? (
                <p className="muted">Yükleniyor…</p>
              ) : !sends.length ? (
                <p className="muted">Henüz gönderim yok.</p>
              ) : (
                <div className="table-wrap mail-people">
                  <table className="board">
                    <thead>
                      <tr>
                        <th>Zaman</th>
                        <th>Müşteri</th>
                        <th>Sonuç</th>
                        <th>Ayrıntı</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sends.map((r) => (
                        <tr key={`${r.contact_id}-${r.sent_at}`}>
                          <td>{dt.format(new Date(r.sent_at))}</td>
                          <td className="name">
                            <a href={crmContact(r.contact_id)} target="_blank" rel="noreferrer">
                              {r.name || "—"}
                            </a>
                          </td>
                          <td>
                            <span className={`badge ${STATUS[r.status][0]}`}>{STATUS[r.status][1]}</span>
                          </td>
                          <td className="muted">{r.detail || r.email || ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        ) : null}

        {draft ? (
          <div className="lc-form">
            <h3>{editing === null ? "Yeni adım" : "Adımı düzenle"}</h3>
            <div className="ticket-row">
              <input
                className="ticket-input lc-name"
                placeholder="Adım adı (ör. 3. ay · mağaza ve satışlar)"
                value={draft.name}
                maxLength={120}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              />
            </div>
            <div className="ticket-row">
              <div className="seg" role="radiogroup" aria-label="Çapa">
                {(["baslangic", "bitis"] as Anchor[]).map((a) => (
                  <button key={a} role="radio" aria-checked={draft.anchor === a} className={draft.anchor === a ? "on" : ""} onClick={() => setDraft({ ...draft, anchor: a })}>
                    {a === "baslangic" ? "Abonelik başlangıcından" : "Abonelik bitişinden"}
                  </button>
                ))}
              </div>
              <label className="field lc-days">
                <input
                  type="number"
                  min={0}
                  max={365}
                  value={draft.days}
                  onChange={(e) => setDraft({ ...draft, days: Math.max(0, Math.min(365, Number(e.target.value) || 0)) })}
                />
                {draft.anchor === "baslangic" ? "gün sonra" : "gün önce"}
              </label>
            </div>
            <div className="ticket-row">
              <label className="field">
                Kimlere
                <select value={draft.audience} onChange={(e) => setDraft({ ...draft, audience: e.target.value as Audience })}>
                  {(Object.keys(AUDIENCE_LABEL) as Audience[]).map((a) => (
                    <option key={a} value={a}>
                      {AUDIENCE_LABEL[a]}
                    </option>
                  ))}
                </select>
              </label>
              <div className="chips" role="group" aria-label="Müşteri sahibi">
                {["", ...TEAM].map((o) => (
                  <button key={o || "all"} className={`chip${draft.owner_name === o ? " on" : ""}`} aria-pressed={draft.owner_name === o} onClick={() => setDraft({ ...draft, owner_name: o })}>
                    {o || "Tüm sahipler"}
                  </button>
                ))}
              </div>
            </div>
            <label className="field mail-template">
              Şablon
              <select value={draft.template_id} onChange={(e) => setDraft({ ...draft, template_id: e.target.value })} disabled={!templates}>
                <option value="">{templates ? "Zoho şablonu seçin" : "Zoho'dan okunuyor…"}</option>
                {folders.map(([folder, list]) => (
                  <optgroup key={folder} label={folder}>
                    {list.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
            {preset ? <DraftText preset={preset} /> : null}
            <div className="ticket-actions">
              <button className="btn" disabled={busy} onClick={() => { setDraft(null); setEditing(null); }}>
                Vazgeç
              </button>
              <button className="btn primary" disabled={busy || !ready} onClick={save}>
                {editing === null ? "Adımı ekle" : "Kaydet"}
              </button>
            </div>
            <p className="muted fn-note">
              Şablonu önce Zoho'da yazın: Ayarlar → Şablonlar → E-posta Şablonları → Kişiler → yeni şablon; taslağı yapıştırıp
              kaydedin, sonra burada seçin. “Kendime test gönder” için yukarıdaki toplu maili kullanabilirsiniz.
              Fiyat teklifi ve kampanya içeren mailler için müşterinin İYS izni gerekir.
            </p>
          </div>
        ) : (
          <div className="ticket-row">
            <span className="muted">Hazır adım:</span>
            <div className="chips">
              {PRESETS.map((p) => (
                <button key={p.label} className="chip" onClick={() => startNew(p)}>
                  {p.label}
                </button>
              ))}
            </div>
            <button className="btn" onClick={() => startNew()}>
              Boş adım
            </button>
          </div>
        )}

      </div>
    </section>
  );
}


/** Mail taslakları: Zoho bağlantısından bağımsız görünür (şablonu Zoho'da hazırlamak
 * için bağlantı gerekmez). */
export function LifecycleDrafts() {
  return (
    <section className="card">
      <div className="card-head">
        <h2>Takip maili taslakları</h2>
        <span className="hint">ödeme döneminden önce üç durum maili + hoş geldiniz ve yenileme · Zoho şablonuna yapıştırın</span>
      </div>
      <div className="card-body lc-drafts">
        <p className="muted fn-note">
          Takvim: hoş geldiniz (ilk gün) → 1. ay mağazanızı açtınız mı → 4. ay satışlar nasıl → 9. ay memnuniyet (yenileme
          kararından önce sorunu çözmeye zaman kalsın) → bitişe 1 ay kala yenileme. Her mailde sorunlar için elde tutma
          operasyonu sorumlusu Yusuf Aras'ın adresi var; yanıtlar maili gönderen kişiye düşer. Zoho'da: Ayarlar → Şablonlar →
          E-posta Şablonları → Kişiler → yeni şablon.
        </p>
        {PRESETS.map((p) => (
          <DraftText key={p.key} preset={p} />
        ))}
      </div>
    </section>
  );
}

/** Taslak: Zoho şablonuna yapıştırılacak konu ve metin, kopyala düğmeli. */
function DraftText({ preset }: { preset: Preset }) {
  const [copied, setCopied] = useState<string | null>(null);

  async function copy(what: "konu" | "metin", text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
      window.setTimeout(() => setCopied(null), 1500);
    } catch {
      setCopied(null);
    }
  }

  return (
    <div className="lc-draft">
      <div className="lc-draft-head">
        <b>{preset.label}</b>
        <span className="muted">
          Konu: {preset.subject}
        </span>
        <button className="link-btn" onClick={() => copy("konu", preset.subject)}>
          {copied === "konu" ? "kopyalandı" : "konuyu kopyala"}
        </button>
        <button className="link-btn" onClick={() => copy("metin", preset.body)}>
          {copied === "metin" ? "kopyalandı" : "metni kopyala"}
        </button>
      </div>
      <pre className="lc-draft-body">{preset.body}</pre>
    </div>
  );
}
