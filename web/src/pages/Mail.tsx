import { useEffect, useMemo, useState } from "react";

import { api, ApiError, usePolling } from "../api";
import { LifecycleDrafts, LifecycleMail } from "../components/LifecycleMail";
import { crmContact, int } from "../format";

// Müşteriyi elde tutma ekibi (Retention.tsx ile aynı).
const TEAM = ["Nihat Kemer", "Burcu Özkan"];

type Audience = "yaklasan" | "kaybedilen" | "reco";
const AUDIENCE_LABEL: Record<Audience, string> = {
  yaklasan: "Vadesi yaklaşanlar",
  kaybedilen: "Kaybedilenler",
  reco: "Re-Co fırsatları",
};
const AUDIENCE_HINT: Record<Audience, string> = {
  yaklasan:
    "önümüzdeki 60 günde aboneliği dolacak, henüz yenilemeyen müşteriler",
  kaybedilen: "son 120 günde yenilemeyen müşteriler",
  reco: "mağazasında satış yapan ama yenilemeyen müşteriler",
};

interface MailState {
  ayarli: boolean;
  bagli: boolean;
  gonderen: { email: string; name: string | null } | null;
  en_cok: number;
}

interface Template {
  id: string;
  name: string;
  subject: string;
  folder: string;
  modified: string;
  by: string | null;
}

interface Person {
  contact_id: string;
  name: string | null;
  owner: string | null;
  detail: string;
  tarih: string | null;
  durum?: string | null;
}

interface Campaign {
  id: number;
  created_by: string;
  template_name: string | null;
  subject: string | null;
  from_email: string;
  scheduled_at: string;
  created_at: string;
  audience: string | null;
  toplam: number;
  teslim: number;
  atlandi: number;
  hata: number;
  bekliyor: number;
}

interface RecipientRow {
  contact_id: string;
  name: string | null;
  email: string | null;
  status: "bekliyor" | "teslim" | "atlandi" | "hata";
  detail: string | null;
}

interface PushResult {
  islenen: number;
  kalan: number;
  sinir: boolean;
}

const dt = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const fmt = (iso: string) => dt.format(new Date(iso));
const STATUS: Record<RecipientRow["status"], [string, string]> = {
  teslim: ["good", "Zoho'ya teslim"],
  atlandi: ["neutral", "Atlandı"],
  hata: ["critical", "Hata"],
  bekliyor: ["warning", "Bekliyor"],
};

function zohoNotice(): string | null {
  const m = window.location.hash.match(/[?&]zoho=(ok|hata)/);
  return m ? m[1] : null;
}

/** Elde tutma toplu mail: Zoho şablonu seç, kişileri seç, zamanla. Mail kişinin
 * kendi Zoho hesabından çıkar; zamanlamayı Zoho tutar. */
