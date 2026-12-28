import { useState } from "react";

import { api, ApiError, usePolling } from "../api";

// pusula/satican_arama.py: SatıCan'ın giden aramaları (Yapay zekâ satışçı > Aramalar).
type QueueStatus = "bekliyor" | "gonderildi" | "arandi" | "ulasilamadi" | "iptal" | "hata";

interface QueueRow {
  id: number;
  telefon: string;
  ad: string | null;
  kaynak: "kural" | "etiket" | "elle";
  etiket: string | null;
  durum: QueueStatus;
  planlanan: string | null;
  conversation_id: string | null;
  hata: string | null;
  created_at: string;
}

interface QueuePayload {
  acik: boolean;
  sayilar: Partial<Record<QueueStatus, number>>;
  liste: QueueRow[];
}

interface Options {
  durumlar: { ad: string; sayi: number }[];
  etiketler: string[];
}

interface FilterResult {
  bulunan: number;
  eklendi: number;
  atlandi_etiket: number;
  atlandi_numara: number;
  atlandi_tekrar: number;
}

const QUEUE_LABEL: Record<QueueStatus, [string, string]> = {
  bekliyor: ["Bekliyor", "neutral"],
  gonderildi: ["Planlandı", "warning"],
  arandi: ["Arandı", "good"],
  ulasilamadi: ["Ulaşılamadı", "neutral"],
  iptal: ["İptal", "neutral"],
  hata: ["Hata", "critical"],
};

interface TeamMember {
  eposta: string;
  ad: string;
  birim: string | null;
  hitap: string | null;
  telefon: string | null;
  lead_id: string | null;
  son_arama: string | null;
}

const AUDIO = "/api/satican-arama/kayit";

/** Görüşme kaydını dinleme düğmesi; oynatıcı yalnız açılınca yüklenir. */
export function Recording({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);

  async function share() {
    try {
      const r = await api<{ url: string; gun: number }>(`${AUDIO}/${encodeURIComponent(id)}/paylas`, { method: "POST" });
      await navigator.clipboard.writeText(r.url);
      setCopied(`Bağlantı kopyalandı (${r.gun} gün geçerli)`);
    } catch (err) {
      setCopied(err instanceof ApiError ? err.message : "Bağlantı alınamadı");
    }
  }

  return (
    <span className="sc-rec">
      {open ? (
        <audio className="sc-audio" controls autoPlay preload="none" src={`${AUDIO}/${encodeURIComponent(id)}`} />
      ) : (
        <button className="btn sm" onClick={() => setOpen(true)}>
          ▶ Dinle
        </button>
      )}
      <button className="btn sm" title="Girişsiz dinleme bağlantısını kopyala" onClick={share}>
        Bağlantı
      </button>
      {copied ? <span className="muted">{copied}</span> : null}
    </span>
  );
}

const when = (iso: string) =>
  new Date(iso).toLocaleString("tr-TR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Istanbul" });

/** Yapay zekâ satışçı > Aramalar: SatıCan'ın arayacağı liste ve Lead Status / etiketle toplu arama. */
export function SatiCanCallsPage() {
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Aramalar</h1>
          <div className="sub">SatıCan'ın giden aramaları · ekip denemesi, ücretsiz eğitim kuralı, Lead Status ve etiketle toplu arama</div>
        </div>
      </div>
      <TeamTrial />
      <CallQueue />
    </>
  );
}

