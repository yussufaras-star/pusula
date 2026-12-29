import { Fragment, useState } from "react";

import { usePolling } from "../api";
import { day } from "../components/ScenarioBar";
import { Sparkline } from "../components/Sparkline";
import { StatTile } from "../components/StatTile";
import { int, num, type Tone } from "../format";
import type { KpiStore, MentorKpiPayload, MentorVerimPayload } from "../types";

const pct = (v: number | null) => (v === null ? "—" : `%${num(v)}`);

function StoreTable({ rows, empty, showOld }: { rows: KpiStore[]; empty: string; showOld?: boolean }) {
  if (!rows.length) return <div className="empty">{empty}</div>;
  return (
    <table className="board">
      <thead>
        <tr>
          <th>Mağaza</th>
          <th>Paket</th>
          <th className="num">Dönemde sipariş</th>
          <th>Abonelik bitişi</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((s) => (
          <tr key={s.store_id}>
            <td className="name">{s.name ?? s.store_id}</td>
            <td>{showOld ? `${s.eski_paket ?? "—"} → ${s.paket ?? "boş"}` : s.paket}</td>
            <td className="num">{s.siparis === null ? "—" : int(s.siparis)}</td>
            <td>{day(s.abonelik_bit)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function trendChange(t: { ucretli: number }[]): number | null {
  return t.length >= 2 ? t[t.length - 1].ucretli - t[0].ucretli : null;
}

const AY = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];

/** Ölçülen aylar: "Ekim–Kasım 2026". */
function period(d: { bas: string | null; bit: string | null } | undefined): string {
  if (!d?.bas || !d.bit) return "";
  const [ay, am] = d.bas.split("-").map(Number);
  const [by, bm] = d.bit.split("-").map(Number);
  if (ay === by && am === bm) return `${AY[am - 1]} ${ay}`;
  return `${AY[am - 1]}${ay === by ? "" : ` ${ay}`}–${AY[bm - 1]} ${by}`;
}

/** Şirket churn'üne göre sinyal: %50 ve üstü kritik, %30 altı iyi. */
function churnTone(v: number | null): Tone {
  if (v === null) return "neutral";
  return v >= 50 ? "critical" : v < 30 ? "good" : "warning";
}

/** Aktif oran: %60 ve üstü iyi, %45 altı uyarı (ekip ilk ölçümde ~%60, 29 Aralık 2026). */
function activeTone(v: number | null): Tone {
  if (v === null) return "neutral";
  return v >= 60 ? "good" : v < 45 ? "warning" : "neutral";
}

const hours = (v: number) => `${num(v)} sa`;

const gun = (v: number | null) => (v === null ? "—" : `${num(v)} gün`);
const share = (n: number, of: number) => (of ? `%${num(Math.round((n / of) * 1000) / 10)}` : "—");

/** Satış → onboarding (Nihat) → mentora devir → mentorun ilk görüşmesi. */
function HandoverSection({ data }: { data: MentorVerimPayload }) {
  const o = data.onboarding;
  const f = data.ekip.ilk_gorusme;
  return (
    <section className="card mp-board">
      <div className="card-head">
        <h2>Devir ve ilk görüşme</h2>
        <span className="hint">son {data.devir_gun} günün satışları ve devirleri</span>
      </div>
      <div className="card-body">
        <div className="tiles four">
          <StatTile
            label="Onboarding süresi"
            value={gun(o.ortanca)}
            expected={`ortanca · ortalama ${gun(o.ortalama)} · ${int(o.adet)} müşteri · Nihat Kemer`}
            title="Satış (görevin açılışı) → görevin Mentor Eşleme'ye geçişi"
          />
          <StatTile label="1 gün içinde devir" value={share(o.bir_gun, o.adet)} expected={`${int(o.uc_gun)} müşteri 3 gün içinde`} />
          <StatTile
            label="Devri bekleyen"
            value={int(o.bekleyen)}
            expected={o.bekleyen_durum.slice(0, 2).map((d) => `${d.durum} ${d.adet}`).join(" · ") || "yok"}
            title={o.bekleyen_durum.map((d) => `${d.durum}: ${d.adet} (en eski ${d.en_eski_gun} gün)`).join(" · ")}
          />
          <StatTile
            label="İlk mentor görüşmesi"
            value={gun(f.ortanca)}
            expected={`devirden sonra, ortanca · ${int(f.bekleyen)} müşteriyle henüz yok`}
            tone={f.geciken ? "warning" : "neutral"}
          />
        </div>
        <div className="table-wrap">
          <table className="board">
            <thead>
              <tr>
                <th>Mentor</th>
                <th className="num">Devredilen</th>
                <th className="num">İlk görüşme (ortanca)</th>
                <th className="num">Ortalama</th>
                <th className="num">3 gün içinde</th>
                <th className="num">Görüşme bekleyen</th>
              </tr>
            </thead>
            <tbody>
              {data.mentors.map((m) => (
                <tr key={m.rep_id}>
                  <td className="name">{m.name}</td>
                  <td className="num">{int(m.ilk_gorusme.devir)}</td>
                  <td className="num">{gun(m.ilk_gorusme.ortanca)}</td>
                  <td className="num">{gun(m.ilk_gorusme.ortalama)}</td>
                  <td className="num">{share(m.ilk_gorusme.uc_gun, m.ilk_gorusme.adet)}</td>
                  <td className="num">
                    {int(m.ilk_gorusme.bekleyen)}
                    <div className={`sub${m.ilk_gorusme.geciken ? " warn-text" : ""}`}>{m.ilk_gorusme.geciken ? `${int(m.ilk_gorusme.geciken)} tanesi 7 günü geçti` : ""}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted fn-note">
          Zoho CRM görevlerinden: satış kapanınca açılan görev satış anı sayılır, Nihat onboarding'i bitirip görevi Mentor Eşleme'ye
          aldığında müşteri mentora devredilmiş olur (onboarding görüşmelerinin çoğu takvimden geçmediği için ölçü bu geçiştir). İlk
          görüşme: devirden sonra mentorun o müşteriyle ilk Bookings randevusu (iptal / gelmedi hariç). Ay ay onboarding ortancası:{" "}
          {o.aylik.map((a) => `${a.ay.slice(5)}/${a.ay.slice(2, 4)} ${num(a.ortanca)} gün (${a.adet})`).join(" · ") || "—"}.
        </p>
      </div>
    </section>
  );
}

/** Verimlilik: prime bağlı değil; müşteriler aktif mi, mentor onlara ne kadar zaman ayırıyor. */
function VerimSection() {
  const [esik, setEsik] = useState(30);
  const { data, error } = usePolling<MentorVerimPayload>(`/api/mentor-verim?esik=${esik}`, 30 * 60_000);
  const e = data?.ekip;
  return (
    <>
    <section className="card mp-board">
      <div className="card-head">
        <h2>Verimlilik</h2>
        <div className="chips" role="group" aria-label="Aktif müşteri eşiği">
          {(data?.esikler ?? [1, 10, 30, 100]).map((v) => (
            <button key={v} className={`chip${esik === v ? " on" : ""}`} aria-pressed={esik === v} onClick={() => setEsik(v)}>
              28 günde {v}+ ürün
            </button>
          ))}
        </div>
      </div>
      <div className="card-body">
        {error ? <div className="banner error">Verimlilik alınamadı: {error.message}</div> : null}
        {!data && !error ? <div className="skeleton" /> : null}
        {data && !data.available ? <div className="empty">Rexven ürün dağılımı henüz yazılmadı (yerel iş her sabah 09:00).</div> : null}
        {data?.available && e ? (
          <>
            <div className="tiles four">
              <StatTile
                label="Aktif müşteri"
                value={pct(e.aktif_oran)}
                expected={`${int(e.aktif)} / ${int(e.olculen)} ücretli müşteri · 28 günde ${esik}+ Rexven ürünü`}
                tone={activeTone(e.aktif_oran)}
              />
              <StatTile label="Müşteri başı ürün" value={num(e.urun_musteri)} expected={`son ${data.gun} gün · ${int(e.urun)} ürün`} />
              <StatTile label="Kapsama" value={pct(e.kapsama)} expected={`${int(e.kapsanan)} / ${int(e.ucretli)} müşteriyle görüşme ya da mail`} />
              <StatTile label="Müşteri başı süre" value={e.dk_musteri === null ? "—" : `${num(e.dk_musteri)} dk`} expected={`toplam ${hours(e.toplam_saat)} · görüşme + mail`} />
            </div>
            <div className="table-wrap">
              <table className="board">
                <thead>
                  <tr>
                    <th>Mentor</th>
                    <th className="num">Ücretli müşteri</th>
                    <th className="num">Aktif</th>
                    <th className="num">Müşteri başı ürün</th>
                    <th className="num">Görüşme</th>
                    <th className="num">Mail</th>
                    <th className="num">Toplam süre</th>
                    <th className="num">Müşteri başı</th>
                    <th className="num">Kapsama</th>
                  </tr>
                </thead>
                <tbody>
                  {data.mentors.map((m) => (
                    <tr key={m.rep_id}>
                      <td className="name">{m.name}</td>
                      <td className="num">{int(m.ucretli)}</td>
                      <td className="num" title={m.olculemeyen ? `${m.olculemeyen} müşterinin hiçbir mağazasında Rexven numarası yok; orana girmez` : undefined}>
                        <span className={activeTone(m.aktif_oran) === "warning" ? "warn-text" : ""}>{pct(m.aktif_oran)}</span>
                        <div className="sub">
                          {int(m.aktif)} / {int(m.olculen)}
                        </div>
                      </td>
                      <td className="num">{num(m.urun_musteri)}</td>
                      <td className="num" title={`${int(m.gelmedi)} randevuya müşteri gelmedi`}>
                        {int(m.gorusme)}
                        <div className="sub">{m.gorusme_musteri !== null ? `müşteri başı ${num(m.gorusme_musteri)}` : ""}</div>
                      </td>
                      <td className="num" title={`${int(m.mail_giden)} giden · ${int(m.mail_gelen)} gelen`}>
                        {int(m.mail_giden + m.mail_gelen)}
                        <div className="sub">{m.mail_musteri !== null ? `müşteri başı ${num(m.mail_musteri)}` : ""}</div>
                      </td>
                      <td className="num">
                        {hours(m.toplam_saat)}
                        <div className="sub">
                          görüşme {num(m.gorusme_saat)} · mail {num(m.mail_saat)}
                        </div>
                      </td>
                      <td className="num">{m.dk_musteri === null ? "—" : `${num(m.dk_musteri)} dk`}</td>
                      <td className="num">
                        {pct(m.kapsama)}
                        <div className="sub">
                          {int(m.kapsanan)} / {int(m.ucretli)}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted fn-note">
              Prime bağlı değil, yalnız verimlilik için. Son {data.gun} gün ({day(data.baslangic)} – {day(data.bitis)}). Birim müşteri (mağaza
              sahibi; bir müşterinin birden çok mağazası olabilir); ücretli: Premium, Elite, Plus. Aktif: müşterinin tüm mağazalarından 28 günde
              eşik kadar Rexven ürünü çıktı (Rexven'den, {day(data.urun_gunu)} sonuna kadar; ürün bugünkü mentora). Hiçbir mağazasında Rexven
              numarası olmayan müşteri orana girmez. Görüşme: Zoho Meeting, müşteri odada en az 1 dk kaldıysa; süre doluluktaki gibi (birlikte
              geçen süre + en fazla 10 dk bekleme). Mail: CRM'e eşlenen Zoho Mail / Gmail, şirket içi mailler hariç; süresi ölçülemediği için
              giden mail {data.mail_dk.giden} dk, gelen {data.mail_dk.gelen} dk sayılır. Kapsama: 28 günde mail ya da Bookings randevusu
              (iptal / gelmedi hariç) olan ücretli müşteri. Mail ve randevular günde bir kez güncellenir
              {data.temas_senkron ? ` (son: ${day(data.temas_senkron.slice(0, 10))})` : ""}.
            </p>
          </>
        ) : null}
      </div>
    </section>
    {data?.onboarding ? <HandoverSection data={data} /> : null}
    </>
  );
}

/** Mentorluk · KPI: mağazalar büyüyor mu, ücretli paket kalıyor mu, müşteriler yeniliyor mu (churn). */
export function MentorKpiPage() {
  const [esik, setEsik] = useState(30);
  const [open, setOpen] = useState<{ rep: string; list: "esik" | "dusen" } | null>(null);
  const { data, error } = usePolling<MentorKpiPayload>(`/api/mentor-kpi?esik=${esik}`, 30 * 60_000);
  const e = data?.ekip;
  const toggle = (rep: string, list: "esik" | "dusen") => setOpen((o) => (o?.rep === rep && o.list === list ? null : { rep, list }));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Mentor KPI</h1>
          <div className="sub">
            {data?.available ? `Son ${data.gun} gün (${day(data.baslangic)} – ${day(data.bitis)}) · Zoho Stores` : "Zoho Stores"} · ücretli: Premium, Elite, Plus
          </div>
        </div>
        <div className="chips" role="group" aria-label="Satış eşiği">
          {(data?.esikler ?? [0, 30, 100]).map((v) => (
            <button key={v} className={`chip${esik === v ? " on" : ""}`} aria-pressed={esik === v} onClick={() => setEsik(v)}>
              {v === 0 ? "Siparişsiz" : `28 günde < ${v}`}
            </button>
          ))}
        </div>
      </div>
      {error ? <div className="banner error">KPI'lar alınamadı: {error.message}</div> : null}
      {!data && !error ? <div className="skeleton" /> : null}
      {data && !data.available ? <div className="empty">Zoho Stores günlük kaydı henüz yok.</div> : null}
      {data?.available && e ? (
        <>
          <div className="tiles four">
            <StatTile label="Ücretli mağaza" value={int(e.ucretli)} expected={`${int(e.magaza)} mağazanın · mentorlarda`} />
            <StatTile
              label="Bırakan müşteri"
              value={`${int(e.churn.kaybedildi)} / ${int(e.churn.vadesi_dolan)}`}
              expected={`${period(data.churn_donem)} aboneliği dolan · churn ${pct(e.churn.churn)} · tam ${pct(e.churn.tam_churn)}`}
              tone={churnTone(e.churn.churn)}
              title="Şirketin churn tanımı: vadesine kadar yenilemeyen ÷ vadesi dolan, müşteri bazında"
            />
            <StatTile
              label="Mentorsuz müşteri"
              value={`${int(e.mentorsuz_churn.kaybedildi)} / ${int(e.mentorsuz_churn.vadesi_dolan)}`}
              expected={`bıraktı · churn ${pct(e.mentorsuz_churn.churn)} · mağaza kaydı yok`}
              title="Zoho Stores'ta mağazası olmayan abonelik müşterileri: karşılaştırma için"
            />
            <StatTile
              label={esik === 0 ? "Siparişsiz ücretli" : "Eşik altı ücretli"}
              value={int(e.esik_alti)}
              expected={esik === 0 ? "dönemde hiç sipariş yok" : `dönemde < ${num(data.esik_donem ?? esik)} sipariş · ${int(e.siparissiz)} hiç yok`}
            />
          </div>

          <section className="card mp-board">
            <div className="card-head">
              <h2>Mentorlar</h2>
              <span className="hint">sayıya tıkla: mağaza listesi · churn {period(data.churn_donem)}, müşteri bazında</span>
            </div>
            <div className="card-body">
              <div className="table-wrap">
                <table className="board">
                  <thead>
                    <tr>
                      <th>Mentor</th>
                      <th className="num">Mağaza</th>
                      <th className="num">Ücretli</th>
                      <th className="num">{esik === 0 ? "Siparişsiz" : "Eşik altı"}</th>
                      <th className="num">Bırakan / dolan</th>
                      <th className="num">60 günde vade</th>
                      <th className="num">Ücretsize düşen</th>
                      <th className="num">Bu ay ürün</th>
                      <th>Ücretli gidişat</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.mentors.map((m) => (
                      <Fragment key={m.rep_id}>
                        <tr>
                          <td className="name">{m.name}</td>
                          <td className="num">{int(m.magaza)}</td>
                          <td className="num">{int(m.ucretli)}</td>
                          <td className="num">
                            <button className="link-btn" onClick={() => toggle(m.rep_id, "esik")} aria-expanded={open?.rep === m.rep_id && open.list === "esik"}>
                              {int(m.esik_alti_sayi)}
                            </button>
                            <div className="sub">{m.ucretli ? `%${num((m.esik_alti_sayi / m.ucretli) * 100)}` : ""}</div>
                          </td>
                          <td className="num" title={m.churn.kaybedildi ? `${m.churn.ucretsiz} ücretsize düştü · ${m.churn.tamamen} tamamen gitti` : undefined}>
                            {int(m.churn.kaybedildi)} / {int(m.churn.vadesi_dolan)}
                            <div className={`sub${churnTone(m.churn.churn) === "critical" ? " warn-text" : ""}`}>churn {pct(m.churn.churn)}</div>
                          </td>
                          <td className="num">{int(m.churn.yaklasan)}</td>
                          <td className="num">
                            <button className="link-btn" onClick={() => toggle(m.rep_id, "dusen")} aria-expanded={open?.rep === m.rep_id && open.list === "dusen"}>
                              {int(m.dusen_sayi)}
                            </button>
                            <div className="sub">{m.yukselen ? `${int(m.yukselen)} yükseldi` : ""}</div>
                          </td>
                          <td className="num">
                            {int(m.urun)}
                            <div className="sub">{m.urun_magaza !== null ? `mağaza başı ${num(m.urun_magaza)}` : ""}</div>
                          </td>
                          <td className="kpi-trend">
                            <Sparkline values={m.trend.map((t) => t.ucretli)} label={`${m.name}: haftalık ücretli mağaza`} />
                            {trendChange(m.trend) !== null ? (
                              <div className={`sub ${(trendChange(m.trend) ?? 0) < 0 ? "warn-text" : ""}`}>
                                {(trendChange(m.trend) ?? 0) > 0 ? "+" : ""}
                                {int(trendChange(m.trend))} · {m.trend.length - 1} haftada
                              </div>
                            ) : null}
                          </td>
                        </tr>
                        {open?.rep === m.rep_id ? (
                          <tr>
                            <td colSpan={9}>
                              {open.list === "esik" ? (
                                <StoreTable rows={m.esik_alti} empty="Eşiğin altında ücretli mağaza yok." />
                              ) : (
                                <StoreTable rows={m.dusen} empty="Dönemde ücretsize düşen mağaza yok." showOld />
                              )}
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted fn-note">
                Churn şirketin tanımıyla (Satış → Churn ile aynı): müşteri bazında, aboneliği o dönemde dolanlardan vadesine kadar
                yenilemeyen; tam churn = hesabı kapanan ya da hiç satışı kalmayan. Ölçüm Ekim 2026'dan, kapanmış aylar. Müşteri,
                mağazalarının bugünkü sahibi olan mentora yazılır. Ücretsize düşen mağaza churn değil erken uyarıdır (son {data.gun} gün).
                Mentor arama yapmaz; yenileme Re-Co'nun işi.{" "}
                Zoho'daki sipariş sayısı mağazanın toplamıdır ve haftada bir güncellenir; dönemdeki sipariş iki günün farkıdır. Eşik 28 gün için
                yazılır, kayıt daha kısaysa gün payıyla küçülür (günlük kayıt 9 Aralık 2026'da başladı). Bugün ücretli olup dönem başında kaydı
                olmayan mağaza eşiğe girmez. Ürün sütunu Rexven'den, mentor primiyle aynı kaynak. Ücretli gidişat haftalık örnek günlerde
                ücretli mağaza sayısıdır.
              </p>
            </div>
          </section>
          <VerimSection />
        </>
      ) : null}
    </>
  );
}