export function MailPage() {
  const state = usePolling<MailState>("/api/mail/state", 0);
  const [notice, setNotice] = useState<string | null>(zohoNotice);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function connectZoho() {
    setBusy(true);
    setErr(null);
    try {
      const { url } = await api<{ url: string }>("/api/mail/connect", {
        method: "POST",
      });
      window.location.href = url;
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Bağlantı başlatılamadı");
      setBusy(false);
    }
  }

  async function disconnect() {
    if (
      !window.confirm(
        "Zoho bağlantınız kaldırılsın mı? Planlanmış mailler Zoho'da kalır.",
      )
    )
      return;
    await api("/api/mail/disconnect", { method: "POST" });
    state.refresh();
  }

  const s = state.data;
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Toplu mail · müşteriyi elde tutma</h1>
          <div className="sub">
            Zoho şablonunu seç, müşterileri seç, zamanla · mail kendi Zoho
            adresinden çıkar ve müşterinin CRM kartına yazılır
          </div>
        </div>
      </div>

      {notice === "ok" ? (
        <div className="banner" onClick={() => setNotice(null)}>
          Zoho hesabınız bağlandı.
        </div>
      ) : notice === "hata" ? (
        <div className="banner error" onClick={() => setNotice(null)}>
          Zoho bağlantısı tamamlanamadı; yeniden deneyin.
        </div>
      ) : null}
      {err ? <div className="banner error">{err}</div> : null}
      {state.error ? (
        <div className="banner error">{state.error.message}</div>
      ) : null}

      {!s ? (
        <p className="muted">Yükleniyor…</p>
      ) : !s.ayarli ? (
        <section className="card">
          <div className="card-body">
            <p>
              <b>Kurulum bekleniyor.</b> Toplu mail için yöneticinin Zoho API
              Console'da bir uygulama açması gerekiyor (ZOHO_MAIL_CLIENT_ID /
              SECRET / REDIRECT_URI). Kurulunca bu sayfada "Zoho hesabımı bağla"
              düğmesi çıkar.
            </p>
          </div>
        </section>
      ) : !s.bagli ? (
        <section className="card">
          <div className="card-body mail-connect">
            <p>
              Mailler <b>sizin Zoho hesabınızdan</b> gönderilir: müşteri sizin
              adınızı ve adresinizi görür, yanıtlar size gelir, mail müşterinin
              CRM kartında görünür. Bir kez bağlamanız yeterli.
            </p>
            <button
              className="btn primary"
              disabled={busy}
              onClick={connectZoho}
            >
              Zoho hesabımı bağla
            </button>
          </div>
        </section>
      ) : (
        <>
          <p className="muted fn-note">
            Gönderen: <b>{s.gonderen?.name}</b> &lt;{s.gonderen?.email}&gt; ·{" "}
            <button className="link-btn" onClick={disconnect}>
              bağlantıyı kaldır
            </button>
          </p>
          <Composer max={s.en_cok} />
          <LifecycleMail />
        </>
      )}

      <LifecycleDrafts />

      <History />
    </>
  );
}