/** Ekip denemesi: ekipten birini SatıCan'a hemen aratır; numaralar Zoho People'dan. */
function TeamTrial() {
  const { data, error, refresh } = usePolling<{ ekip: TeamMember[] }>("/api/satican-arama/ekip", 120_000);
  const [reason, setReason] = useState("");
  const [kind, setKind] = useState<"satis" | "tanisma">("satis");
  // Aynı anda birden çok kişi aranabilir; yalnız arama isteği giden satır bekler.
  const [busy, setBusy] = useState<Set<string>>(new Set());
  const [editing, setEditing] = useState<string | null>(null);
  const [phone, setPhone] = useState("");
  const [note, setNote] = useState<string | null>(null);

  async function call(m: TeamMember) {
    setBusy((b) => new Set(b).add(m.eposta));
    setNote(null);
    try {
      await api("/api/satican-arama/ekip/ara", { method: "POST", body: JSON.stringify({ eposta: m.eposta, neden: reason, tur: kind }) });
      setNote(
        kind === "tanisma"
          ? `SatıCan ${m.ad} kişisini hayırlı olsun demek için arıyor.`
          : `SatıCan ${m.ad} kişisini arıyor. Görüşme bitince Gelişim > Karne'de puanlanır.`,
      );
      refresh();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Arama başlamadı");
    } finally {
      setBusy((b) => {
        const next = new Set(b);
        next.delete(m.eposta);
        return next;
      });
    }
  }

  async function savePhone(m: TeamMember) {
    try {
      await api("/api/satican-arama/ekip/numara", { method: "POST", body: JSON.stringify({ eposta: m.eposta, telefon: phone }) });
      setEditing(null);
      refresh();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Numara kaydedilemedi");
    }
  }

  if (error) return <div className="banner">{error.message}</div>;
  if (!data) return null;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Ekip denemesi</h2>
      </div>
      <div className="card-body">
        <p className="muted">
          Ekipten birini seç, SatıCan hemen telefonla arasın; aranan kişi müşteri rolüne girer. Hat kapalıyken de çalışır, yalnız ekibi arar.
          Her kişi Zoho'da "SatıCan deneme" etiketli aday olarak durur; Zoho'ya not ve geri arama yazılmaz.
        </p>
        <div className="sc-queue-form sc-team-form">
          <select className="f-input" value={kind} onChange={(e) => setKind(e.target.value as "satis" | "tanisma")} aria-label="Arama türü">
            <option value="satis">Satış denemesi: kişi müşteri rolünde</option>
            <option value="tanisma">Tanışma: SatıCan ekibe katıldığını duyurur</option>
          </select>
          <input
            disabled={kind === "tanisma"}
            className="f-input"
            value={reason}
            maxLength={200}
            placeholder="Arama nedeni (boşsa ücretsiz eğitim açılışı): ör. Geçen ay Amazon e-kitabımızı indirmiştiniz."
            onChange={(e) => setReason(e.target.value)}
          />
        </div>
        {note ? <div className="banner">{note}</div> : null}
        <div className="table-wrap">
          <table className="board">
            <thead>
              <tr>
                <th>Kişi</th>
                <th>Birim</th>
                <th>Numara</th>
                <th>Son deneme</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.ekip.map((m) => (
                <tr key={m.eposta}>
                  <td>{m.ad}</td>
                  <td className="muted">{m.birim ?? "-"}</td>
                  <td>
                    {editing === m.eposta ? (
                      <span className="sc-team-phone">
                        <input className="f-input" value={phone} placeholder="05xx xxx xx xx" onChange={(e) => setPhone(e.target.value)} />
                        <button className="btn sm" onClick={() => savePhone(m)}>
                          Kaydet
                        </button>
                      </span>
                    ) : (
                      <button
                        className="btn sm"
                        onClick={() => {
                          setEditing(m.eposta);
                          setPhone("");
                        }}
                      >
                        {m.telefon ? `•••• ${m.telefon.slice(-4)}` : "Numara ekle"}
                      </button>
                    )}
                  </td>
                  <td>{m.son_arama ? when(m.son_arama) : "-"}</td>
                  <td>
                    <button className="btn sm primary" disabled={!m.telefon || busy.has(m.eposta)} onClick={() => call(m)}>
                      {busy.has(m.eposta) ? "Aranıyor…" : "Ara"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function CallQueue() {
  const { data, error, refresh } = usePolling<QueuePayload>("/api/satican-arama", 60_000);
  const [options, setOptions] = useState<Options | null>(null);
  const [status, setStatus] = useState("");
  const [tag, setTag] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function loadOptions() {
    if (options) return;
    try {
      setOptions(await api<Options>("/api/satican-arama/secenekler"));
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Seçenekler okunamadı");
    }
  }

  async function addFilter() {
    setBusy(true);
    setNote(null);
    const label = [status, tag ? `#${tag}` : ""].filter(Boolean).join(" · ");
    try {
      const r = await api<FilterResult>("/api/satican-arama/filtre", {
        method: "POST",
        body: JSON.stringify({ durum: status, etiket: tag, neden: reason }),
      });
      const skipped = [
        r.atlandi_etiket ? `${r.atlandi_etiket} aranmamalı ya da numarası hatalı` : "",
        r.atlandi_numara ? `${r.atlandi_numara} yurt dışı ya da bozuk numara` : "",
        r.atlandi_tekrar ? `${r.atlandi_tekrar} son 7 günde listede` : "",
      ].filter(Boolean);
      setNote(`"${label}" filtresinde ${r.bulunan} aday bulundu, ${r.eklendi} listeye eklendi${skipped.length ? ` · atlanan: ${skipped.join(", ")}` : ""}.`);
      refresh();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Eklenemedi");
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    try {
      const r = await api<{ iptal: number }>("/api/satican-arama/iptal", { method: "POST" });
      setNote(`${r.iptal} bekleyen arama iptal edildi.`);
      refresh();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "İptal edilemedi");
    }
  }

  if (error) return <div className="banner">{error.message}</div>;
  if (!data) return <div className="empty">Yükleniyor…</div>;
  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Giden aramalar</h2>
          <span className={`badge ${data.acik ? "good" : "warning"}`}>{data.acik ? "Hat açık" : "Hat kapalı: liste doluyor, arama yapılmıyor"}</span>
        </div>
        <div className="card-body">
          <p className="muted">
            Ücretsiz eğitime mesai dışında kaydolan ve temsilcinin henüz aramadığı adaylar her saat listeye girer. SatıCan her gün 09:30–21:00
            arasında arar. "Aranmamalı" ve "Numara Hatalı" durum ya da etiketindekiler, yurt dışı numaralar ve son 7 günde listeye girenler
            atlanır.
          </p>
          <div className="sc-queue-counts">
            {(Object.keys(QUEUE_LABEL) as QueueStatus[]).map((k) =>
              data.sayilar[k] ? (
                <span key={k} className={`badge ${QUEUE_LABEL[k][1]}`}>
                  {QUEUE_LABEL[k][0]}: {data.sayilar[k]}
                </span>
              ) : null,
            )}
            {data.sayilar.bekliyor ? (
              <button className="btn sm" onClick={cancel}>
                Bekleyenleri iptal et
              </button>
            ) : null}
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Toplu arama</h2>
        </div>
        <div className="card-body">
          <div className="sc-queue-form">
            <select className="f-input" value={status} onFocus={loadOptions} onMouseDown={loadOptions} onChange={(e) => setStatus(e.target.value)} aria-label="Lead Status">
              <option value="">Lead Status seç</option>
              {(options?.durumlar ?? []).map((d) => (
                <option key={d.ad} value={d.ad}>
                  {d.ad} ({d.sayi.toLocaleString("tr-TR")})
                </option>
              ))}
            </select>
            <select className="f-input" value={tag} onFocus={loadOptions} onMouseDown={loadOptions} onChange={(e) => setTag(e.target.value)} aria-label="Zoho etiketi">
              <option value="">Etiket (isteğe bağlı)</option>
              {(options?.etiketler ?? []).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <input
              className="f-input"
              value={reason}
              maxLength={200}
              placeholder="Arama nedeni: ör. Geçen ay Amazon e-kitabımızı indirmiştiniz."
              onChange={(e) => setReason(e.target.value)}
            />
            <button className="btn primary" disabled={(!status && !tag) || busy} onClick={addFilter}>
              {busy ? "Ekleniyor…" : "Listeye ekle"}
            </button>
          </div>
          <p className="muted">
            Lead Status seç, istersen etiketle daralt (en fazla 2.000 aday). Arama nedeni SatıCan'ın açılışına girer: "İyi günler, ben Can,
            Rexven'den arıyorum. [neden] …"
          </p>
          {note ? <div className="banner">{note}</div> : null}
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Son kayıtlar</h2>
        </div>
        <div className="card-body">
          {data.liste.length ? (
            <div className="table-wrap">
              <table className="board">
                <thead>
                  <tr>
                    <th>Eklendi</th>
                    <th>Müşteri</th>
                    <th>Kaynak</th>
                    <th>Durum</th>
                    <th>Arama saati</th>
                    <th>Kayıt</th>
                  </tr>
                </thead>
                <tbody>
                  {data.liste.map((r) => (
                    <tr key={r.id} title={r.hata ?? r.conversation_id ?? ""}>
                      <td>{when(r.created_at)}</td>
                      <td>
                        {r.ad ?? "-"} <span className="muted">· {r.telefon}</span>
                      </td>
                      <td>{r.kaynak === "kural" ? "Ücretsiz eğitim" : r.kaynak === "etiket" ? `Toplu: ${r.etiket ?? ""}` : (r.etiket ?? "Elle")}</td>
                      <td>
                        <span className={`badge ${QUEUE_LABEL[r.durum][1]}`}>{QUEUE_LABEL[r.durum][0]}</span>
                      </td>
                      <td>{r.planlanan ? when(r.planlanan) : "-"}</td>
                      <td>{r.conversation_id ? <Recording id={r.conversation_id} /> : "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="muted">Liste boş.</div>
          )}
        </div>
      </section>
    </>
  );
}
