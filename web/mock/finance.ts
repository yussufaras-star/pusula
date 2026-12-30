// Yalnız `npm run dev:mock`: finans ekranları için örnek veri. Üretime girmez.
// Hesaplar sunucudaki pusula/finance/views.py'nin sadeleştirilmiş karşılığıdır.
import type {
  Account,
  Category,
  Company,
  CompanyId,
  Decision,
  PlannedItem,
  SectionKey,
  Sheet,
  SheetBrief,
  SnapshotCard,
  SnapshotLine,
  Snapshots,
  Tx,
} from "../src/finance/types";

const RATE: Record<string, number> = { USD: 1, EUR: 1.1208, GBP: 1.3247, TRY: 0.020236 };
const FX = { fx_date: "2026-10-15", fx: { EUR: 1.1208, GBP: 1.3247, TRY: 0.020236 }, missing_fx: [] as string[] };
const toUsd = (amount: number, cur: string) => amount * (RATE[cur] ?? 0);
const r2 = (v: number) => Math.round(v * 100) / 100;

const COMPANIES: Company[] = [
  { id: "llc", name: "Rexven LLC", country: "US", base_currency: "USD", match_patterns: ["%rexven llc%"], sort: 1 },
  { id: "gmbh", name: "Rexven GmbH", country: "DE", base_currency: "EUR", match_patterns: ["%rexven gmbh%"], sort: 2 },
  { id: "tr", name: "Rexven TR", country: "TR", base_currency: "TRY", match_patterns: ["%rexven%teknoloji%"], sort: 3 },
];

const CATEGORIES: Category[] = [
  ["satis", "Satış / Platform geliri", "in", 1],
  ["diger_gir", "Diğer giriş", "in", 3],
  ["kargo", "Kargo / Lojistik", "out", 11],
  ["maas", "Net maaş", "out", 12],
  ["sgk", "SGK / Sosyal sigorta primi", "out", 12],
  ["stopaj", "Stopaj (maaş gelir vergisi)", "out", 12],
  ["kdv1", "KDV1 (aylık KDV)", "out", 13],
  ["kdv2", "KDV2 (tevkifat)", "out", 13],
  ["kurumlar", "Kurumlar / geçici vergi", "out", 13],
  ["vergi", "Diğer vergi ve harçlar", "out", 13],
  ["reklam", "Reklam / Pazarlama", "out", 14],
  ["yazilim", "Yazılım / Abonelik", "out", 15],
  ["danismanlik", "Danışmanlık / Hukuk", "out", 16],
  ["banka", "Banka / Komisyon", "out", 17],
  ["diger_cik", "Diğer çıkış", "out", 18],
  ["ic_transfer", "Şirketler arası transfer", "transfer", 20],
  ["hesap_arasi", "Kendi hesapları arası", "transfer", 21],
  ["cuzdan", "Satıcı cüzdan yüklemesi", "in", 4],
  ["uretici", "Üretici ödemesi", "out", 9],
  ["ortak", "Ortak ödemesi (guaranteed payment)", "out", 12],
  ["yuklenici", "Yüklenici (contractor)", "out", 12],
].map(([id, name, kind, sort]) => ({ id, name, kind, sort }) as Category);
const KIND = Object.fromEntries(CATEGORIES.map((c) => [c.id, c.kind]));