function Composer({ max }: { max: number }) {
  const [templates, setTemplates] = useState<Template[] | null>(null);
  const [templateId, setTemplateId] = useState("");
  const [audience, setAudience] = useState<Audience>("yaklasan");
  const [owner, setOwner] = useState("");
  const [people, setPeople] = useState<Person[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [later, setLater] = useState(false);
  const [when, setWhen] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [progress, setProgress] = useState<{
    done: number;
    total: number;
  } | null>(null);

  useEffect(() => {
    api<Template[]>("/api/mail/templates")
      .then(setTemplates)
      .catch((e) =>
        setMsg({
          ok: false,
          text: e instanceof ApiError ? e.message : "Şablonlar okunamadı",
        }),
      );
  }, []);

  useEffect(() => {
    setPeople(null);
    setPicked(new Set());
    const q = new URLSearchParams({
      kind: audience,
      ...(owner ? { owner } : {}),
    });
    api<Person[]>(`/api/mail/audience?${q}`)
      .then(setPeople)
      .catch(() => setPeople([]));
  }, [audience, owner]);

  const template = templates?.find((t) => t.id === templateId);
  const folders = useMemo(() => {
    const out = new Map<string, Template[]>();
    for (const t of templates ?? [])
      out.set(t.folder || "Diğer", [
        ...(out.get(t.folder || "Diğer") ?? []),
        t,
      ]);
    return [...out.entries()];
  }, [templates]);
  const visible = (people ?? []).filter(
    (p) =>
      !filter ||
      (p.name ?? "")
        .toLocaleLowerCase("tr")
        .includes(filter.toLocaleLowerCase("tr")),
  );
  const allOn =
    visible.length > 0 && visible.every((p) => picked.has(p.contact_id));
  const chosen = (people ?? []).filter((p) => picked.has(p.contact_id));
  const scheduled = later && when ? new Date(when) : null;
  const ready =
    !!template &&
    chosen.length > 0 &&
    chosen.length <= max &&
    (!later || (scheduled !== null && scheduled > new Date()));

  function toggle(id: string) {
    const next = new Set(picked);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setPicked(next);
  }

  function toggleAll() {
    const next = new Set(picked);
    for (const p of visible) {
      if (allOn) next.delete(p.contact_id);
      else next.add(p.contact_id);
    }
    setPicked(next);
  }

  async function sendTest() {
    if (!template || !chosen.length) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await api<{ to: string }>("/api/mail/test", {
        method: "POST",
        body: JSON.stringify({
          template_id: template.id,
          contact_id: chosen[0].contact_id,
        }),
      });
      setMsg({
        ok: true,
        text: `Test maili ${r.to} adresine gönderildi (${chosen[0].name} bilgileriyle).`,
      });
    } catch (e) {
      setMsg({
        ok: false,
        text: e instanceof ApiError ? e.message : "Test maili gönderilemedi",
      });
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    if (!template || !ready) return;
    const whenText = scheduled ? dt.format(scheduled) : "hemen";
    if (
      !window.confirm(
        `"${template.name}" şablonu ${chosen.length} müşteriye ${whenText} gönderilsin mi?`,
      )
    )
      return;
    setBusy(true);
    setMsg(null);
    try {
      const { id } = await api<{ id: number }>("/api/mail/campaigns", {
        method: "POST",
        body: JSON.stringify({
          template_id: template.id,
          scheduled_at: scheduled ? scheduled.toISOString() : null,
          audience,
          recipients: chosen.map((p) => ({
            contact_id: p.contact_id,
            name: p.name,
          })),
        }),
      });
      // Vercel süre sınırı: Zoho'ya teslim parça parça.
      let left = chosen.length;
      setProgress({ done: 0, total: chosen.length });
      for (let i = 0; i < 30 && left > 0; i++) {
        const r = await api<PushResult>(`/api/mail/campaigns/${id}/push`, {
          method: "POST",
        });
        left = r.kalan;
        setProgress({ done: chosen.length - left, total: chosen.length });
        if (r.sinir) {
          setMsg({
            ok: false,
            text: `Zoho günlük mail sınırına ulaşıldı; ${left} kişi bekliyor. Yarın geçmişten "Devam et" ile sürdürün.`,
          });
          break;
        }
        if (r.islenen === 0) break;
      }
      if (left === 0) {
        setMsg({
          ok: true,
          text: scheduled
            ? `${chosen.length} mail Zoho'da ${whenText} için planlandı.`
            : `${chosen.length} mail gönderildi.`,
        });
        setPicked(new Set());
      }
      window.dispatchEvent(new Event("mail-history"));
    } catch (e) {
      setMsg({
        ok: false,
        text: e instanceof ApiError ? e.message : "Gönderim başlatılamadı",
      });
    } finally {
      setBusy(false);
      setProgress(null);
    }
  }

  return (
    <section className="card">
      <div className="card-head">
        <h2>Yeni gönderim</h2>
        <span className="hint">
          şablonlar Zoho'da (Kişiler modülü) düzenlenir · en çok {int(max)} kişi
        </span>
      </div>
      <div className="card-body mail-composer">
        <div className="mail-step">
          <div className="mail-step-n">1</div>
          <div className="mail-grow">
            <label className="field mail-template">
              Şablon
              <select
                value={templateId}
                onChange={(e) => setTemplateId(e.target.value)}
                disabled={!templates}
              >
                <option value="">
                  {templates ? "Şablon seçin" : "Zoho'dan okunuyor…"}
                </option>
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
            {template ? (
              <div className="muted fn-note">
                Konu: <b>{template.subject || "—"}</b> · son düzenleme{" "}
                {template.modified}
                {template.by ? ` · ${template.by}` : ""}
              </div>
            ) : null}
          </div>
        </div>

        <div className="mail-step">
          <div className="mail-step-n">2</div>
          <div className="mail-grow">
            <div className="ticket-row">
              <div className="seg" role="radiogroup" aria-label="Liste">
                {(Object.keys(AUDIENCE_LABEL) as Audience[]).map((a) => (
                  <button
                    key={a}
                    role="radio"
                    aria-checked={audience === a}
                    className={audience === a ? "on" : ""}
                    onClick={() => setAudience(a)}
                  >
                    {AUDIENCE_LABEL[a]}
                  </button>
                ))}
              </div>
              <div className="chips" role="group" aria-label="Müşteri sahibi">
                {["", ...TEAM].map((o) => (
                  <button
                    key={o || "all"}
                    className={`chip${owner === o ? " on" : ""}`}
                    aria-pressed={owner === o}
                    onClick={() => setOwner(o)}
                  >
                    {o || "Tümü"}
                  </button>
                ))}
              </div>
            </div>
            <p className="muted fn-note">
              {AUDIENCE_HINT[audience]} · {int(chosen.length)} seçili
              {chosen.length > max ? (
                <b className="warn-text"> · en çok {int(max)}</b>
              ) : null}
            </p>
            <input
              className="ticket-input"
              placeholder="İsimle ara"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            <div className="table-wrap mail-people">
              {people === null ? (
                <p className="muted">Liste yükleniyor…</p>
              ) : !visible.length ? (
                <p className="muted">Bu listede kimse yok.</p>
              ) : (
                <table className="board">
                  <thead>
                    <tr>
                      <th>
                        <input
                          type="checkbox"
                          checked={allOn}
                          onChange={toggleAll}
                          aria-label="Tümünü seç"
                        />
                      </th>
                      <th>Müşteri</th>
                      <th>Sahip</th>
                      <th>Durum</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((p) => (
                      <tr
                        key={p.contact_id}
                        onClick={() => toggle(p.contact_id)}
                        className="mail-pick"
                      >
                        <td>
                          <input
                            type="checkbox"
                            checked={picked.has(p.contact_id)}
                            onChange={() => toggle(p.contact_id)}
                            onClick={(e) => e.stopPropagation()}
                            aria-label={p.name ?? p.contact_id}
                          />
                        </td>
                        <td className="name">
                          <a
                            href={crmContact(p.contact_id)}
                            target="_blank"
                            rel="noreferrer"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {p.name || "—"}
                          </a>
                        </td>
                        <td className="muted">{p.owner || "—"}</td>
                        <td className="muted">{p.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>

        <div className="mail-step">
          <div className="mail-step-n">3</div>
          <div className="ticket-row">
            <div className="seg" role="radiogroup" aria-label="Zaman">
              <button
                role="radio"
                aria-checked={!later}
                className={!later ? "on" : ""}
                onClick={() => setLater(false)}
              >
                Hemen gönder
              </button>
              <button
                role="radio"
                aria-checked={later}
                className={later ? "on" : ""}
                onClick={() => setLater(true)}
              >
                İleri tarihe planla
              </button>
            </div>
            {later ? (
              <label className="field">
                Gönderim zamanı
                <input
                  type="datetime-local"
                  value={when}
                  onChange={(e) => setWhen(e.target.value)}
                />
              </label>
            ) : null}
          </div>
        </div>

        {msg ? (
          <div className={`banner${msg.ok ? "" : " error"}`}>{msg.text}</div>
        ) : null}
        {progress ? (
          <p className="muted fn-note">
            Zoho'ya teslim ediliyor: {int(progress.done)} /{" "}
            {int(progress.total)}
          </p>
        ) : null}
        <div className="ticket-actions">
          <button
            className="btn"
            disabled={busy || !template || !chosen.length}
            onClick={sendTest}
            title="Şablonu seçili ilk müşterinin bilgileriyle kendi adresinize gönderir"
          >
            Kendime test gönder
          </button>
          <button
            className="btn primary"
            disabled={busy || !ready}
            onClick={send}
          >
            {later
              ? `${int(chosen.length)} müşteriye planla`
              : `${int(chosen.length)} müşteriye gönder`}
          </button>
        </div>
        <p className="muted fn-note">
          Planlanan mailler Zoho'da bekler; iptal için müşterinin CRM kartı →
          E-postalar → Planlanmış. "Email Opt Out" işaretli ve e-postası olmayan
          müşteriler atlanır. Yalnız mevcut hizmetle ilgili bilgilendirme (vade,
          yenileme) izinsiz gönderilebilir; kampanya / indirim maili için İYS
          izni gerekir.
        </p>
      </div>
    </section>
  );
}

function History() {
  const [rows, setRows] = useState<Campaign[] | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [detail, setDetail] = useState<RecipientRow[] | null>(null);
  const [busy, setBusy] = useState(false);

  const load = () =>
    api<Campaign[]>("/api/mail/campaigns")
      .then(setRows)
      .catch(() => setRows([]));

  useEffect(() => {
    load();
    const on = () => load();
    window.addEventListener("mail-history", on);
    return () => window.removeEventListener("mail-history", on);
  }, []);

  useEffect(() => {
    setDetail(null);
    if (open !== null)
      api<RecipientRow[]>(`/api/mail/campaigns/${open}`)
        .then(setDetail)
        .catch(() => setDetail([]));
  }, [open]);

  async function resume(id: number) {
    setBusy(true);
    try {
      for (let i = 0; i < 30; i++) {
        const r = await api<PushResult>(`/api/mail/campaigns/${id}/push`, {
          method: "POST",
        });
        if (r.kalan === 0 || r.sinir || r.islenen === 0) break;
      }
    } catch (e) {
      window.alert(e instanceof ApiError ? e.message : "Devam edilemedi");
    } finally {
      setBusy(false);
      load();
    }
  }

  return (
    <section className="card">
      <div className="card-head">
        <h2>Gönderimler</h2>
        <span className="hint">satıra tıkla: kişi kişi sonuç</span>
      </div>
      <div className="card-body">
        {rows === null ? (
          <p className="muted">Yükleniyor…</p>
        ) : !rows.length ? (
          <p className="muted">Henüz gönderim yok.</p>
        ) : (
          <div className="table-wrap">
            <table className="board">
              <thead>
                <tr>
                  <th>Zaman</th>
                  <th>Şablon</th>
                  <th>Gönderen</th>
                  <th className="num">Kişi</th>
                  <th className="num">Teslim</th>
                  <th className="num">Atlandı</th>
                  <th className="num">Hata</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr
                    key={c.id}
                    className="mail-pick"
                    onClick={() => setOpen(open === c.id ? null : c.id)}
                  >
                    <td>
                      {fmt(c.scheduled_at)}
                      {new Date(c.scheduled_at) > new Date() ? (
                        <span className="sub"> planlı</span>
                      ) : null}
                    </td>
                    <td className="name">{c.template_name || "—"}</td>
                    <td className="muted">{c.from_email}</td>
                    <td className="num">{int(c.toplam)}</td>
                    <td className="num">{int(c.teslim)}</td>
                    <td className="num">{c.atlandi ? int(c.atlandi) : "—"}</td>
                    <td className="num">
                      {c.hata ? (
                        <b className="warn-text">{int(c.hata)}</b>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {c.bekliyor ? (
                        <button
                          className="btn"
                          disabled={busy}
                          onClick={(e) => {
                            e.stopPropagation();
                            resume(c.id);
                          }}
                        >
                          Devam et · {int(c.bekliyor)}
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {open !== null ? (
          detail === null ? (
            <p className="muted">Yükleniyor…</p>
          ) : (
            <div className="table-wrap mail-people">
              <table className="board">
                <thead>
                  <tr>
                    <th>Müşteri</th>
                    <th>E-posta</th>
                    <th>Sonuç</th>
                    <th>Ayrıntı</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.map((r) => (
                    <tr key={r.contact_id}>
                      <td className="name">
                        <a
                          href={crmContact(r.contact_id)}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {r.name || "—"}
                        </a>
                      </td>
                      <td className="muted">{r.email || "—"}</td>
                      <td>
                        <span className={`badge ${STATUS[r.status][0]}`}>
                          {STATUS[r.status][1]}
                        </span>
                      </td>
                      <td className="muted">{r.detail || ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : null}
      </div>
    </section>
  );
}
