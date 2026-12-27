import { useEffect, useState, type ReactNode } from "react";

import { api, ApiError, usePolling } from "../api";
import { AccountsTab } from "./AccountsTab";
import { BalanceTab } from "./BalanceTab";
import { BillSourcesCard } from "./BillSources";
import { DecisionsTab } from "./DecisionsTab";
import { FlowsTab } from "./FlowsTab";
import { day, istanbulToday, SCOPES } from "./format";
import { MonthlyCard } from "./MonthlyCard";
import { ReserveCard } from "./ReserveCard";
import { OverviewTab } from "./OverviewTab";
import { PlatformTab } from "./PlatformTab";
import { CompassTab } from "./CompassTab";
import { ProjectionTab } from "./ProjectionTab";
import { RecurringTab } from "./RecurringTab";
import { SeyirTab } from "./SeyirTab";
import { SourceMenu } from "./SourceMenu";
import { TaxTab } from "./TaxTab";
import { AlertsTab } from "./AlertsTab";
import type { Meta, Scope, SyncReport } from "./types";
import { linkParams, Loading, PRESETS, presetRange, remember, store, type Preset, type TabProps } from "./ui";

// Sekmeler finans işinin ritmine göre: her gün Genel ve Uyarılar, her hafta Ödeme planı,
// her ay Nakit akışı, Kârlılık, Bilanço (ay / çeyrek / yıl sonu; haftalık takip ayrıca) ve Vergi. Kararlar Genel'de, düzenli ödemeler
// Ödeme planı'nda (projeksiyonun altında). Şirketler arası transferler Nakit akış tablosu'nda kategori süzgeciyle.
export type FinanceTab = "genel" | "seyir" | "gelir" | "akis" | "karlilik" | "projeksiyon" | "personel" | "bilanco" | "vergi" | "uyarilar" | "hesaplar";

// Sekmenin ritmi başlığın üstünde: ne sıklıkla bakılır
const RHYTHM: Record<FinanceTab, string> = {
  genel: "Günlük",
  seyir: "Günlük",
  uyarilar: "Günlük",
  projeksiyon: "Haftalık",
  gelir: "Aylık",
  bilanco: "Aylık",
  akis: "Aylık",
  karlilik: "Aylık",
  vergi: "Aylık",
  personel: "Yıllık",
  hesaplar: "Ayarlar",
};

const TITLES: Record<FinanceTab, [string, string]> = {
  genel: ["Genel bakış", "Konsolide nakit, şirketler, uyarılar ve kararlar"],
  seyir: ["Seyir defteri", "Ayın ve günün finans işleri: vadeler, ödemeler, kontroller. Yaptıkça işaretle."],
  gelir: ["Gelir tablosu", "Hız göstergesi: bu ay işimiz kâr etti mi? Hasılattan net kâra, şirket bazında ve konsolide."],
  akis: ["Nakit akış tablosu", "Yakıt göstergesi: kasaya ne girdi, ne çıktı? Satıcı cüzdan yüklemeleri dahil; kasadaki artış kâr demek değildir."],
  karlilik: ["Platform kârlılığı", "Etsy, Amazon ve Trendyol: ürün ve kargo marjı, üreticiye göre kırılım"],
  personel: ["Maaş ve prim", "2027 maaşları, ayın ödeme tablosu (maaş + prim), satış ve mentor primi, ödeme kayıtları"],
  projeksiyon: ["Ödeme planı", "Planlı alacak ve borçlarla kasa seyri; geçmişte bulunan düzenli ödemeler ve abonelikler"],
  bilanco: ["Bilanço", "Motor ve şasi: borçlar düşülünce net varlığımız ne, borç yükümüz sağlıklı mı?"],
  vergi: ["Cüzdan ve vergi", "LLC: satıcı ve üretici cüzdanları, yılın kârı ve yapıya göre ABD vergisi"],
  uyarilar: ["Uyarılar", "Yeni abonelik, olağan dışı transfer ve Rexven'e işlenmemiş üretici ödemesi"],
  hesaplar: ["Hesaplar", "Banka bağlantıları ve ekstre yükleme"],
};

