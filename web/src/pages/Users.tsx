import { Fragment, useState } from "react";

import { api, ApiError, usePolling } from "../api";
import { Modal } from "../finance/ui";
import { minutes } from "../format";
import { AREA_LABEL, FULL, REP_EXTRA, TABS, USERS_KEY, type Area } from "../perms";
import type { Me } from "../types";

type Role = "rep" | "admin";
type Level = "rep" | "full" | "custom";

interface UserRow {
  email: string;
  rep_id: string;
  full_name: string;
  category: string;
  role: Role;
  // null: eski yönetici kaydı; ["*"]: tam yetki; aksi halde seçilen sekmeler.
  perms: string[] | null;
  effective: string[];
  active: boolean;
  ana: boolean;
  kaynak: "panel" | "vercel" | null;
  updated_at: string | null;
  must_change: boolean;
}

interface Candidate {
  email: string;
  full_name: string;
  category: string;
}

interface UsersData {
  users: UserRow[];
  candidates: Candidate[];
}

interface Issued {
  email: string;
  full_name: string;
  password: string;
}

// Listede her ekip üyesi: erişimi olan, kapatılan ya da hiç verilmemiş.
interface Member extends Candidate {
  row: UserRow | null;
}

type Filter = "hepsi" | "erisimli" | "erisimsiz";
const FILTERS: { key: Filter; label: string }[] = [
  { key: "hepsi", label: "Tüm ekip" },
  { key: "erisimli", label: "Erişimi olan" },
  { key: "erisimsiz", label: "Erişimi yok" },
];

// Giriş kapısı: engellenmemiş yansıya (Vercel/Netlify) kendisi yönlendirir.
const PANEL_URL = "https://pusula.rexven.com";
const CATEGORY_LABEL: Record<string, string> = {
  sales: "Satış",
  management: "Yönetim",
  consultancy: "Danışmanlık",
  other: "Diğer",
};
const AREAS = Object.keys(TABS) as Area[];
const ALL_KEYS = AREAS.flatMap((a) => TABS[a].map((t) => t.key));
const dateFmt = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Istanbul",
});

function status(r: UserRow | null): string {
  if (!r) return "—";
  if (r.ana) return "Ana yönetici (şifre Vercel'de)";
  if (!r.active) return "Erişimi kapalı";
  if (r.kaynak === "panel") return r.must_change ? "İlk şifre verildi, henüz değiştirmedi" : "Kendi şifresini belirledi";
  if (r.kaynak === "vercel") return "Eski şifre (Vercel)";
  return "Şifre yok, giremez";
}

function hasAccess(r: UserRow | null): r is UserRow {
  return Boolean(r && r.active);
}

/** Bölüm bölüm kısa özet: "Finans: Maaş & prim hariç". */
function areaSummary(keys: Set<string>): string[] {
  return AREAS.flatMap((a) => {
    const on = TABS[a].filter((t) => keys.has(t.key));
    const off = TABS[a].filter((t) => !keys.has(t.key));
    const name = a === "satis" ? "Satış" : "Finans";
    if (!on.length) return [];
    if (!off.length) return [`${name}: tümü`];
    if (off.length <= 3 && on.length > off.length) return [`${name}: ${off.map((t) => t.label).join(", ")} hariç`];
    return [`${name}: ${on.map((t) => t.label).join(", ")}`];
  });
}

const tabLabel = (key: string) => TABS.satis.find((t) => t.key === key)?.label ?? key;

function AccessCell({ r }: { r: UserRow | null }) {
  if (!hasAccess(r)) return <span className="muted">{r ? "Erişimi kapalı" : "Erişimi yok"}</span>;
  if (r.ana || r.perms?.includes(FULL))
    return <span className="badge good">{r.ana ? "Ana yönetici · tam yetki" : "Tam yetki"}</span>;
  if (r.role === "rep")
    return (
      <>
        <span className="badge neutral">Temsilci</span> <span className="muted">yalnız kendi verisi</span>
        {r.perms?.length ? <span className="muted"> · + {r.perms.map(tabLabel).join(", ")}</span> : null}
      </>
    );
  return (
    <div className="access-cell">
      <span className="badge warning">{r.perms ? "Özel yetki" : "Yönetici"}</span>
      <span className="muted">{areaSummary(new Set(r.effective)).join(" · ") || "sekme yok"}</span>
    </div>
  );
}