const now = new Date();
const iso = (d: Date) => d.toISOString().slice(0, 10);
const ago = (h: number) => new Date(now.getTime() - h * 3600_000).toISOString();
const addDays = (s: string, n: number) => {
  const d = new Date(`${s}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return iso(d);
};
const TODAY = iso(now);
const monday = (s: string) => addDays(s, -((new Date(`${s}T00:00:00Z`).getUTCDay() + 6) % 7));

const ACCOUNTS: Account[] = [
  acc(1, "llc", "Mercury Ops", "Mercury", "fintech", "USD", "mercury", "LLC", 184_250, ago(5)),
  acc(2, "llc", "Stripe", "Stripe", "payment", "USD", "stripe", "LLC", 23_480, ago(5)),
  acc(3, "gmbh", "Wise EUR", "Wise", "fintech", "EUR", "wise", "GMBH", 61_900, ago(5), null, "Wise: hareketler için SCA gerekli, yalnız bakiye güncellendi"),
  acc(4, "gmbh", "Revolut EUR", "Revolut", "fintech", "EUR", "revolut", "GMBH", 12_340, ago(29), "Revolut: HTTP 401 – invalid refresh token"),
  acc(5, "tr", "Garanti TL", "Garanti BBVA", "bank", "TRY", "csv", null, 2_940_000, ago(30)),
  acc(6, "tr", "KuveytTürk TL", "KuveytTürk", "bank", "TRY", "csv", null, 615_000, ago(24 * 9)),
  acc(7, "tr", "Bonus kurumsal", "Garanti BBVA", "card", "TRY", "manual", null, -184_000, ago(24 * 3)),
];

function acc(
  id: number, company_id: CompanyId, name: string, institution: string, type: Account["type"], currency: string,
  provider: Account["provider"], credential_key: string | null, balance: number, synced: string,
  sync_error: string | null = null, sync_warning: string | null = null,
): Account {
  return {
    id, company_id, name, institution, type, currency, provider, credential_key,
    provider_account_id: provider === "wise" ? "123:456" : provider === "csv" || provider === "manual" ? null : `acc-${id}`,
    balance, balance_usd: r2(toUsd(balance, currency)), balance_at: synced, last_synced_at: synced,
    sync_error, sync_warning, active: true, sort: id,
  };
}

function rng(seed: number) {
  let s = seed;
  return () => {
    s = (s * 16807) % 2147483647;
    return s / 2147483647;
  };
}

// 12 aylık hareketler: şirket başına satış, maaş, kargo vb. + şirketler arası transferler.
const TXS: Tx[] = (() => {
  const r = rng(42);
  const out: Tx[] = [];
  let id = 1;
  const push = (account_id: number, booked_at: string, amount: number, description: string, category_id: string | null, cp: CompanyId | null = null, counterparty: string | null = null) => {
    const a = ACCOUNTS.find((x) => x.id === account_id)!;
    out.push({
      id: id++, account_id, account: a.name, company_id: a.company_id, booked_at, amount: r2(amount), currency: a.currency,
      amount_usd: r2(toUsd(amount, a.currency)), description, counterparty, category_id, counterparty_company_id: cp,
      source: a.provider === "csv" ? "csv" : "api", edited: false,
    });
  };
  for (let d = 365; d >= 0; d--) {
    const day = addDays(TODAY, -d);
    const dow = new Date(`${day}T00:00:00Z`).getUTCDay();
    if (dow === 0 || dow === 6) continue;
    const dom = Number(day.slice(8));
    push(2, day, 1800 + r() * 2600, "Stripe payout", "satis");
    if (r() < 0.5) push(1, day, -(120 + r() * 900), r() < 0.5 ? "AWS" : "Google Workspace", "yazilim");
    if (r() < 0.35) push(3, day, 900 + r() * 3200, "Amazon EU payout", "satis");
    if (r() < 0.25) push(3, day, -(200 + r() * 1400), "DHL Express", "kargo");
    push(5, day, 38_000 + r() * 70_000, "Trendyol hakediş", "satis");
    if (r() < 0.6) push(5, day, -(8_000 + r() * 30_000), "Aras Kargo", "kargo");
    if (r() < 0.3) push(6, day, -(4_000 + r() * 12_000), "POS komisyon", r() < 0.7 ? "banka" : null);
    if (dom <= 2 && dow !== 0) {
      push(5, day, -(1_150_000 + r() * 80_000), "Maaş ödemesi", "maas");
      push(1, day, -(14_000 + r() * 2_000), "Gusto payroll", "maas");
      push(3, day, -(9_500 + r() * 900), "Gehalt", "maas");
    }
    if (dom === 15) {
      push(1, day, -25_000, "Wire to REXVEN TEKNOLOJI A.S.", "ic_transfer", "tr", "Rexven Teknoloji A.Ş.");
      // Gecikmeli ve kur farklı karşılık; son ay karşılıksız kalır (yoldaki para)
      if (d > 20) push(5, addDays(day, 2), 25_000 / RATE.TRY * 0.992, "SWIFT GELEN REXVEN LLC", "ic_transfer", "llc", "Rexven LLC");
    }
    if (dom === 20 && r() < 0.6) {
      push(3, day, -8_000, "To Rexven LLC", "ic_transfer", "llc");
      push(1, addDays(day, 1), 8_000 * RATE.EUR * 0.995, "Wise transfer REXVEN GMBH", "ic_transfer", "gmbh");
    }
  }
  return out;
})();

const PLANNED: PlannedItem[] = [
  planned(1, "tr", "out", "SGK + muhtasar", 640_000, "TRY", addDays(TODAY, 10), "monthly", null, 1),
  planned(2, "tr", "out", "Ofis kirası", 185_000, "TRY", addDays(TODAY, 15), "monthly", null, 1),
  planned(3, "llc", "out", "Federal vergi", 48_000, "USD", addDays(TODAY, 35), "none", null, 1),
  planned(4, "llc", "in", "Kurumsal proje ödemesi", 60_000, "USD", addDays(TODAY, 21), "none", null, 0.6),
  planned(5, "gmbh", "out", "Umsatzsteuer", 14_500, "EUR", addDays(TODAY, 24), "monthly", null, 1),
  planned(6, "gmbh", "in", "Amazon EU rezerv çözülmesi", 22_000, "EUR", addDays(TODAY, 42), "none", null, 0.8),
  planned(7, "tr", "out", "Tedarikçi: ambalaj", 420_000, "TRY", addDays(TODAY, -6), "none", null, 1),
  planned(8, "llc", "out", "Google Ads", 3_500, "USD", addDays(TODAY, 3), "weekly", addDays(TODAY, 120), 1),
  planned(9, "llc", "out", "Yıllık yazılım lisansları", 210_000, "USD", addDays(TODAY, 70), "none", null, 1),
];

function planned(
  id: number, company_id: CompanyId, direction: "in" | "out", title: string, amount: number, currency: string, due_date: string,
  recurrence: PlannedItem["recurrence"], recur_until: string | null, probability: number,
): PlannedItem {
  return {
    id, company_id, direction, title, counterparty: null, amount, currency, due_date, recurrence, recur_until, probability,
    status: "open", category_id: null, notes: null, amount_usd: r2(toUsd(amount, currency)),
    overdue: recurrence === "none" && due_date < TODAY,
  };
}

const DECISIONS: Decision[] = [
  dec(1, null, "Stripe tahsilatı GmbH'ye taşınsın", "AB müşterileri için KDV ve kur maliyeti düşer.", "Yusuf", "aksiyon", "yuksek", addDays(TODAY, -3), 18_000),
  dec(2, "tr", "Kargo sözleşmesi yeniden fiyatlansın", "Aras ve Yurtiçi teklifleri karşılaştırılacak.", "Burcu", "devam", "orta", addDays(TODAY, 14), 42_000),
  dec(3, "llc", "Mercury'de atıl nakit hazine fonuna", "", "Yusuf", "acik", "orta", addDays(TODAY, 30), 6_500),
  dec(4, "gmbh", "Revolut hesabı kapatılsın", "Wise yeterli; aylık ücret ve bakım yükü.", null, "acik", "dusuk", null, 1_200),
  dec(5, null, "Haftalık finans toplantısı pazartesi 10:00", "", "Yusuf", "tamam", "orta", addDays(TODAY, -20), null),
];

function dec(
  id: number, company_id: CompanyId | null, title: string, description: string, owner: string | null,
  status: Decision["status"], priority: Decision["priority"], due_date: string | null, impact_usd: number | null,
): Decision {
  return { id, company_id, title, description, owner, status, priority, due_date, impact_usd, meeting_date: null, created_at: ago(500), updated_at: ago(30), overdue: false };
}

// --- yardımcılar --------------------------------------------------------------------

function scopeOf(q: URLSearchParams): CompanyId[] {
  const c = q.get("company") ?? "all";
  return c === "all" ? ["llc", "gmbh", "tr"] : [c as CompanyId];
}

function range(q: URLSearchParams): [string, string] {
  return [q.get("start") ?? addDays(TODAY, -182), q.get("end") ?? TODAY];
}

const isTransfer = (t: Tx) => !!t.counterparty_company_id || KIND[t.category_id ?? ""] === "transfer";
const cash = (ids: CompanyId[]) => ACCOUNTS.filter((a) => a.active && ids.includes(a.company_id)).reduce((s, a) => s + toUsd(a.balance, a.currency), 0);

function expand(items: PlannedItem[], start: string, end: string) {
  const out: { item: PlannedItem; day: string; overdue: boolean }[] = [];
  for (const it of items) {
    if (it.status !== "open") continue;
    if (it.recurrence === "none") {
      if (it.due_date <= end) out.push({ item: it, day: it.due_date < start ? start : it.due_date, overdue: it.due_date < start });
      continue;
    }
    const until = it.recur_until && it.recur_until < end ? it.recur_until : end;
    const dom = Number(it.due_date.slice(8));
    for (let d = it.due_date, n = 0; d <= until && n < 600; n++) {
      if (d >= start) out.push({ item: it, day: d, overdue: false });
      if (it.recurrence === "weekly") d = addDays(d, 7);
      else {
        const x = new Date(`${d}T00:00:00Z`);
        const y = x.getUTCMonth() === 11 ? x.getUTCFullYear() + 1 : x.getUTCFullYear();
        const m = (x.getUTCMonth() + 1) % 12;
        const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
        d = iso(new Date(Date.UTC(y, m, Math.min(dom, last))));
      }
    }
  }
  return out;
}

function projection(ids: CompanyId[], weeks: number, weighted: boolean) {
  const first = monday(TODAY);
  const occ = expand(PLANNED.filter((p) => ids.includes(p.company_id)), TODAY, addDays(first, weeks * 7 - 1));
  let bal = cash(ids);
  return Array.from({ length: weeks }, (_, i) => {
    const ws = addDays(first, 7 * i);
    const we = addDays(ws, 6);
    let inn = 0;
    let out = 0;
    const items = occ
      .filter((o) => o.day >= ws && o.day <= we)
      .map((o) => {
        const v = toUsd(o.item.amount, o.item.currency) * (weighted ? o.item.probability : 1);
        if (o.item.direction === "in") inn += v;
        else out += v;
        return { item_id: o.item.id, title: o.item.title, company_id: o.item.company_id, day: o.day, usd: r2(o.item.direction === "in" ? v : -v), overdue: o.overdue };
      });
    bal += inn - out;
    return { week: ws, in: r2(inn), out: r2(out), close: r2(bal), items };
  });
}

function months(txs: Tx[]) {
  const m = new Map<string, { month: string; in: number; out: number; net: number }>();
  for (const t of txs) {
    if (isTransfer(t)) continue;
    const k = t.booked_at.slice(0, 7);
    const row = m.get(k) ?? { month: k, in: 0, out: 0, net: 0 };
    if (t.amount_usd >= 0) row.in += t.amount_usd;
    else row.out -= t.amount_usd;
    row.net += t.amount_usd;
    m.set(k, row);
  }
  return [...m.values()].sort((a, b) => a.month.localeCompare(b.month)).map((x) => ({ month: x.month, in: r2(x.in), out: r2(x.out), net: r2(x.net) }));
}

function history(ids: CompanyId[], start: string) {
  const points: string[] = [];
  for (let d = monday(start); d < TODAY; d = addDays(d, 7)) points.push(d);
  points.push(TODAY);
  return points.map((day) => {
    const row: Record<string, number | string> = { day };
    let total = 0;
    for (const c of ids) {
      let v = 0;
      for (const a of ACCOUNTS.filter((x) => x.active && x.company_id === c)) {
        const after = TXS.filter((t) => t.account_id === a.id && t.booked_at > day).reduce((s, t) => s + t.amount, 0);
        v += toUsd(a.balance - after, a.currency);
      }
      row[c] = r2(v);
      total += v;
    }
    row.total = r2(total);
    return row;
  });
}

// --- bilanço ---------------------------------------------------------------------------

const CATALOG: Snapshots["catalog"] = [
  { key: "current_assets", side: "asset", title: "Dönen varlıklar", groups: ["Hazır değerler", "Menkul kıymetler", "Ticari alacaklar", "Şirketler arası alacaklar", "Diğer alacaklar", "Stoklar", "Verilen avanslar ve peşin giderler", "Diğer dönen varlıklar"] },
  { key: "noncurrent_assets", side: "asset", title: "Duran varlıklar", groups: ["Uzun vadeli alacaklar", "Mali duran varlıklar", "Maddi duran varlıklar", "Maddi olmayan duran varlıklar", "Diğer duran varlıklar"] },
  { key: "current_liabilities", side: "liability", title: "Kısa vadeli yabancı kaynaklar", groups: ["Mali borçlar", "Ticari borçlar", "Şirketler arası borçlar", "Diğer borçlar", "Alınan avanslar", "Ödenecek vergi, SGK ve maaş", "Borç ve gider karşılıkları", "Diğer kısa vadeli yabancı kaynaklar"] },
  { key: "longterm_liabilities", side: "liability", title: "Uzun vadeli yabancı kaynaklar", groups: ["Uzun vadeli mali borçlar", "Uzun vadeli ticari borçlar", "Diğer uzun vadeli borçlar"] },
  { key: "equity", side: "liability", title: "Özkaynaklar", groups: ["Ödenmiş sermaye", "Sermaye yedekleri", "Kâr yedekleri", "Geçmiş yıllar kâr / zararı", "Dönem net kâr / zararı"] },
];
const SNAP_FX = { EUR: RATE.EUR, GBP: RATE.GBP, TRY: RATE.TRY };
const IC = new Set(["Şirketler arası alacaklar", "Şirketler arası borçlar"]);
const lineUsd = (l: SnapshotLine) => l.amount * (l.currency === "USD" ? 1 : SNAP_FX[l.currency as keyof typeof SNAP_FX]);
const div = (a: number, b: number) => (b > 0 ? Math.round((a / b) * 100) / 100 : null);

function sheetOf(lines: SnapshotLine[], eliminate = false): Sheet {
  const sections = CATALOG.map((c) => ({ key: c.key, title: c.title, side: c.side, usd: 0, groups: c.groups.map((name) => ({ name, usd: 0 })) }));
  let recv = 0;
  let pay = 0;
  const ents = new Map<number, { a: number; d: number; e: number; has: boolean }>();
  for (const l of lines) {
    const v = lineUsd(l);
    const ent = ents.get(l.snapshot_id) ?? { a: 0, d: 0, e: 0, has: false };
    if (l.section.includes("assets")) ent.a += v;
    else if (l.section === "equity") {
      ent.e += v;
      ent.has = ent.has || v !== 0;
    } else ent.d += v;
    ents.set(l.snapshot_id, ent);
    if (eliminate && IC.has(l.group_name)) {
      if (l.group_name === "Şirketler arası alacaklar") recv += v;
      else pay += v;
      continue;
    }
    const sec = sections.find((x) => x.key === l.section)!;
    sec.usd += v;
    const g = sec.groups.find((x) => x.name === l.group_name);
    if (g) g.usd += v;
    else sec.groups.push({ name: l.group_name, usd: v });
  }
  const get = (k: SectionKey) => sections.find((x) => x.key === k)!;
  const grp = (k: SectionKey, n: string) => get(k).groups.find((g) => g.name === n)?.usd ?? 0;
  const ca = get("current_assets").usd;
  const assets = ca + get("noncurrent_assets").usd;
  const cl = get("current_liabilities").usd;
  const debts = cl + get("longterm_liabilities").usd;
  const entered = get("equity").usd;
  const computed = [...ents.values()].filter((x) => !x.has).reduce((sum, x) => sum + x.a - x.d, 0);
  const hasEquity = [...ents.values()].some((x) => x.has);
  const equity = entered + computed;
  const diff = assets - debts - equity;
  return {
    assets_usd: r2(assets),
    debts_usd: r2(debts),
    equity_usd: r2(equity),
    equity_entered_usd: r2(entered),
    computed_equity_usd: r2(computed),
    has_equity: hasEquity,
    liabilities_and_equity_usd: r2(debts + equity),
    difference_usd: r2(diff),
    balanced: Math.abs(diff) <= 1,
    eliminated_receivables_usd: r2(recv),
    eliminated_payables_usd: r2(pay),
    elimination_gap_usd: r2(recv - pay),
    sections: sections.map((x) => ({ ...x, usd: r2(x.usd), groups: x.groups.map((g) => ({ ...g, usd: r2(g.usd) })) })),
    ratios: {
      current: div(ca, cl),
      acid_test: div(ca - grp("current_assets", "Stoklar"), cl),
      cash: div(grp("current_assets", "Hazır değerler"), cl),
      working_capital_usd: r2(ca - cl),
      debt_to_equity: div(debts, equity),
      equity_ratio: div(equity, assets),
    },
    missing_fx: [],
  };
}

function snapshotLines(id: number, company_id: CompanyId, scale: number): SnapshotLine[] {
  const lines: SnapshotLine[] = [];
  const push = (section: SectionKey, group_name: string, label: string, amount: number, currency: string, origin: SnapshotLine["origin"]) =>
    lines.push({
      id: id * 100 + lines.length, snapshot_id: id, side: section.includes("assets") ? "asset" : "liability", section,
      group_name, label, amount: r2(amount), currency, origin, sort: lines.length,
    });
  for (const a of ACCOUNTS.filter((x) => x.company_id === company_id)) {
    if (a.balance < 0) push("current_liabilities", "Mali borçlar", a.name, -a.balance * scale, a.currency, "account");
    else push("current_assets", a.type === "shipping" ? "Verilen avanslar ve peşin giderler" : "Hazır değerler", a.name, a.balance * scale, a.currency, "account");
  }
  for (const p of PLANNED.filter((x) => x.company_id === company_id && x.recurrence === "none" && x.status === "open")) {
    if (p.direction === "in") push("current_assets", "Ticari alacaklar", p.title, p.amount, p.currency, "planned");
    else push("current_liabilities", "Ticari borçlar", p.title, p.amount, p.currency, "planned");
  }
  if (company_id === "tr") {
    push("current_assets", "Stoklar", "Ambalaj ve ürün stoğu", 1_850_000, "TRY", "manual");
    push("noncurrent_assets", "Maddi duran varlıklar", "Depo raf sistemi ve demirbaş", 940_000, "TRY", "manual");
    push("current_liabilities", "Ticari borçlar", "Ambalaj tedarikçisi", 260_000, "TRY", "manual");
    push("current_liabilities", "Ödenecek vergi, SGK ve maaş", "Eylül KDV", 410_000, "TRY", "manual");
    push("current_liabilities", "Şirketler arası borçlar", "Rexven LLC", 75_000, "USD", "intercompany");
    push("longterm_liabilities", "Uzun vadeli mali borçlar", "KOSGEB kredisi", 1_200_000, "TRY", "manual");
  }
  if (company_id === "llc") {
    push("current_assets", "Şirketler arası alacaklar", "Rexven TR", 75_000, "USD", "intercompany");
    push("current_assets", "Şirketler arası alacaklar", "Rexven GmbH", 18_000, "USD", "intercompany");
    push("noncurrent_assets", "Maddi olmayan duran varlıklar", "Marka ve alan adları", 15_000, "USD", "manual");
    push("current_liabilities", "Ticari borçlar", "Ajans faturası", 12_000, "USD", "manual");
    push("equity", "Ödenmiş sermaye", "Sermaye", 50_000, "USD", "manual");
    // Denk bir örnek: birikmiş kâr = aktif − yabancı kaynak − sermaye
    const sh = sheetOf(lines);
    push("equity", "Geçmiş yıllar kâr / zararı", "Birikmiş kâr", sh.assets_usd - sh.debts_usd - 50_000, "USD", "manual");
  }
  if (company_id === "gmbh") {
    push("current_liabilities", "Şirketler arası borçlar", "Rexven LLC", 16_500, "EUR", "intercompany");
    push("current_liabilities", "Borç ve gider karşılıkları", "Yıl sonu denetim karşılığı", 6_000, "EUR", "manual");
    push("equity", "Ödenmiş sermaye", "Stammkapital", 25_000, "EUR", "manual");
  }
  return lines;
}

function snapshot(id: number, company_id: CompanyId, week: string, locked: boolean, scale: number): SnapshotCard {
  const lines = snapshotLines(id, company_id, scale);
  return {
    id, company_id, week_date: week, locked, locked_at: locked ? ago(24 * 6) : null,
    notes: company_id === "tr" ? "SGK ödemesi bu hafta." : "", fx: SNAP_FX, sheet: sheetOf(lines), previous: null, lines,
  };
}

const THIS_WEEK = monday(TODAY);
const LAST_WEEK = addDays(THIS_WEEK, -7);
const SNAPSHOTS: SnapshotCard[] = [
  snapshot(1, "llc", LAST_WEEK, true, 0.94),
  snapshot(2, "gmbh", LAST_WEEK, true, 0.97),
  snapshot(3, "tr", LAST_WEEK, true, 1.08),
  snapshot(4, "llc", THIS_WEEK, false, 1),
  snapshot(5, "gmbh", THIS_WEEK, false, 1),
  snapshot(6, "tr", THIS_WEEK, false, 1),
];
const brief = (week: string, sh: Sheet): SheetBrief => ({ week, assets_usd: sh.assets_usd, debts_usd: sh.debts_usd, equity_usd: sh.equity_usd });
for (const s of SNAPSHOTS) {
  const prev = SNAPSHOTS.find((x) => x.company_id === s.company_id && x.week_date < s.week_date);
  s.previous = prev ? brief(prev.week_date, prev.sheet) : null;
}

// --- uçlar -----------------------------------------------------------------------------

export function mockFinance(method: string, url: string): unknown {
  const [path, query = ""] = url.split("?");
  const q = new URLSearchParams(query);
  const ids = scopeOf(q);

  if (method !== "GET") return mockWrite(method, path);

  if (path === "/api/finance/meta") return { companies: COMPANIES, categories: CATEGORIES, ...FX };
  if (path === "/api/finance/accounts") return { accounts: ACCOUNTS.filter((a) => ids.includes(a.company_id)), ...FX };

  if (path === "/api/finance/monthly") {
    // Uydurma rakamlar: aylık sonuç kartının görünümü için.
    const aylar = Array.from({ length: 12 }, (_, i) => {
      const d = new Date(`${TODAY.slice(0, 7)}-01T00:00:00Z`);
      d.setUTCMonth(d.getUTCMonth() - i);
      return d.toISOString().slice(0, 7);
    });
    const month = new URLSearchParams(url.split("?")[1] ?? "").get("month") ?? aylar[0];
    const devam = month === aylar[0];
    return {
      month, from: `${month}-01`, until: devam ? TODAY : `${month}-28`, devam, aylar,
      hizmet: { satirlar: [{ ad: "Rexven-Premium", adet: 12, tl: 1_200_000, usd: 28_000 }, { ad: "Rexven-Plus", adet: 20, tl: 400_000, usd: 9_300 }], yurtdisi: 2_000, iade: 0, toplam: 39_300, tr_tahsilat: 0 },
      platform: { urun: 11_000, magaza: 3_000, kargo: 1_500, toplam: 15_500, kargo_gelir: 6_000, kargo_maliyet: 4_500, kargo_tahmin: 0, dokum_son: null, taranan: TODAY },
      affiliate: 1_250, diger_gelir: 0, gelir: 54_800,
      indirimler: [{ ad: "Satış iadeleri", usd: 300 }, { ad: "KDV1 (aylık KDV)", usd: 1_500 }], net_hasilat: 53_000,
      gruplar: [
        { ad: "Personel", usd: 21_000, satirlar: [{ ad: "Net maaş", id: "maas", usd: 12_000, tahmini: 0 }, { ad: "Bu ayın birikmiş personel gideri", id: null, usd: 9_000, tahmini: devam ? 9_000 : 0 }] },
        { ad: "Yazılım", usd: 3_200, satirlar: [{ ad: "Yazılım / Abonelik", id: "yazilim", usd: 3_200, tahmini: 0 }] },
      ],
      faaliyet_gider: 24_200, tahakkuk: devam ? 9_000 : 0, favok: 28_800, amortisman: 100, faaliyet_kari: 28_700, finansman: 50,
      vergi_oncesi: 28_650, vergi_orani: 0.21, vergi_yapisi: "C-Corp", vergi: 6_016.5, odenen_vergi: 0,
      kategorisiz: [], gider: 32_166.5, kar: 22_633.5, kur_eksik: [],
      sirketler: [{ id: "llc", ad: "LLC", ulke: "US" }, { id: "tr", ad: "TR", ulke: "TR" }], brut_kar: 53_000,
      tablo: [
        { ad: "Hasılat", not: "", tur: "baslik", seviye: 0, git: null, sirket: {}, toplam: null, bolum: null, ust: null, alt: false, ozet: null },
        { ad: "Hizmet satışları", not: "", tur: "satir", seviye: 0, git: null, sirket: { llc: 0, tr: 39300 }, toplam: 39300, bolum: 0, ust: null, alt: false, ozet: null },
        { ad: "Platform ürün satışları", not: "", tur: "satir", seviye: 0, git: null, sirket: { llc: 15500, tr: 0 }, toplam: 15500, bolum: 0, ust: null, alt: false, ozet: null },
        { ad: "Brüt hasılat", not: "", tur: "ara", seviye: 0, git: null, sirket: { llc: 15500, tr: 39300 }, toplam: 54800, bolum: null, ust: null, alt: false, ozet: null },
        { ad: "Net hasılat", not: "", tur: "ara", seviye: 0, git: null, sirket: { llc: 15500, tr: 37500 }, toplam: 53000, bolum: null, ust: null, alt: false, ozet: null },
        { ad: "Faaliyet giderleri", not: "", tur: "baslik", seviye: 0, git: null, sirket: {}, toplam: null, bolum: null, ust: null, alt: false, ozet: { sirket: { llc: -12000, tr: -12200 }, toplam: -24200 } },
        { ad: "Personel", not: "", tur: "satir", seviye: 0, git: null, sirket: { llc: -12000, tr: -9000 }, toplam: -21000, bolum: 5, ust: null, alt: true, ozet: null },
        { ad: "Net maaş", not: "", tur: "satir", seviye: 1, git: null, sirket: { llc: -12000, tr: 0 }, toplam: -12000, bolum: 5, ust: 6, alt: false, ozet: null },
        { ad: "Yazılım", not: "", tur: "satir", seviye: 0, git: null, sirket: { llc: 0, tr: -3200 }, toplam: -3200, bolum: 5, ust: null, alt: false, ozet: null },
        { ad: "Faaliyet kârı", not: "", tur: "ara", seviye: 0, git: null, sirket: { llc: 3500, tr: 25300 }, toplam: 28800, bolum: null, ust: null, alt: false, ozet: null },
        { ad: "Net kâr", not: "", tur: "son", seviye: 0, git: null, sirket: { llc: 2765, tr: 19868 }, toplam: 22633, bolum: null, ust: null, alt: false, ozet: null },
      ],
    };
  }
  if (path === "/api/finance/overview") {
    const [start] = range(q);
    const hist = history(ids, start);
    const total = r2(cash(ids));
    const proj = projection(ids, 13, true);
    const low = proj.reduce((m, w) => (w.close < m.close ? w : m), proj[0]);
    const accounts = ACCOUNTS.filter((a) => ids.includes(a.company_id));
    const overdue = PLANNED.filter((p) => ids.includes(p.company_id) && p.overdue);
    const gap = proj.find((w) => w.close < 0) ?? null;
    return {
      as_of: new Date().toISOString(),
      cash_usd: total,
      start_cash_usd: Number(hist[0].total),
      change_usd: r2(total - Number(hist[0].total)),
      net_flow_usd: r2(months(TXS.filter((t) => ids.includes(t.company_id) && t.booked_at >= start)).reduce((s, m) => s + m.net, 0)),
      companies: COMPANIES.filter((c) => ids.includes(c.id)).map((c) => {
        const usd = cash([c.id]);
        return { id: c.id, name: c.name, currency: c.base_currency, cash_usd: r2(usd), cash_local: r2(usd / RATE[c.base_currency]), accounts: accounts.filter((a) => a.company_id === c.id).length };
      }),
      history: hist,
      projection: proj.map((w) => ({ week: w.week, close: w.close })),
      lowest: { week: low.week, close: low.close },
      alerts: {
        cash_gap: gap ? { week: gap.week, close: gap.close } : null,
        overdue: { count: overdue.length, usd: r2(overdue.reduce((s, p) => s + p.amount_usd, 0)) },
        sync_errors: accounts.filter((a) => a.sync_error).map((a) => ({ id: a.id, name: a.name, error: a.sync_error })),
        stale: accounts.filter((a) => !a.sync_error && a.provider === "csv" && a.last_synced_at! < ago(24 * 7)).map((a) => ({ id: a.id, name: a.name, last_synced_at: a.last_synced_at })),
        warnings: accounts.filter((a) => a.sync_warning).map((a) => ({ id: a.id, name: a.name, warning: a.sync_warning })),
      },
      open_actions: DECISIONS.filter((d) => d.status === "aksiyon" && (!d.company_id || ids.includes(d.company_id))).length,
      ...FX,
    };
  }

  if (path === "/api/finance/flows") {
    const [start, end] = range(q);
    const txs = TXS.filter((t) => ids.includes(t.company_id) && t.booked_at >= start && t.booked_at <= end);
    const m = months(txs);
    const cats = new Map<string, { id: string | null; name: string; in: number; out: number; count: number }>();
    for (const t of txs) {
      if (isTransfer(t)) continue;
      const k = t.category_id ?? "_none";
      const row = cats.get(k) ?? { id: t.category_id, name: CATEGORIES.find((c) => c.id === t.category_id)?.name ?? "Kategorisiz", in: 0, out: 0, count: 0 };
      if (t.amount_usd >= 0) row.in += t.amount_usd;
      else row.out -= t.amount_usd;
      row.count++;
      cats.set(k, row);
    }
    const kind = q.get("kind") ?? "all";
    const cat = q.get("category");
    const needle = (q.get("q") ?? "").toLocaleLowerCase("tr");
    let list = txs.filter((t) =>
      kind === "transfer" ? isTransfer(t) : kind === "in" ? !isTransfer(t) && t.amount > 0 : kind === "out" ? !isTransfer(t) && t.amount < 0 : kind === "uncategorized" ? !isTransfer(t) && !t.category_id : true,
    );
    if (cat) list = list.filter((t) => (t.category_id ?? "_none") === cat);
    if (needle) list = list.filter((t) => `${t.description} ${t.counterparty ?? ""}`.toLocaleLowerCase("tr").includes(needle));
    list = [...list].sort((a, b) => b.booked_at.localeCompare(a.booked_at) || b.id - a.id);
    const limit = Number(q.get("limit") ?? 100);
    const sum = (k: "in" | "out" | "net") => r2(m.reduce((s, x) => s + x[k], 0));
    return {
      months: m,
      categories: [...cats.values()].map((c) => ({ ...c, in: r2(c.in), out: r2(c.out) })).sort((a, b) => b.in + b.out - (a.in + a.out)),
      totals: { in: sum("in"), out: sum("out"), net: sum("net") },
      transactions: list.slice(0, limit),
      total: list.length,
      ...FX,
    };
  }

  if (path === "/api/finance/projection") {
    const weeks = Number(q.get("weeks") ?? 13);
    const weighted = q.get("weighted") !== "false";
    const floor = Number(q.get("floor") ?? 0);
    const rows = projection(ids, weeks, weighted);
    const low = rows.reduce((m, w) => (w.close < m.close ? w : m), rows[0]);
    const below = rows.find((w) => w.close < floor);
    return {
      start_cash_usd: r2(cash(ids)),
      weeks: rows,
      lowest: { week: low.week, close: low.close },
      first_below: below ? { week: below.week, close: below.close } : null,
      floor,
      weighted,
      items: PLANNED.filter((p) => ids.includes(p.company_id)).sort((a, b) => Number(a.status !== "open") - Number(b.status !== "open") || a.due_date.localeCompare(b.due_date)),
      ...FX,
    };
  }

  if (path === "/api/finance/snapshots") {
    const inScope = SNAPSHOTS.filter((s) => ids.includes(s.company_id));
    const weeks = [...new Set(inScope.map((s) => s.week_date))].sort().reverse();
    const week = q.get("week") ?? weeks[0] ?? null;
    const cards = inScope.filter((s) => s.week_date === week);
    const multi = ids.length > 1;
    const linesOf = (list: SnapshotCard[]) => list.flatMap((c) => c.lines);
    const consolidated = multi && cards.length ? sheetOf(linesOf(cards), true) : null;
    const prevWeek = weeks.find((w) => week && w < week);
    const prevCons = multi && prevWeek ? brief(prevWeek, sheetOf(linesOf(inScope.filter((s) => s.week_date === prevWeek)), true)) : null;
    const tot = sheetOf(linesOf(cards), multi);
    return {
      weeks, week, snapshots: cards, consolidated, previous_consolidated: prevCons,
      totals: { assets_usd: tot.assets_usd, debts_usd: tot.debts_usd, equity_usd: tot.equity_usd },
      missing_fx: [], catalog: CATALOG,
    };
  }

  // Dönem sonu bilançosu: son iki hafta dönem sonu ve önceki dönem sonu yerine
  if (path === "/api/finance/snapshots/period") {
    const inScope = SNAPSHOTS.filter((s) => ids.includes(s.company_id));
    const weeks = [...new Set(inScope.map((s) => s.week_date))].sort().reverse();
    const cards = inScope.filter((s) => s.week_date === weeks[0]);
    const multi = ids.length > 1;
    const linesOf = (list: SnapshotCard[]) => list.flatMap((c) => c.lines);
    const tot = sheetOf(linesOf(cards), multi);
    const prev = weeks[1] ? brief(weeks[1], sheetOf(linesOf(inScope.filter((s) => s.week_date === weeks[1])), true)) : null;
    const period = q.get("period") ?? "ay";
    const ends = period === "yil" ? ["2026-12-31", "2025-12-31"] : period === "ceyrek" ? ["2026-12-31", "2026-09-30", "2026-06-30"] : ["2026-10-31", "2026-09-30", "2026-08-31"];
    return {
      weeks: weeks.slice(0, 2), week: weeks[0] ?? null, snapshots: cards,
      consolidated: multi && cards.length ? sheetOf(linesOf(cards), true) : null,
      previous_consolidated: multi ? prev : null,
      totals: { assets_usd: tot.assets_usd, debts_usd: tot.debts_usd, equity_usd: tot.equity_usd },
      missing_fx: [], catalog: CATALOG,
      period, end: q.get("end") ?? ends[0], ongoing: !q.get("end"), previous_end: ends[1], ends, gaps: [],
      as_of: new Date().toISOString(),
    };
  }

  if (path === "/api/finance/snapshots/summary") {
    return { text: "12 Eki 2026 haftalık finans özeti\n\nKONSOLİDE\nAktifler: $498.120\nPasifler: $86.400\nNet: $411.720\n" };
  }

  if (path === "/api/finance/uncategorized") {
    type Row = { company_id: CompanyId; direction: "in" | "out"; pattern: string; label: string; count: number; usd: number; first: string; last: string; txs: Tx[] };
    const groups = new Map<string, Row>();
    const ustart = q.get("start") ?? "0000-00-00";
    const uend = q.get("end") ?? "9999-99-99";
    const pool = TXS.filter((t) => ids.includes(t.company_id) && !t.category_id && !t.counterparty_company_id && t.booked_at >= ustart && t.booked_at <= uend);
    for (const t of pool) {
      const label = t.counterparty || t.description;
      const direction = t.amount > 0 ? "in" : "out";
      const key = `${t.company_id}|${direction}|${label.toLowerCase()}`;
      const row = groups.get(key) ?? { company_id: t.company_id, direction, pattern: label.toLowerCase(), label, count: 0, usd: 0, first: t.booked_at, last: t.booked_at, txs: [] };
      row.count++;
      row.usd = r2(row.usd + Math.abs(t.amount_usd));
      row.txs.push(t);
      if (t.booked_at < row.first) row.first = t.booked_at;
      if (t.booked_at > row.last) row.last = t.booked_at;
      groups.set(key, row);
    }
    const items = [...groups.values()].sort((a, b) => b.usd - a.usd).slice(0, 15);
    for (const row of items) row.txs = row.txs.sort((a, b) => b.booked_at.localeCompare(a.booked_at)).slice(0, 50);
    return { items, total: pool.length, missing_fx: [] };
  }

  if (path === "/api/finance/rules") {
    return {
      rules: [
        { id: 1, company_id: null, direction: "in", match_type: "contains", pattern: "stripe", category_id: "satis", source: "system", label: null, matched: 180 },
        { id: 2, company_id: null, direction: "out", match_type: "contains", pattern: "dhl", category_id: "kargo", source: "system", label: null, matched: 64 },
        { id: 3, company_id: "llc", direction: "out", match_type: "exact", pattern: "aspol print inc", category_id: "uretici", source: "user", label: "ASPOL PRINT INC", matched: 6 },
        { id: 4, company_id: "tr", direction: "out", match_type: "exact", pattern: "pos komisyon", category_id: "banka", source: "user", label: "POS komisyon", matched: 41 },
      ],
    };
  }

  if (path === "/api/finance/recurring") {
    const [start, end] = range(q);
    const it = (key: string, label: string, category_id: string | null, cadence: string, count: number, median: number, monthly: number, last: string, extra: Partial<{ rising: boolean; stopped: boolean; accounts: string[] }> = {}) => ({
      key, label, category_id, company_id: "llc", accounts: extra.accounts ?? ["Wise USD"], count, months: 3, cadence, total_usd: r2(monthly * 3), median_usd: median, last_usd: extra.rising ? r2(median * 1.4) : median,
      monthly_usd: monthly, yearly_usd: r2(monthly * 12), first: addDays(TODAY, -88), last, next_due: cadence === "düzensiz" ? null : addDays(last, cadence === "aylık" ? 30 : 14), rising: !!extra.rising, stopped: !!extra.stopped,
    });
    const items = [
      it("aspol print inc", "ASPOL PRINT INC", "uretici", "iki haftalık", 6, 155_567, 315_899, addDays(TODAY, -12)),
      it("atolye llc", "Atolye LLC", "uretici", "iki haftalık", 5, 86_187, 126_343, addDays(TODAY, -9)),
      it("stamps.com", "Stamps.com", "kargo", "sık", 53, 1_000, 23_333, addDays(TODAY, -1), { accounts: ["Mercury IO kart"] }),
      it("shipstation", "Shipstation", "kargo", "sık", 36, 600, 7_203, addDays(TODAY, -2), { accounts: ["Mercury IO kart"] }),
      it("muhammet ibrahim guzelsoy", "muhammet ibrahim güzelsoy", "ortak", "aylık", 3, 6_258, 6_238, addDays(TODAY, -20)),
      it("zoho corporation", "Zoho Corporation", "yazilim", "aylık", 3, 4_499, 4_499, addDays(TODAY, -6), { accounts: ["Mercury IO kart"], rising: true }),
      it("zafer karakaya", "zafer karakaya", "yuklenici", "aylık", 3, 3_704, 4_052, addDays(TODAY, -20)),
      it("google cloud", "Google Cloud", "yazilim", "aylık", 3, 1_068, 1_068, addDays(TODAY, -4), { accounts: ["Mercury IO kart"] }),
      it("runpod", "RunPod", "yazilim", "sık", 32, 50, 685, addDays(TODAY, 0), { accounts: ["Mercury IO kart"] }),
      it("openai", "OpenAI", "yazilim", "aylık", 4, 254, 339, addDays(TODAY, -11), { accounts: ["Mercury IO kart"] }),
      it("x corp advertising", "X Corp Advertising", "reklam", "düzensiz", 3, 96, 96, addDays(TODAY, -1), { accounts: ["Mercury IO kart"] }),
      it("my future education ltd", "My Future Education Ltd", null, "aylık", 3, 383, 186, addDays(TODAY, -45), { stopped: true }),
    ];
    const groups = new Map<string, { id: string; name: string; monthly_usd: number; count: number }>();
    for (const i of items) {
      const id = i.category_id ?? "_none";
      const g = groups.get(id) ?? { id, name: CATEGORIES.find((c) => c.id === i.category_id)?.name ?? "Kategorisiz", monthly_usd: 0, count: 0 };
      g.monthly_usd = r2(g.monthly_usd + i.monthly_usd);
      g.count += 1;
      groups.set(id, g);
    }
    return { start, end, monthly_usd: r2(items.reduce((s, i) => s + i.monthly_usd, 0)), groups: [...groups.values()].sort((a, b) => b.monthly_usd - a.monthly_usd), items, ...FX };
  }

  if (path === "/api/finance/tax") {
    const [start, end] = range(q);
    const llcCash = cash(["llc"]);
    const wallets = [
      { id: 1, company_id: "llc", kind: "seller", name: "Rexven platformu", balance: 412_300, balance_usd: 412_300, currency: "USD", as_of: TODAY, notes: "1000 cüzdan · otomatik", active: true, sort: 0, source: "rexven", updated_at: ago(30), current: true, year_start: false },
      { id: 5, company_id: "llc", kind: "seller", name: "Toplam", balance: 298_000, balance_usd: 298_000, currency: "USD", as_of: `${TODAY.slice(0, 4)}-01-01`, notes: null, active: true, sort: 0, source: "manual", updated_at: ago(30), current: false, year_start: true },
      { id: 2, company_id: "llc", kind: "producer", name: "ASPOL PRINT INC", balance: 96_400, balance_usd: 96_400, currency: "USD", as_of: addDays(TODAY, -1), notes: null, active: true, sort: 0, source: "manual", updated_at: ago(20), current: true, year_start: false },
      { id: 3, company_id: "llc", kind: "producer", name: "Atolye LLC", balance: 41_250, balance_usd: 41_250, currency: "USD", as_of: addDays(TODAY, -1), notes: null, active: true, sort: 1, source: "manual", updated_at: ago(20), current: true, year_start: false },
      { id: 4, company_id: "llc", kind: "producer", name: "Zanaart LLC", balance: -8_000, balance_usd: -8_000, currency: "USD", as_of: addDays(TODAY, -6), notes: "avans", active: true, sort: 2, source: "manual", updated_at: ago(140), current: true, year_start: false },
    ] as const;
    const seller = 412_300;
    const producer = 96_400 + 41_250 - 8_000;
    const net = llcCash - seller - producer;
    const yearStart = r2(net - 410_000); // örnek: yıl başından 410 B$ kâr
    const elapsed = Math.round((Date.parse(TODAY) - Date.parse(`${TODAY.slice(0, 4)}-01-01`)) / 86_400_000) + 1;
    const ytd = net - yearStart;
    const projected = (ytd * 365) / elapsed;
    const partners = [
      { name: "Ana ortak", share: 0.805 }, { name: "yusuf aras", share: 0.06 }, { name: "muhammet ibrahim güzelsoy", share: 0.06 },
      { name: "mustafa eren tuna", share: 0.03 }, { name: "mehmet tek", share: 0.03 }, { name: "yusuf ali nazlum", share: 0.015 },
    ];
    const brackets: [number, number][] = [[12_400, 0.1], [50_400, 0.12], [105_700, 0.22], [201_775, 0.24], [256_225, 0.32], [640_600, 0.35], [Infinity, 0.37]];
    const indiv = (x: number) => { let t = 0, lo = 0; for (const [top, r] of brackets) { if (x <= lo) break; t += (Math.min(x, top) - lo) * r; lo = top; } return r2(t); };
    const p = Math.max(projected, 0);
    const prows = partners.map((x) => ({ name: x.name, share: x.share, income_usd: r2(p * x.share), tax_usd: indiv(p * x.share), withheld_usd: r2(p * x.share * 0.37) }));
    const foreign = 0.62;
    const fdii = r2(p * foreign * 0.14 + p * (1 - foreign) * 0.21);
    const paidOut = (p - fdii) * 0.2;
    const drows = partners.map((x) => ({ name: x.name, share: x.share, income_usd: r2(paidOut * x.share), tax_usd: r2(paidOut * x.share * 0.2), withheld_usd: r2(paidOut * x.share * 0.2) }));
    const sum = (rows: typeof prows, k: "tax_usd" | "withheld_usd") => rows.reduce((t, r) => t + r[k], 0);
    const sc = (key: string, title: string, note: string, tax: number, paid: number, corporate: number, current: boolean, rows: typeof prows) =>
      ({ key, title, note, tax_usd: r2(tax), tax_ytd_usd: r2((tax * elapsed) / 365), llc_paid_usd: r2(paid), corporate_usd: corporate, refund_usd: r2(Math.max(paid - tax, 0)), rate: p > 0 ? Math.round((tax / p) * 10000) / 10000 : null, current, partners: rows });
    const names = ["Betul Coban", "TEKALP LLC", "SOVEREIGN SPARKLE", "Ali Tozun", "Real Famous Ltd", "MUSTAFA SARI"];
    return {
      company_id: "llc", as_of: new Date().toISOString(), year: Number(TODAY.slice(0, 4)), start, end,
      base: { cash_usd: r2(llcCash), seller_usd: seller, producer_usd: producer, net_assets_usd: r2(net) },
      year_start: { source: "auto", net_usd: yearStart, history_from: `${TODAY.slice(0, 4)}-01-01`, cash_usd: r2(yearStart + 298_000 + 19_550), seller_usd: 298_000, producer_usd: 0, prior_tax_usd: 19_550 },
      profit: { ytd_usd: r2(ytd), projected_usd: r2(projected), elapsed_days: elapsed },
      payments: { since: "2026-07-18", partners_usd: 56_382.99, contractors_usd: 26_401.62, irs_usd: 19_550 },
      advice: [
        { tone: "oneri", title: "2026: LLC'de kalın", text: "Kâr şirkette kalsa bile fark küçük. Ortaklara düzenli ödeme var; C-Corp'ta dağıtılan kâr ikinci kez vergilenir." },
        { tone: "bilgi", title: "2027 için", text: "2027 başından geçerli olması için Form 8832 en geç 16.03.2027 tarihine kadar verilmeli." },
      ],
      settings: { year_start_net_assets: null, distributions: 0, contributions: 0, structure: "partnership", dividend_ratio: 0.2, fdii_share: null, partners, updated_at: ago(3) },
      foreign_share: foreign,
      foreign_share_estimate: foreign,
      accounts: ACCOUNTS.filter((a) => a.company_id === "llc" && a.active).map((a) => ({ id: a.id, name: a.name, currency: a.currency, balance: a.balance, balance_usd: r2(toUsd(a.balance, a.currency)), balance_at: a.balance_at })),
      wallets,
      scenarios: [
        sc("partnership", "LLC · çok ortaklı (ortaklık)", "şirket vergisi yok; her ortak payı kadar 1040-NR, kademeli %10–37. LLC yabancı ortaklar adına %37 §1446 stopajını peşin öder, fazlası ortağa iade", sum(prows, "tax_usd"), sum(prows, "withheld_usd"), 0, true, prows),
        sc("ccorp", "C-Corp · çok ortaklı", "kurumlar vergisi: yurtdışı müşteri payı %62 → %14 (FDII), kalanı %21; vergi sonrası kârın %20'i dağıtılır, %20 kâr payı stopajı", fdii + sum(drows, "tax_usd"), fdii + sum(drows, "tax_usd"), fdii, false, drows),
      ],
      deposits: {
        usd: 1_752_649.68, count: 5_541, refunds_usd: 3_224.82, without_ref: 2_866, customers: 1_284,
        channels: [{ account_id: 9, name: "Wise USD", usd: 1_032_567.89, count: 3_840 }, { account_id: 2, name: "Mercury ••4259", usd: 720_081.79, count: 1_701 }, { account_id: 11, name: "Stripe", usd: 452_888.55, count: 2_866 }],
        top: names.map((name, i) => ({ ref: `REX-${110039 + i * 9371}`, name, usd: 18_400 - i * 2_150, count: 24 - i * 3, last: addDays(TODAY, -i) })),
      },
      ...FX,
    };
  }

  if (path === "/api/finance/payroll") {
    // Örnek kişiler; gerçek maaş verisi yalnız veritabanında.
    const line = (id: number, person: string, unit: string, company_id: "llc" | "gmbh" | "tr", kind: "bordro" | "sozlesme", currency: string, amount: number, net: number, brut: number, employer: number, benefits: number, severance: number, rate: number, extra: Partial<{ c_level: boolean; label: string; basis: "net" | "brut" }> = {}) => {
      const total = brut + employer + benefits + severance;
      return { id, person, unit, c_level: !!extra.c_level, start_date: "2024-05-13", company_id, kind, currency, amount, basis: extra.basis ?? "net", meal: benefits, label: extra.label ?? null, active: true, notes: null, sort: 0, net, brut, employee: r2(brut - net), employer, benefits, severance, total: r2(total), total_usd: r2(total * rate) };
    };
    const TRY = 0.02, EUR = 1.12;
    const people = [
      [line(1, "Örnek Kurucu", "C-Level", "tr", "bordro", "TRY", 28075.5, 28075.5, 33030, 7184, 7260, 2753, TRY, { c_level: true }), line(2, "Örnek Kurucu", "C-Level", "llc", "sozlesme", "USD", 4184, 4184, 4184, 0, 0, 0, 1, { c_level: true })],
      [line(3, "Örnek Yazılımcı", "Yazılım", "tr", "bordro", "TRY", 102740, 102740, 153800, 33452, 7260, 6144, TRY)],
      [line(4, "Örnek Mentor", "Mentor", "llc", "sozlesme", "TRY", 84000, 84000, 84000, 0, 0, 0, TRY)],
      [line(5, "Örnek Destek", "Support", "gmbh", "bordro", "EUR", 4100, 2654, 4100, 867, 0, 0, EUR, { basis: "brut" })],
    ].map((lines) => {
      const sum = (k: "net" | "employee" | "employer" | "benefits" | "severance" | "total") => r2(lines.reduce((s, l) => s + l[k] * (l.total_usd / l.total), 0));
      return { person: lines[0].person, unit: lines[0].unit, c_level: lines[0].c_level, start_date: lines[0].start_date, lines, net_usd: sum("net"), employee_usd: sum("employee"), employer_usd: sum("employer"), benefits_usd: sum("benefits"), severance_usd: sum("severance"), total_usd: sum("total") };
    });
    const keys = ["net_usd", "employee_usd", "employer_usd", "benefits_usd", "severance_usd", "total_usd"] as const;
    const totalOf = (rows: typeof people) => Object.fromEntries(keys.map((k) => [k, r2(rows.reduce((s, p) => s + p[k], 0))])) as Record<(typeof keys)[number], number>;
    const totals = totalOf(people);
    const staff = people.filter((p) => !p.c_level);
    const byCo = (["tr", "llc", "gmbh"] as const).map((company_id) => {
      const lines = people.flatMap((p) => p.lines).filter((l) => l.company_id === company_id);
      const part = (k: "net" | "employee" | "employer" | "benefits" | "severance" | "total") => r2(lines.reduce((s, l) => s + l[k] * (l.total_usd / l.total), 0));
      return { company_id, headcount: new Set(lines.map((l) => l.person)).size, net_usd: part("net"), employee_usd: part("employee"), employer_usd: part("employer"), benefits_usd: part("benefits"), severance_usd: part("severance"), total_usd: part("total") };
    });
    return {
      people, companies: byCo, totals, headcount: people.length, staff_headcount: staff.length,
      per_head_monthly_usd: r2(staff.reduce((s, p) => s + p.total_usd, 0) / staff.length), burden_ratio: r2(totals.total_usd / totals.net_usd),
      inactive: [], params: { tr_sgk_isveren: 0.2175, tr_kidem_tavan: 73729.87, tr_asgari_brut: 33030, de_umlagen: 0.02 },
      fx_date: TODAY, fx: { TRY, EUR }, missing_fx: [], on: TODAY, today: TODAY, next_change: "2027-01-01",
    };
  }

  if (path === "/api/finance/compass") {
    // Örnek kişiler; gerçek maaş verisi yalnız veritabanında.
    const ln = (id: number, company_id: "llc" | "gmbh" | "tr", kind: "bordro" | "sozlesme", currency: string, amount: number, rate: number, cost_usd: number, cost27_usd: number, extra: Partial<{ basis: "net" | "brut"; asgari: boolean; label: string }> = {}) => ({
      id, company_id, kind, currency, basis: extra.basis ?? "net", label: extra.label ?? null, amount, meal: 0, new_meal: 0, new_currency: currency, new_amount: r2(amount * (1 + rate)), rate, asgari: !!extra.asgari, net: amount, cost_usd, cost27_usd,
    });
    const person = (name: string, unit: string, start: string, kidem: string, years: number, lines: ReturnType<typeof ln>[], rate: number, reasons: string[], extra: Partial<{ c_level: boolean; bonus: number; flags: string[]; prim: number; r26: number }> = {}) => ({
      person: name, unit, c_level: !!extra.c_level, start_date: start, kidem, kidem_years: years, kidem_bonus: extra.bonus ?? 0,
      companies: [...new Set(lines.map((l) => l.company_id))], lines, rate,
      cost_usd: r2(lines.reduce((s, l) => s + l.cost_usd, 0)), cost27_usd: r2(lines.reduce((s, l) => s + l.cost27_usd, 0)), value_usd: r2(lines.reduce((s, l) => s + l.cost_usd, 0) * 0.8),
      reasons, flags: extra.flags, plan: { pct: null, adj: 0, note: "" }, germany: lines.every((l) => l.company_id === "gmbh"),
      prim_2026_usd: extra.prim ?? null, raise_2026: extra.r26 === undefined ? null : { old: 50_000, new: 50_000 * (1 + extra.r26), rate: extra.r26 },
      prim_policy: extra.c_level ? ("yil_sonu" as const) : ["Satış", "Mentor"].includes(unit) ? ("kpi" as const) : ("maas" as const),
      prim_fold: !extra.c_level && extra.prim && !["Satış", "Mentor"].includes(unit) ? { prim_usd: extra.prim, share: 0.12, rule: rate, extra: rate - 0.12, floored: false } : null,
      converted: false,
      market: extra.c_level ? null : { country: lines.every((l) => l.company_id === "gmbh") ? ("de" as const) : ("tr" as const), currency: "TRY", median: 60_000, own: 60_000, ratio: 1, label: "denk" as const, title: "Örnek ünvan", src: "örnek" },
    });
    const people = [
      person("Örnek Kurucu", "C-Level", "2022-04-07", "4 yıl 7 ay", 4, [ln(1, "tr", "bordro", "TRY", 28075.5, 0.3, 992, 1161, { asgari: true }), ln(2, "llc", "sozlesme", "USD", 4184, 0.062, 4184, 4443)], 0.089, ["Dövizle ödeniyor: TL karşılığı TÜFE kadar büyür → %8,9", "Asgari ücrete bağlı kısım yasal artışla (%30)"], { c_level: true, prim: 524, r26: 0.45 }),
      person("Örnek Mentor", "Mentor", "2024-08-05", "2 yıl 3 ay", 2, [ln(3, "llc", "sozlesme", "TRY", 84000, 0.31, 1659, 1956)], 0.31, ["Türkiye tabanı %30 (TÜFE)", "Kıdem 2 yıl: +1 puan"], { bonus: 0.01, prim: 294, r26: 0.65 }),
      person("Örnek Yeni Mentor", "Mentor", "2025-07-25", "1 yıl 3 ay", 1, [ln(4, "llc", "sozlesme", "TRY", 84000, 0.3, 1659, 1941)], 0.3, ["Türkiye tabanı %30 (TÜFE)"], { prim: 280, r26: 0.56 }),
      person("Örnek Destek", "Support", "2022-04-10", "4 yıl 7 ay", 4, [ln(5, "gmbh", "bordro", "EUR", 4100, 0.07, 5535, 5923, { basis: "brut" })], 0.07, ["Almanya tabanı %4", "Kıdem 4 yıl: +3 puan"], { bonus: 0.03, prim: 362, r26: 0.4 }),
      person("Örnek Yazılımcı", "Yazılım", "2025-02-03", "1 yıl 9 ay", 1, [ln(6, "tr", "bordro", "TRY", 102740, 0.3, 3996, 4675)], 0.3, ["Türkiye tabanı %30 (TÜFE)"], { prim: 280, r26: 0.23, flags: ["Daha kıdemsiz Örnek (1 yıl 4 ay) %29 daha fazla alıyor"] }),
      person("Örnek Satış", "Satış", "2026-07-09", "4 ay", 0, [ln(7, "llc", "sozlesme", "TRY", 48000, 0.15, 948, 981)], 0.15, ["Türkiye tabanı %30 (TÜFE)", "07.2026'de girdi: taban 6/12 oranında"], { prim: 185 }),
    ];
    const q = (quarter: string, kar: number, havuz: number, satis: number, donation: number) => ({ quarter, months: 3, kar_usd: kar, havuz_prim_usd: havuz, satis_prim_usd: satis, prim_usd: havuz + satis, donation_usd: donation });
    const quarters = [q("Q3 2025", 111_547, 13_386, 0, 5_577), q("Q4 2025", 249_502, 29_940, 0, 14_970), q("Q1 2026", 208_804, 24_096, 832, 12_528), q("Q2 2026", 269_571, 31_318, 3_017, 16_174), q("Q3 2026", 339_073, 39_152, 3_760, 16_153)];
    const total = (k: "cost_usd" | "cost27_usd") => r2(people.reduce((s, p) => s + p[k], 0));
    const coRow = (company_id: "llc" | "gmbh" | "tr") => {
      const ls = people.flatMap((p) => p.lines).filter((l) => l.company_id === company_id);
      const members = people.filter((p) => p.companies.includes(company_id));
      return { company_id, headcount: members.length, staff: members.filter((p) => !p.c_level).length, cost_usd: r2(ls.reduce((s, l) => s + l.cost_usd, 0)), cost27_usd: r2(ls.reduce((s, l) => s + l.cost27_usd, 0)), rate_local: 0.25, median_rate: 0.3 };
    };
    return {
      year: 2027, today: TODAY, fx_date: TODAY, missing_fx: [],
      params: { tr: 0.3, de: 0.04, asgari: null, c_level_usd: null, kidem_step: 0.01, kidem_cap: 3, kur_artis: null, kpi_units: ["Satış", "Mentor"], prim_floor: true, llc_usd: true, bagkur_end: true }, plan_people: {},
      derived: { kur_artis: 0.193, kur_artis_observed: 0.193, usdtry_now: 50.63, usdtry_27: 56.26, asgari: 0.3, fx_rule: 0.0894, asgari_net_27: 36498.15, usd_index_raise: 0.1695 },
      people, companies: (["llc", "gmbh", "tr"] as const).map(coRow),
      totals: { cost26_avg_usd: r2(total("cost_usd") * 1.05), cost26_by_company: {}, cost_usd: total("cost_usd"), cost27_usd: total("cost27_usd"), headcount: people.length, staff_rate_median: 0.3, staff_rate_local: 0.2, kidem_cost27_usd: 210 },
      history: {
        months: [], quarters, q4_2025: quarters[1], prim_2026_usd: 102_174, prim_2026_months: 9, donation_2026_usd: 44_856, kar_2026_usd: 817_448,
        raise_2026_median: 0.54, raise_2026_count: 24, raise_2026_weighted: 0.42,
      },
    };
  }

  if (path === "/api/finance/decisions") {
    const visible = DECISIONS.filter((d) => !d.company_id || ids.includes(d.company_id)).map((d) => ({
      ...d,
      overdue: ["acik", "aksiyon", "devam"].includes(d.status) && !!d.due_date && d.due_date < TODAY,
    }));
    const active = visible.filter((d) => ["acik", "aksiyon", "devam"].includes(d.status));
    const rank = { yuksek: 0, orta: 1, dusuk: 2 };
    visible.sort((a, b) => Number(!active.includes(a)) - Number(!active.includes(b)) || rank[a.priority] - rank[b.priority] || (a.due_date ?? "9").localeCompare(b.due_date ?? "9"));
    return {
      decisions: visible,
      stats: {
        open: active.length,
        action: visible.filter((d) => d.status === "aksiyon").length,
        overdue: visible.filter((d) => d.overdue).length,
        impact_usd: active.reduce((s, d) => s + (d.impact_usd ?? 0), 0),
      },
    };
  }

  if (path === "/api/finance/alerts") {
    const alert = (id: number, kind: string, status: string, due: boolean, days: number, account: string, counterparty: string, amount: number, currency: string, reason: string, company_id = "llc") => ({
      id, kind, status, due, reason, account, counterparty, amount, currency, company_id, tx_id: id,
      booked_at: addDays(TODAY, -days), description: counterparty, category_id: null, created_at: `${TODAY}T09:00:00Z`,
      decided_at: status === "acik" ? null : `${addDays(TODAY, -1)}T09:00:00Z`, remind_at: status === "riskli" ? `${addDays(TODAY, due ? -1 : 6)}T09:00:00Z` : null,
    });
    const alerts = [
      alert(1, "uretici", "acik", true, 10, "Wise USD", "Örnek Üretici LLC", -12_000, "USD", "Bankadan çıktı, Rexven'de üretici cüzdanından düşülmedi"),
      alert(2, "olagandisi", "acik", true, 3, "Wise USD", "Yeni Danışmanlık B.V.", -2_500, "USD", "Yeni alıcıya ilk ödeme (2.500 $)"),
      alert(3, "abonelik", "riskli", true, 7, "Mercury IO kart", "Yeni SaaS", -12, "USD", "İlk kez çekilen abonelik / kart ödemesi"),
      alert(4, "olagandisi", "riskli", false, 2, "KuveytTürk Ana Hesap", "Örnek Tedarikçi", -120_000, "TRY", "Alıcının normalinin 4.0 katı (ortanca 750 $)", "tr"),
      alert(5, "olagandisi", "guven", false, 9, "Wise USD", "Büyük Ödeme Inc", -40_000, "USD", "Tek seferde büyük çıkış (40.000 $)"),
    ];
    const waiting = [
      { tx_id: 90, booked_at: addDays(TODAY, -1), amount: -8_000, currency: "USD", counterparty: "Örnek Üretici LLC", description: "Örnek Üretici LLC", company_id: "llc", account: "Wise USD", check_on: addDays(TODAY, 2) },
    ];
    return {
      alerts: alerts.filter((a) => ids.includes(a.company_id as CompanyId)),
      remind_days: [1, 3, 7, 14, 30],
      checked_at: `${TODAY}T06:30:00Z`,
      rexven_scanned_until: addDays(TODAY, -1),
      waiting: waiting.filter((w) => ids.includes(w.company_id as CompanyId)),
    };
  }
  return undefined;
}

// Yazma uçları gövdeyi alamaz (vite ara katmanı); örnek olarak birkaç durumu değiştirir.
function mockWrite(method: string, path: string): unknown {
  if (path === "/api/finance/sync") {
    return {
      seconds: 6.4,
      fx: { ok: true, rows: 3 },
      accounts: ACCOUNTS.filter((a) => a.provider !== "csv" && a.provider !== "manual").map((a) => ({
        account_id: a.id, name: a.name, ok: !a.sync_error, inserted: a.sync_error ? undefined : 3, error: a.sync_error ?? undefined,
      })),
    };
  }
  if (path.endsWith("/statement/preview")) {
    return {
      currency: "TRY",
      header: ["Tarih", "Açıklama", "Etiket", "Tutar", "Bakiye", "Dekont No"],
      header_index: 4,
      mapping: { date: 0, description: 1, amount: 3, debit: null, credit: null, balance: 4 },
      count: 42,
      skipped: 1,
      duplicates: 30,
      date_from: addDays(TODAY, -14),
      date_to: TODAY,
      last_balance: 2_940_000,
      sample: [
        { booked_at: TODAY, description: "Trendyol hakediş", amount: 84_210.5, balance: 2_940_000 },
        { booked_at: TODAY, description: "Aras Kargo", amount: -12_480, balance: 2_855_789.5 },
        { booked_at: addDays(TODAY, -1), description: "SWIFT GELEN REXVEN LLC", amount: 1_225_000, balance: 2_868_269.5 },
      ],
    };
  }
  if (path.endsWith("/statement/import")) return { inserted: 12, duplicates: 30, skipped: 1, balance: 2_940_000 };
  if (path === "/api/finance/rules") return { id: 9, applied: 12 };
  if (path.startsWith("/api/finance/wallets") || path.startsWith("/api/finance/tax-settings")) return { id: 1 };
  if (path.startsWith("/api/finance/rules/")) return { id: 9, reverted: 6, reapplied: 0 };
  if (path.startsWith("/api/finance/transactions/")) return { id: 1, similar: 4 };
  if (path.startsWith("/api/finance/alerts/")) return { id: 1 };
  if (method === "DELETE") return { id: 1 };
  if (path.endsWith("/lock")) {
    const s = SNAPSHOTS.find((x) => String(x.id) === path.split("/")[4]);
    if (s) {
      s.locked = true;
      s.locked_at = new Date().toISOString();
    }
    return { locked: true };
  }
  return { id: 1 };
}