// Tarih aralığı yalnız geçmiş veriye bakan bölümleri etkiler (Ödeme planı'nda düzenli ödemeler).
// Gelir tablosunda ay kartın içinde seçilir; Genel'de nakit seyrinde aralık.
const RANGED: FinanceTab[] = ["akis", "karlilik", "projeksiyon", "vergi"];


/** alerts: Uyarılar sekmesine yetki; varsa uyarılar Genel'e gömülü gelir. */
export function FinancePage({ tab, alerts = false }: { tab: FinanceTab; alerts?: boolean }) {
  const today = istanbulToday();
  const [scope, setScope] = useState<Scope>(() => remember<Scope>("scope", "all", ["all", "llc", "gmbh", "tr"]));
  const [preset, setPreset] = useState<Preset>(() => remember<Preset>("preset", "6", ["3", "6", "12", "yil"]));
  const [custom, setCustom] = useState<[string, string]>(() => presetRange("6", today));
  const [start, end] = preset === "ozel" ? custom : presetRange(preset, today);
  const [tick, setTick] = useState(0);
  const reload = () => setTick((n) => n + 1);
  const meta = usePolling<Meta>("/api/finance/meta", 0);
  const [title, sub] = TITLES[tab];
  const ranged = RANGED.includes(tab);

  // Eski Cliq bağlantısı (#/finans/genel?ay=…): gelir tablosu artık kendi sekmesinde
  useEffect(() => {
    if (tab === "genel" && linkParams().get("ay")) window.location.replace(window.location.hash.replace("#/finans/genel", "#/finans/gelir"));
  }, [tab]);

  // Gelir tablosundaki satırdan gelindiyse o ay ve tüm şirketler (hatırlanan seçimi değiştirmez)
  useEffect(() => {
    const p = linkParams();
    const a = p.get("baslangic");
    const b = p.get("bitis");
    if (!a || !b) return;
    setCustom([a, b]);
    setPreset("ozel");
    setScope("all");
  }, [tab]);

  const pickScope = (s: Scope) => {
    setScope(s);
    store("scope", s);
  };
  const pickPreset = (p: Preset) => {
    setPreset(p);
    if (p !== "ozel") store("preset", p);
  };

  const props: Omit<TabProps, "meta"> = { scope, start, end, tick, reload };

  return (
    <>
      <SourceMenu />
      <div className="page-head">
        <div>
          <span className="fin-eyebrow">Finans · {RHYTHM[tab]}</span>
          <h1>{title}</h1>
          <div className="sub">
            {sub}
            {meta.data?.fx_date && tab !== "seyir" ? ` · kur ${day(meta.data.fx_date)} (ECB)` : ""}
          </div>
        </div>
        {tab === "seyir" ? null : <div className="controls">
          <div className="seg" role="tablist" aria-label="Şirket">
            {SCOPES.map((s) => (
              <button key={s.key} role="tab" aria-selected={scope === s.key} onClick={() => pickScope(s.key)}>
                {s.label}
              </button>
            ))}
          </div>
          <FinanceSync onDone={() => {
            meta.refresh();
            reload();
          }} />
        </div>}
      </div>

      {ranged ? (
        <div className="controls fin-range">
          <div className="chips" role="group" aria-label="Dönem">
            {PRESETS.map((p) => (
              <button key={p.key} className={`chip${preset === p.key ? " on" : ""}`} aria-pressed={preset === p.key} onClick={() => pickPreset(p.key)}>
                {p.label}
              </button>
            ))}
            <button className={`chip${preset === "ozel" ? " on" : ""}`} aria-pressed={preset === "ozel"} onClick={() => {
              setCustom([start, end]);
              pickPreset("ozel");
            }}>
              Özel
            </button>
          </div>
          {preset === "ozel" ? (
            <>
              <input type="date" value={custom[0]} max={custom[1]} onChange={(e) => e.target.value && setCustom([e.target.value, custom[1]])} aria-label="Başlangıç" />
              <span className="muted">–</span>
              <input type="date" value={custom[1]} min={custom[0]} onChange={(e) => e.target.value && setCustom([custom[0], e.target.value])} aria-label="Bitiş" />
            </>
          ) : null}
        </div>
      ) : null}

      {!meta.data ? (
        <Loading error={meta.error} />
      ) : tab === "genel" ? (
        <>
          <OverviewTab {...props} meta={meta.data}>
            <MonthlyCard tick={props.tick} scope={scope} compact />
            <ReserveCard tick={props.tick} scope={scope} />
          </OverviewTab>
          {alerts ? (
            <Part title="Finans uyarıları" sub="Yeni abonelik, olağan dışı transfer ve Rexven'e işlenmemiş üretici ödemesi">
              <AlertsTab {...props} meta={meta.data} />
            </Part>
          ) : null}
          <Part title="Kararlar">
            <DecisionsTab {...props} meta={meta.data} />
          </Part>
        </>
      ) : tab === "seyir" ? (
        <SeyirTab tick={props.tick} />
      ) : tab === "gelir" ? (
        <MonthlyCard tick={props.tick} scope={scope} />
      ) : tab === "akis" ? (
        <FlowsTab {...props} meta={meta.data} />
      ) : tab === "karlilik" ? (
        <PlatformTab {...props} meta={meta.data} />
      ) : tab === "personel" ? (
        <CompassTab {...props} meta={meta.data} />
      ) : tab === "projeksiyon" ? (
        <>
          <ProjectionTab {...props} meta={meta.data} />
          <Part title="Düzenli ödemeler" sub="Geçmiş hareketlerden bulunur · seçili dönem">
            <RecurringTab {...props} meta={meta.data} />
          </Part>
        </>
      ) : tab === "bilanco" ? (
        <BalanceTab {...props} meta={meta.data} />
      ) : tab === "vergi" ? (
        <TaxTab {...props} meta={meta.data} />
      ) : tab === "uyarilar" ? (
        <AlertsTab {...props} meta={meta.data} />
      ) : (
        <>
          <AccountsTab {...props} meta={meta.data} />
          <BillSourcesCard tick={props.tick} />
        </>
      )}
    </>
  );
}