/** Kullanıcılar ve yetkiler: tüm ekip listelenir; kişiye temsilci, tam ya da özel (sekme sekme) yetki verilir. */
export function UsersPage({ me, perms }: { me: Me; perms: Set<string> }) {
  const { data, error, refresh } = usePolling<UsersData>("/api/users", 0);
  const [busy, setBusy] = useState<string | null>(null);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState<Member | null>(null);
  const [filter, setFilter] = useState<Filter>("hepsi");
  const [query, setQuery] = useState("");

  async function run(key: string, path: string, body: object, confirmText?: string): Promise<boolean> {
    if (confirmText && !window.confirm(confirmText)) return false;
    setBusy(key);
    setFailure(null);
    try {
      const out = await api<Issued | { ok: string }>(path, {
        method: "POST",
        body: JSON.stringify(body),
      });
      if ("password" in out) {
        setIssued(out);
        setCopied(false);
      }
      refresh();
      return true;
    } catch (err) {
      setFailure(err instanceof ApiError ? err.message : "Bağlantı hatası");
      return false;
    } finally {
      setBusy(null);
    }
  }

  const members: Member[] = [
    ...(data?.users ?? []).map((u) => ({ email: u.email, full_name: u.full_name, category: u.category, row: u })),
    ...(data?.candidates ?? []).map((c) => ({ ...c, row: null })),
  ];
  const q = query.trim().toLocaleLowerCase("tr");
  const shown = members
    .filter((m) => (filter === "hepsi" ? true : filter === "erisimli" ? hasAccess(m.row) : !hasAccess(m.row)))
    .filter((m) => !q || m.full_name.toLocaleLowerCase("tr").includes(q) || m.email.includes(q))
    .sort(
      (a, b) =>
        Number(!a.row?.ana) - Number(!b.row?.ana) ||
        Number(!hasAccess(a.row)) - Number(!hasAccess(b.row)) ||
        a.full_name.localeCompare(b.full_name, "tr"),
    );
  const withAccess = members.filter((m) => hasAccess(m.row)).length;

  const message = issued
    ? `Merhaba ${issued.full_name.split(" ")[0]}, Pusula giriş bilgilerin:\n${PANEL_URL}\nE-posta: ${issued.email}\nŞifre: ${issued.password}\nİlk girişte şifreni değiştirmen istenecek; yalnız senin bildiğin bir şifre belirle.`
    : "";

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Kullanıcılar ve yetkiler</h1>
          <div className="sub">
            Rexven ekibinin tamamı (Zoho kullanıcıları) · {withAccess} kişinin erişimi var. Temsilci yalnız kendi verisini görür; tam
            yetki her sekmeyi ve bu sayfayı açar; özel yetkide hangi sekmeleri göreceğini siz seçersiniz. İlk şifreyi siz verirsiniz,
            kişi ilk girişte kendi şifresini belirler.
          </div>
        </div>
      </div>
      {error ? <div className="banner error">Kullanıcılar alınamadı: {error.message}</div> : null}
      {failure ? <div className="banner error">{failure}</div> : null}
      <div className="card">
        <div className="card-head">
          <div className="chips" role="group" aria-label="Süzgeç">
            {FILTERS.map((f) => (
              <button key={f.key} className={`chip${filter === f.key ? " on" : ""}`} aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
                {f.label}
              </button>
            ))}
          </div>
          <input
            type="search"
            className="user-search"
            placeholder="İsim ya da e-posta ara"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Kişi ara"
          />
        </div>
        <div className="table-wrap">
          <table className="board">
            <thead>
              <tr>
                <th>Kişi</th>
                <th>Ekip</th>
                <th>Erişim</th>
                <th>Şifre</th>
                <th>Son değişiklik</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {shown.map((m) => {
                const r = m.row;
                return (
                  <tr key={m.email} className={hasAccess(r) ? undefined : "muted-row"}>
                    <td>
                      <div className="user-name">{m.full_name}</div>
                      <div className="muted user-mail">{m.email}</div>
                    </td>
                    <td>{CATEGORY_LABEL[m.category] ?? m.category}</td>
                    <td className="wrap">
                      <AccessCell r={r} />
                    </td>
                    <td className="muted wrap">{status(r)}</td>
                    <td className="muted">{r?.updated_at ? dateFmt.format(new Date(r.updated_at)) : "—"}</td>
                    <td>
                      {r?.ana || m.email === me.email ? null : (
                        <div className="user-actions">
                          <button className={`btn${hasAccess(r) ? "" : " primary"}`} disabled={busy !== null} onClick={() => setEditing(m)}>
                            {hasAccess(r) ? "Yetkiyi düzenle" : r ? "Yeniden yetki ver" : "Yetki ver"}
                          </button>
                          {hasAccess(r) && r.role === "rep" ? (
                            <button
                              className="btn"
                              disabled={busy !== null}
                              title="Temsilcinin panelini onun gördüğü gibi açar (salt görüntüleme, 2 saat)"
                              onClick={() =>
                                api("/api/view-as", { method: "POST", body: JSON.stringify({ email: r.email }) })
                                  .then(() => {
                                    window.location.hash = "#/canli";
                                    window.location.reload();
                                  })
                                  .catch((err) => setFailure(err instanceof ApiError ? err.message : "Bağlantı hatası"))
                              }
                            >
                              Ekranını gör
                            </button>
                          ) : null}
                          {hasAccess(r) ? (
                            <>
                              <button
                                className="btn"
                                disabled={busy !== null}
                                onClick={() =>
                                  run(
                                    `pw:${r.email}`,
                                    "/api/users/password",
                                    { email: r.email },
                                    r.kaynak ? `${r.full_name} için yeni şifre üretilsin mi? Eski şifresi artık geçmez.` : undefined,
                                  )
                                }
                              >
                                {busy === `pw:${r.email}` ? "Üretiliyor…" : r.kaynak ? "Yeni şifre ver" : "Şifre ver"}
                              </button>
                              <button
                                className="btn"
                                disabled={busy !== null}
                                onClick={() =>
                                  run(
                                    `rm:${r.email}`,
                                    "/api/users/remove",
                                    { email: r.email },
                                    `${r.full_name} panelden çıkarılsın mı? Girişi ve açık oturumu hemen kapanır.`,
                                  )
                                }
                              >
                                {busy === `rm:${r.email}` ? "Çıkarılıyor…" : "Erişimi kapat"}
                              </button>
                            </>
                          ) : null}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
              {!shown.length ? (
                <tr>
                  <td colSpan={6} className="empty">
                    Bu süzgeçte kimse yok.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>

      <UsageCard names={new Map((data?.users ?? []).filter((u) => u.active).map((u) => [u.email, u.full_name]))} />

      {editing ? (
        <AccessModal
          member={editing}
          granter={perms}
          busy={busy !== null}
          onClose={() => setEditing(null)}
          onSave={async (role, chosen) => {
            const existing = hasAccess(editing.row);
            const ok = await run(existing ? "access" : "add", existing ? "/api/users/access" : "/api/users", {
              email: editing.email,
              role,
              perms: chosen,
            });
            if (ok) setEditing(null);
          }}
        />
      ) : null}

      {issued ? (
        <Modal title={`${issued.full_name} · ilk şifre`} onClose={() => setIssued(null)}>
          <div className="pw-form">
            <p>
              Şifre: <strong className="pw-issued">{issued.password}</strong>
            </p>
            <p className="muted">Bu şifre yalnız şimdi görünür. Aşağıdaki mesajı kopyalayıp kişiye Cliq'ten özel mesajla gönderin.</p>
            <textarea readOnly value={message} rows={6} />
            <button
              className="btn primary"
              onClick={() =>
                navigator.clipboard
                  ?.writeText(message)
                  .then(() => setCopied(true))
                  .catch(() => undefined)
              }
            >
              {copied ? "Kopyalandı" : "Mesajı kopyala"}
            </button>
          </div>
        </Modal>
      ) : null}
    </div>
  );
}

function initialLevel(r: UserRow | null, isSales: boolean): Level {
  if (!r || !r.active) return isSales ? "rep" : "custom";
  if (r.role === "rep") return "rep";
  return r.perms?.includes(FULL) ? "full" : "custom";
}

/** Yetki penceresi: temsilci / tam yetki / özel yetki; özelde bölüm ve sekme seçimi. */
function AccessModal({
  member,
  granter,
  busy,
  onClose,
  onSave,
}: {
  member: Member;
  granter: Set<string>;
  busy: boolean;
  onClose: () => void;
  onSave: (role: Role, perms: string[] | null) => void;
}) {
  const r = member.row;
  const isSales = member.category === "sales";
  const [level, setLevel] = useState<Level>(initialLevel(r, isSales));
  // Özel ya da eski yönetici kaydı açık haliyle başlar; yeni kişi boş.
  const [chosen, setChosen] = useState<Set<string>>(
    new Set(r && r.active && r.role === "admin" && !r.perms?.includes(FULL) ? r.effective.filter((k) => k !== USERS_KEY) : []),
  );
  // Temsilcinin ek sekmeleri (ör. SatıCan'la Görüş): temsilci kalır, yalnız bu sekmeler eklenir.
  const [extras, setExtras] = useState<Set<string>>(new Set(r && r.role === "rep" ? r.perms ?? [] : []));
  const canFull = ALL_KEYS.every((k) => granter.has(k)) && granter.has(USERS_KEY);
  const existing = hasAccess(r);

  const toggle = (keys: string[], on: boolean) =>
    setChosen((prev) => {
      const next = new Set(prev);
      keys.filter((k) => granter.has(k)).forEach((k) => (on ? next.add(k) : next.delete(k)));
      return next;
    });

  const ready = level !== "custom" || chosen.size > 0;
  const save = () =>
    level === "rep" ? onSave("rep", extras.size ? [...extras].sort() : null) : level === "full" ? onSave("admin", [FULL]) : onSave("admin", [...chosen].sort());

  const LEVELS: { key: Level; title: string; text: string; disabled?: string }[] = [
    {
      key: "rep",
      title: "Temsilci",
      text: "Satış sekmelerinde yalnız kendi verisini görür.",
      disabled: isSales ? undefined : "yalnız Zoho'da satış ekibindeki kişiye",
    },
    {
      key: "full",
      title: "Tam yetki",
      text: "Satış ve finansın tüm sekmeleri, tüm ekibin verisi ve bu sayfa (kullanıcı ve yetki yönetimi).",
      disabled: canFull ? undefined : "yalnız tam yetkili kişi verebilir",
    },
    {
      key: "custom",
      title: "Özel yetki",
      text: "Bölüm ve sekmeleri siz seçersiniz; tüm ekibin verisini görür. Kullanıcı yönetimi verilmez.",
    },
  ];

  return (
    <Modal title={`${member.full_name} · yetki`} onClose={onClose} wide>
      <div className="access-form">
        <div className="level-cards" role="radiogroup" aria-label="Yetki seviyesi">
          {LEVELS.map((l) => (
            <label key={l.key} className={`level-card${level === l.key ? " on" : ""}${l.disabled ? " off" : ""}`}>
              <input type="radio" name="level" checked={level === l.key} disabled={Boolean(l.disabled)} onChange={() => setLevel(l.key)} />
              <strong>{l.title}</strong>
              <span>{l.disabled ? `Verilemez: ${l.disabled}` : l.text}</span>
            </label>
          ))}
        </div>

        {level === "rep" ? (
          <fieldset className="area-pick">
            <legend>
              <strong>Ek sekmeler</strong>
              <span className="muted">temsilci kalır, yalnız kendi verisini görür</span>
            </legend>
            <div className="tab-picks">
              {REP_EXTRA.map((k) => (
                <label key={k} className={granter.has(k) ? undefined : "muted"} title={granter.has(k) ? undefined : "Sizde bu sekme yok"}>
                  <input
                    type="checkbox"
                    checked={extras.has(k)}
                    disabled={!granter.has(k)}
                    onChange={(e) =>
                      setExtras((prev) => {
                        const next = new Set(prev);
                        if (e.target.checked) next.add(k);
                        else next.delete(k);
                        return next;
                      })
                    }
                  />
                  {tabLabel(k)}
                </label>
              ))}
            </div>
          </fieldset>
        ) : null}

        {level === "custom" ? (
          <div className="area-picks">
            {AREAS.map((a) => {
              const keys = TABS[a].map((t) => t.key);
              const on = keys.filter((k) => chosen.has(k)).length;
              const grantable = keys.filter((k) => granter.has(k));
              return (
                <fieldset key={a} className="area-pick" disabled={!grantable.length}>
                  <legend>
                    <label>
                      <input
                        type="checkbox"
                        checked={on > 0 && on === grantable.length}
                        ref={(el) => {
                          if (el) el.indeterminate = on > 0 && on < grantable.length;
                        }}
                        onChange={(e) => toggle(keys, e.target.checked)}
                      />
                      {AREA_LABEL[a]}
                    </label>
                    <span className="muted">
                      {on}/{keys.length} sekme
                    </span>
                  </legend>
                  <div className="tab-picks">
                    {TABS[a].map((t) => (
                      <label key={t.key} className={granter.has(t.key) ? undefined : "muted"} title={granter.has(t.key) ? undefined : "Sizde bu sekme yok"}>
                        <input type="checkbox" checked={chosen.has(t.key)} disabled={!granter.has(t.key)} onChange={(e) => toggle([t.key], e.target.checked)} />
                        {t.label}
                      </label>
                    ))}
                  </div>
                </fieldset>
              );
            })}
          </div>
        ) : null}

        <p className="muted">
          {existing
            ? "Şifresi değişmez. Yeni yetki en geç bir dakika içinde açık oturumuna da yansır; temsilci ile yönetici arasında geçişte yeniden giriş yapması gerekir."
            : "Kaydedince ilk şifre üretilir; kişiye Cliq'ten özel mesajla gönderirsiniz."}
        </p>
        <div className="controls">
          <button className="btn primary" disabled={!ready || busy} onClick={save}>
            {busy ? "Kaydediliyor…" : existing ? "Yetkiyi kaydet" : "Kaydet ve şifre üret"}
          </button>
          <button className="btn" onClick={onClose}>
            Vazgeç
          </button>
        </div>
      </div>
    </Modal>
  );
}

interface UsageSession {
  basladi: string;
  bitti: string;
  aktif_sn: number;
  sayfalar: Record<string, number>;
}

interface UsagePerson {
  email: string;
  giris: number;
  son_giris: string | null;
  // Kendi şifresini değiştirdiği an (girdiğinin kanıtı; ölçüm öncesi de olabilir).
  sifre_degisti: string | null;
  // Bu kişinin ölçüm başlangıcı: kendi şifresini belirlediği an (daha erkense) ya da genel başlangıç.
  olcum_basi: string;
  son_gorulme: string | null;
  aktif_dk: number;
  aktif_gun: number;
  sayfalar: { sayfa: string; dk: number }[];
  oturumlar: UsageSession[];
}

interface Usage {
  gun: number;
  olcum_basi: string | null;
  kisiler: UsagePerson[];
}

const PAGE_LABEL: Record<string, string> = {
  canli: "Canlı",
  karsilastir: "Karşılaştır",
  pano: "OKRs",
  raporlar: "Raporlar",
  gorusmeler: "Görüşme Analizleri",
  ceo: "Yönetici özeti",
  kullanicilar: "Kullanıcılar",
};
const pageLabel = (p: string) =>
  PAGE_LABEL[p] ?? (p.startsWith("finans") ? "Finans" : p);
const dayFmt = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  timeZone: "Europe/Istanbul",
});
const timeFmt = new Intl.DateTimeFormat("tr-TR", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Istanbul",
});
const when = (iso: string | null) =>
  iso ? dateFmt.format(new Date(iso)) : "—";

/** Kim ne zaman girdi, panelde ne kadar aktif zaman geçirdi (sekme önde ve kullanılıyorken). */
function UsageCard({ names }: { names: Map<string, string> }) {
  const [days, setDays] = useState(7);
  const [open, setOpen] = useState<string | null>(null);
  const { data, error, refresh, loading } = usePolling<Usage>(
    `/api/usage?days=${days}`,
    5 * 60_000,
  );
  const rows = [...(data?.kisiler ?? [])].sort(
    (a, b) => b.aktif_dk - a.aktif_dk || b.giris - a.giris,
  );
  const silent = [...names.keys()].filter(
    (e) => !rows.some((r) => r.email === e),
  );

  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="card-head">
        <h2>Panel kullanımı</h2>
        <div className="controls">
        <select
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
          aria-label="Dönem"
        >
          <option value={1}>Son 24 saat</option>
          <option value={7}>Son 7 gün</option>
          <option value={30}>Son 30 gün</option>
          <option value={90}>Son 90 gün</option>
        </select>
        <button className="btn" onClick={refresh} disabled={loading}>
          {loading ? "Yenileniyor…" : "Yenile"}
        </button>
        </div>
      </div>
      <div className="sub" style={{ marginBottom: 8 }}>
        Aktif süre: sekme önde ve kişi son 5 dk içinde fare / klavye kullandıysa
        sayılır; açık unutulan sekme sayılmaz.
        {data?.olcum_basi
          ? ` Ölçüm ${when(data.olcum_basi)}'da başladı; öncesindeki girişler yalnız şifre değişikliğinden görünür. Sabahtan açık kalan sekmeler sayfa yenilenene kadar süre göndermez.`
          : ""}{" "}
        Sizin "Ekranını gör" görünümünüz sayılmaz.
      </div>
      {error ? (
        <div className="banner error">Kullanım alınamadı: {error.message}</div>
      ) : null}
      <div className="table-wrap">
      <table className="board">
        <thead>
          <tr>
            <th>Ad</th>
            <th>Son giriş</th>
            <th>Son görülme</th>
            <th className="num">Giriş</th>
            <th className="num">Aktif gün</th>
            <th className="num">Aktif süre</th>
            <th className="num">Günlük ort.</th>
            <th>En çok baktığı</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <Fragment key={r.email}>
              <tr
                onClick={() => setOpen(open === r.email ? null : r.email)}
                style={{ cursor: "pointer" }}
              >
                <td>
                  {open === r.email ? "▾ " : "▸ "}
                  {names.get(r.email) ?? r.email}
                </td>
                <td className="muted">
                  {when(r.son_giris)}
                  {r.sifre_degisti && r.son_giris === r.sifre_degisti ? " · şifresini belirledi" : ""}
                </td>
                <td className="muted">{when(r.son_gorulme)}</td>
                <td className="num">{r.giris}</td>
                <td className="num">{r.aktif_gun}</td>
                <td className="num">{minutes(r.aktif_dk)}</td>
                <td className="num">
                  {r.aktif_gun ? minutes(r.aktif_dk / r.aktif_gun) : "—"}
                </td>
                <td className="muted wrap">
                  {r.sayfalar
                    .slice(0, 3)
                    .map((p) => `${pageLabel(p.sayfa)} ${minutes(p.dk)}`)
                    .join(" · ") || "—"}
                </td>
              </tr>
              {open === r.email ? (
                <tr>
                  <td colSpan={8} className="wrap">
                    <div className="muted">
                      Ölçüm {when(r.olcum_basi)}'dan beri
                      {r.sifre_degisti && r.olcum_basi === r.sifre_degisti ? " (şifresini belirlediği an)" : ""}
                    </div>
                    {r.oturumlar.length ? (
                      <ul className="usage-sessions">
                        {r.oturumlar.map((o) => (
                          <li key={o.basladi}>
                            {dayFmt.format(new Date(o.basladi))}{" "}
                            {timeFmt.format(new Date(o.basladi))}–
                            {timeFmt.format(new Date(o.bitti))} · aktif{" "}
                            {minutes(o.aktif_sn / 60)} ·{" "}
                            {Object.entries(o.sayfalar)
                              .sort((a, b) => b[1] - a[1])
                              .map(([p, n]) => `${pageLabel(p)} ${n} dk`)
                              .join(", ")}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <div className="muted">
                        Bu dönemde aktif oturum yok (girmiş ama panelde vakit
                        geçirmemiş).
                      </div>
                    )}
                  </td>
                </tr>
              ) : null}
            </Fragment>
          ))}
          {silent.map((e) => (
            <tr key={e} className="muted">
              <td>{names.get(e)}</td>
              <td colSpan={7} className="wrap">
                {data?.olcum_basi && new Date(data.olcum_basi).getTime() > Date.now() - days * 86_400_000
                  ? `Ölçüm başladığından (${when(data.olcum_basi)}) beri kayıt yok`
                  : "Bu dönemde giriş yok"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </div>
  );
}