/** Birleşik sekmede sonraki bölümün başlığı. */
function Part({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <>
      <div className="page-head fin-part-head">
        <div>
          <h2>{title}</h2>
          {sub ? <div className="sub">{sub}</div> : null}
        </div>
      </div>
      {children}
    </>
  );
}

/** Kurlar + API hesapları. Dakikada en fazla bir kez (sunucu da sınırlar). */
function FinanceSync({ onDone }: { onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; ok: boolean } | null>(null);

  async function run() {
    setBusy(true);
    setNote(null);
    try {
      const r = await api<SyncReport>("/api/finance/sync", { method: "POST", body: "{}" });
      if (r.skipped === "yeni_guncellendi") setNote({ text: "Az önce güncellendi", ok: true });
      else if (r.skipped === "baska_calisma_suruyor") setNote({ text: "Güncelleme zaten sürüyor", ok: false });
      else {
        const accounts = r.accounts ?? [];
        const failed = accounts.filter((a) => a.error).map((a) => a.name);
        const left = accounts.filter((a) => a.skipped).length;
        const added = accounts.reduce((s, a) => s + (a.inserted ?? 0), 0);
        if (failed.length) setNote({ text: `Hata: ${failed.join(", ")}`, ok: false });
        else if (r.fx && !r.fx.ok) setNote({ text: "Kurlar alınamadı", ok: false });
        else setNote({ text: `${added} yeni hareket${left ? ` · ${left} hesap sonraki turda` : ""}`, ok: true });
      }
      onDone();
    } catch (err) {
      setNote({ text: err instanceof ApiError ? err.message : "Bağlantı hatası", ok: false });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {note ? (
        <span className={`badge ${note.ok ? "good" : "warning"}`} role="status">
          {note.text}
        </span>
      ) : null}
      <button className="btn primary" onClick={run} disabled={busy} title="Kurları ve API'li hesapları şimdi güncelle">
        {busy ? "Güncelleniyor…" : "Hesapları güncelle"}
      </button>
    </>
  );
}
