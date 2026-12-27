// /api/finance/* yanıtları (pusula/finance/views.py ile birebir).

export type CompanyId = "llc" | "gmbh" | "tr";
export type Scope = "all" | CompanyId;

export interface FxMeta {
  fx_date: string | null;
  fx: Record<string, number>;
  missing_fx: string[];
}

export interface Company {
  id: CompanyId;
  name: string;
  country: string;
  base_currency: string;
  match_patterns: string[];
  sort: number;
}

export interface Category {
  id: string;
  name: string;
  kind: "in" | "out" | "transfer";
  sort: number;
}

export interface Meta extends FxMeta {
  companies: Company[];
  categories: Category[];
}

export type Provider =
  | "mercury"
  | "wise"
  | "stripe"
  | "revolut"
  | "kuveytturk"
  | "garanti"
  | "rexven"
  | "kontoflux"
  | "csv"
  | "manual";
export type AccountType =
  "bank" | "fintech" | "payment" | "card" | "shipping" | "other";

export interface Account {
  id: number;
  /** Sağ tık notu: bakiyenin kaynağı ve zamanı */
  kaynak?: string;
  company_id: CompanyId;
  name: string;
  institution: string;
  type: AccountType;
  currency: string;
  provider: Provider;
  provider_account_id: string | null;
  credential_key: string | null;
  balance: number;
  balance_usd: number;
  balance_at: string | null;
  last_synced_at: string | null;
  sync_error: string | null;
  sync_warning: string | null;
  active: boolean;
  sort: number;
  // Ekstresi Drive klasöründen otomatik okunan hesap (Garanti, VakıfBank, KuveytTürk kart)
  drive?: { folder: string; last_file_at: string | null } | null;
}

export interface AccountsPayload extends FxMeta {
  accounts: Account[];
}

export interface WeekClose {
  week: string;
  close: number;
}

export interface Overview extends FxMeta {
  as_of: string;
  cash_usd: number;
  start_cash_usd: number;
  change_usd: number;
  net_flow_usd: number;
  companies: {
    id: CompanyId;
    name: string;
    currency: string;
    cash_usd: number;
    cash_local: number | null;
    accounts: number;
  }[];
  history: ({ day: string; total: number } & Partial<
    Record<CompanyId, number>
  >)[];
  projection: WeekClose[];
  lowest: WeekClose | null;
  alerts: {
    cash_gap: WeekClose | null;
    overdue: { count: number; usd: number };
    sync_errors: { id: number; name: string; error: string }[];
    stale: { id: number | null; name: string; as_of: string | null }[];
    warnings: { id: number; name: string; warning: string }[];
  };
  open_actions: number;
}

export interface Tx {
  id: number;
  account_id: number;
  account: string;
  company_id: CompanyId;
  booked_at: string;
  amount: number;
  currency: string;
  amount_usd: number;
  description: string;
  counterparty: string | null;
  category_id: string | null;
  counterparty_company_id: CompanyId | null;
  source: "api" | "csv" | "manual";
  edited: boolean;
}

export interface Flows extends FxMeta {
  months: { month: string; in: number; out: number; net: number }[];
  categories: {
    id: string | null;
    name: string;
    in: number;
    out: number;
    count: number;
  }[];
  totals: { in: number; out: number; net: number };
  transactions: Tx[];
  total: number;
}

export interface PlannedItem {
  id: number;
  company_id: CompanyId;
  direction: "in" | "out";
  title: string;
  counterparty: string | null;
  amount: number;
  currency: string;
  due_date: string;
  recurrence: "none" | "weekly" | "monthly";
  recur_until: string | null;
  probability: number;
  status: "open" | "done" | "cancelled";
  category_id: string | null;
  notes: string | null;
  amount_usd: number;
  overdue: boolean;
}

export interface ProjWeek {
  week: string;
  in: number;
  out: number;
  close: number;
  items: {
    item_id: number | null;
    title: string;
    company_id: CompanyId;
    day: string;
    usd: number;
    overdue: boolean;
  }[];
}

export interface Projection extends FxMeta {
  start_cash_usd: number;
  weeks: ProjWeek[];
  lowest: WeekClose | null;
  first_below: WeekClose | null;
  floor: number;
  weighted: boolean;
  items: PlannedItem[];
}

export type SectionKey =
  | "current_assets"
  | "noncurrent_assets"
  | "current_liabilities"
  | "longterm_liabilities"
  | "equity";

export interface SnapshotLine {
  id: number;
  /** Sağ tık notu: satırın kaynağı */
  kaynak?: string;
  snapshot_id: number;
  side: "asset" | "liability";
  section: SectionKey;
  group_name: string;
  label: string;
  amount: number;
  currency: string;
  origin:
    | "account"
    | "planned"
    | "intercompany"
    | "wallet"
    | "receivable"
    | "tax"
    | "loan"
    | "payroll"
    | "manual";
  sort: number;
}

export interface Sheet {
  assets_usd: number;
  debts_usd: number;
  equity_usd: number;
  equity_entered_usd: number;
  computed_equity_usd: number;
  has_equity: boolean;
  liabilities_and_equity_usd: number;
  difference_usd: number;
  balanced: boolean;
  eliminated_receivables_usd: number;
  eliminated_payables_usd: number;
  elimination_gap_usd: number;
  sections: {
    key: SectionKey;
    title: string;
    side: "asset" | "liability";
    usd: number;
    groups: { name: string; usd: number }[];
  }[];
  ratios: {
    current: number | null;
    acid_test: number | null;
    cash: number | null;
    working_capital_usd: number;
    debt_to_equity: number | null;
    equity_ratio: number | null;
  };
  missing_fx: string[];
}

export interface SheetBrief {
  week: string;
  assets_usd: number;
  debts_usd: number;
  equity_usd: number;
}

export interface SnapshotCard {
  id: number;
  company_id: CompanyId;
  week_date: string;
  locked: boolean;
  locked_at: string | null;
  notes: string;
  fx: Record<string, number>;
  sheet: Sheet;
  previous: SheetBrief | null;
  lines: SnapshotLine[];
}

export interface Snapshots {
  weeks: string[];
  week: string | null;
  snapshots: SnapshotCard[];
  consolidated: Sheet | null;
  previous_consolidated: SheetBrief | null;
  totals: { assets_usd: number; debts_usd: number; equity_usd: number };
  missing_fx: string[];
  catalog: {
    key: SectionKey;
    title: string;
    side: "asset" | "liability";
    groups: string[];
  }[];
  // Yalnız anlık bilançoda (kaydedilmez)
  live?: boolean;
  as_of?: string;
  stale_accounts?: { name: string; balance_at: string | null }[];
  // Yalnız dönem sonu bilançosunda (ay / çeyrek / yıl; kaydedilmez)
  period?: "ay" | "ceyrek" | "yil";
  end?: string;
  ongoing?: boolean;
  previous_end?: string;
  ends?: string[];
  gaps?: string[];
}

/** Fazla nakit: nakit − KV borç − `months` aylık sabit gider yedeği. */
export interface Reserve {
  months: number;
  cash_usd: number;
  account_debt_usd: number;
  net_cash_usd: number;
  other_debt_usd: number;
  current_debt_usd: number;
  free_usd: number;
  monthly_fixed_usd: number;
  reserve_usd: number;
  distributable_usd: number;
  months_covered: number | null;
  from: string;
  until: string;
  basis_from: string;
  basis_until: string;
  months_detail: { month: string; usd: number }[];
  payroll: {
    now_usd: number;
    planned_usd: number;
    plan_year: number;
    approved: boolean;
    applied: boolean;
    pending: boolean;
    bank_usd: number;
    bank_months: number;
    plan_diff_usd: number;
    bank_gap: number | null;
  } | null;
  fixed: { id: string; name: string; usd: number; note: string }[];
  buckets: {
    operating_usd: number;
    reserve_held_usd: number;
    reserve_gap_usd: number;
    invest_usd: number;
    risk_usd: number;
    risk_share: number;
  };
}

export interface ReserveLive {
  reserve: Reserve | null;
  as_of: string;
  stale_accounts: { name: string; balance_at: string | null }[];
}

export type DecisionStatus = "acik" | "aksiyon" | "devam" | "tamam" | "iptal";
export type Priority = "yuksek" | "orta" | "dusuk";

export interface Decision {
  id: number;
  company_id: CompanyId | null;
  title: string;
  description: string;
  owner: string | null;
  status: DecisionStatus;
  priority: Priority;
  due_date: string | null;
  impact_usd: number | null;
  meeting_date: string | null;
  created_at: string | null;
  updated_at: string | null;
  overdue: boolean;
}

export interface Decisions {
  decisions: Decision[];
  stats: { open: number; action: number; overdue: number; impact_usd: number };
}

export interface StatementMapping {
  date: number;
  description: number | null;
  amount: number | null;
  debit: number | null;
  credit: number | null;
  balance: number | null;
}

export interface StatementPreview {
  currency: string;
  header: string[];
  header_index: number;
  mapping: StatementMapping | null;
  count: number;
  skipped: number;
  duplicates: number;
  date_from: string | null;
  date_to: string | null;
  last_balance: number | null;
  sample: {
    booked_at: string;
    description: string;
    amount: number;
    balance: number | null;
  }[];
}

export interface SyncReport {
  skipped?: string;
  seconds?: number;
  fx?: { ok: boolean; rows?: number; error?: string };
  accounts?: {
    account_id: number;
    name: string;
    ok: boolean;
    inserted?: number;
    warning?: string;
    error?: string;
    skipped?: string;
  }[];
}

export interface CategoryRule {
  id: number;
  company_id: CompanyId | null;
  direction: "in" | "out" | "any";
  match_type: "exact" | "contains";
  pattern: string;
  category_id: string;
  source: "system" | "user";
  label: string | null;
  matched: number;
}

export interface UncategorizedRow {
  company_id: CompanyId;
  direction: "in" | "out";
  pattern: string;
  label: string;
  count: number;
  usd: number;
  first: string;
  last: string;
  /** En yeni 50 hareket */
  txs: {
    id: number;
    account: string;
    booked_at: string;
    amount: number;
    currency: string;
    amount_usd: number;
    description: string;
  }[];
}

export interface Uncategorized {
  items: UncategorizedRow[];
  total: number;
  missing_fx: string[];
}

// --- LLC cüzdan ve vergi (/api/finance/tax) ---

export type WalletKind = "seller" | "producer";

export interface Wallet {
  id: number;
  company_id: CompanyId;
  kind: WalletKind;
  name: string;
  balance: number;
  balance_usd: number;
  currency: string;
  as_of: string;
  notes: string | null;
  active: boolean;
  sort: number;
  source: "manual" | "rexven"; // rexven: platformdan günlük otomatik toplam
  updated_at: string | null;
  current: boolean; // bugünkü hesapta kullanılan (adına göre en son giriş)
  year_start: boolean; // 1 Ocak hesabında kullanılan
}

export type TaxStructure = "none" | "partnership" | "ccorp";

export interface TaxSettings {
  year_start_net_assets: number | null;
  distributions: number;
  contributions: number;
  structure: TaxStructure;
  dividend_ratio: number;
  fdii_share: number | null;
  partners: { name: string; share: number }[];
  updated_at: string | null;
}

export interface TaxScenario {
  key: "none" | "partnership" | "ccorp" | "ccorp_fdii" | "ccorp_dividend";
  title: string;
  note: string;
  tax_usd: number;
  tax_ytd_usd: number | null;
  rate: number | null;
  current: boolean;
  partners: {
    name: string;
    share: number;
    income_usd: number;
    tax_usd: number;
  }[];
}

export interface TaxAdvice {
  tone: "oneri" | "dikkat" | "bilgi";
  title: string;
  text: string;
}

export interface TaxPayload extends FxMeta {
  company_id: CompanyId;
  as_of: string;
  year: number;
  start: string;
  end: string;
  base: {
    cash_usd: number;
    seller_usd: number;
    producer_usd: number;
    loans_usd: number;
    affiliate_usd: number;
    net_assets_usd: number;
  };
  year_start: {
    source: "manual" | "auto";
    net_usd: number;
    history_from: string | null;
    cash_usd: number | null;
    seller_usd: number | null;
    producer_usd: number | null;
    prior_tax_usd: number | null;
  } | null;
  profit: {
    ytd_usd: number;
    projected_usd: number;
    elapsed_days: number;
  } | null;
  payments: {
    since: string;
    partners_usd: number;
    contractors_usd: number;
    irs_usd: number;
  };
  advice: TaxAdvice[];
  settings: TaxSettings;
  foreign_share: number;
  foreign_share_estimate: number | null;
  accounts: {
    id: number;
    name: string;
    currency: string;
    balance: number;
    balance_usd: number;
    balance_at: string | null;
  }[];
  wallets: Wallet[];
  scenarios: TaxScenario[];
  deposits: {
    usd: number;
    count: number;
    refunds_usd: number;
    without_ref: number;
    customers: number;
    channels: {
      account_id: number;
      name: string;
      usd: number;
      count: number;
    }[];
    top: {
      ref: string;
      name: string;
      usd: number;
      count: number;
      last: string | null;
    }[];
  };
}

// --- düzenli ödemeler (/api/finance/recurring) ---

export interface RecurringItem {
  key: string;
  label: string;
  category_id: string | null;
  company_id: CompanyId | null;
  planned: boolean;
  accounts: string[];
  count: number;
  months: number;
  cadence: string;
  total_usd: number;
  median_usd: number;
  last_usd: number;
  monthly_usd: number;
  yearly_usd: number;
  first: string;
  last: string;
  next_due: string | null;
  rising: boolean;
  stopped: boolean;
}

export interface RecurringPayload extends FxMeta {
  start: string;
  end: string;
  monthly_usd: number;
  groups: { id: string; name: string; monthly_usd: number; count: number }[];
  items: RecurringItem[];
}

// --- personel maliyeti (/api/finance/payroll) ---

export type PayKind = "bordro" | "sozlesme";
export type PayBasis = "net" | "brut";

export interface PayrollLine {
  id: number;
  person: string;
  unit: string;
  c_level: boolean;
  start_date: string | null;
  company_id: CompanyId;
  kind: PayKind;
  currency: string;
  amount: number;
  basis: PayBasis;
  meal: number;
  label: string | null;
  active: boolean;
  notes: string | null;
  sort: number;
  // aylık, satırın para biriminde
  net: number;
  brut: number;
  employee: number;
  employer: number;
  benefits: number;
  severance: number;
  total: number;
  total_usd: number;
}

interface PayrollParts {
  net_usd: number;
  employee_usd: number;
  employer_usd: number;
  benefits_usd: number;
  severance_usd: number;
  total_usd: number;
}

export interface PayrollPerson extends PayrollParts {
  person: string;
  unit: string;
  c_level: boolean;
  start_date: string | null;
  lines: PayrollLine[];
}

export interface PayrollPayload extends FxMeta {
  people: PayrollPerson[];
  companies: (PayrollParts & { company_id: CompanyId; headcount: number })[];
  totals: PayrollParts;
  headcount: number;
  staff_headcount: number;
  per_head_monthly_usd: number | null;
  burden_ratio: number | null;
  inactive: Omit<
    PayrollLine,
    | "net"
    | "brut"
    | "employee"
    | "employer"
    | "benefits"
    | "severance"
    | "total"
    | "total_usd"
  >[];
  params: {
    tr_sgk_isveren: number;
    tr_kidem_tavan: number;
    tr_asgari_brut: number;
    de_umlagen: number;
  };
}

// --- maaş ve prim pusulası (/api/finance/compass) ---

export interface CompassParams {
  tr: number;
  de: number;
  asgari: number | null;
  c_level_usd: number | null;
  kur_artis: number | null;
  kpi_units: string[];
  /** piyasa ortalamasının bu katı ve üstü kuralın high_share kadarını alır */
  high_ratio: number;
  high_share: number;
  /** prim 2027'de maaşa katılınca zammın parçası sayılır */
  prim_in_raise: boolean;
  llc_usd: boolean;
  bagkur_end: boolean;
}

export interface CompassPersonPlan {
  pct: number | null;
  adj: number;
  /** 2027 aylık tutar (listedeki para biriminde); pct bundan türetilir */
  amount?: number | null;
  /** tutar net mi brüt mü (brüt: bordroda vergi öncesi, multinet hariç) */
  basis?: "net" | "brut";
  /** 2026 primi maaşa eklensin mi; null → birim kuralı */
  fold?: boolean | null;
  /** TL maaşı 2027'de LLC'den dolarla ödensin */
  llc?: boolean;
  note: string;
}

export interface CompassLine {
  id: number;
  company_id: CompanyId;
  kind: PayKind;
  currency: string;
  basis: PayBasis;
  label: string | null;
  amount: number;
  /** multinet (TL), 2027'de TÜFE ile */
  meal: number;
  new_meal: number;
  /** 2027 ödeme para birimi (LLC'den TL alan USD'ye bağlanır) */
  new_currency: string;
  new_amount: number;
  rate: number;
  asgari: boolean;
  net: number;
  /** GmbH: brüt (bugün / 2027) */
  brut?: number | null;
  new_brut?: number | null;
  /** her satırın brütü (sözleşmede tutarın kendisi): bugün / 2027 */
  gross: number;
  new_gross: number;
  cost_usd: number;
  cost27_usd: number;
}

export interface CompassPerson {
  person: string;
  unit: string;
  c_level: boolean;
  start_date: string | null;
  kidem: string;
  kidem_years: number;
  companies: CompanyId[];
  lines: CompassLine[];
  rate: number;
  /** Türkiye'de yaşayan: eline geçenin TL karşılığı, 2026 ortalamasından 2027 ortalamasına */
  rate_tl?: number | null;
  /** C-Level: kural önerisi yok, zam elle girilir */
  open?: boolean;
  /** son 12 ay ortalama aylık prim (USD) */
  prim_12m_usd?: number | null;
  cost_usd: number;
  cost27_usd: number;
  value_usd: number;
  reasons: string[];
  flags?: string[];
  plan: CompassPersonPlan;
  /** listenin 2027 sütunu: tek para biriminde değilse null */
  pay27: { currency: string; amount: number } | null;
  /** 2027 brüt (multinet hariç): tek para biriminde değilse null */
  gross27: { currency: string; amount: number } | null;
  /** listenin sütunları: bugün net + prim → taban × kural × ek */
  table: {
    now_currency: string;
    now_net: number;
    prim: number;
    currency: string;
    /** taban ve kuralın ölçüldüğü para: dolara bağlananda TRY */
    base_currency: string;
    base: number;
    folded: boolean;
    rule: number;
    adj: number;
    decision: boolean;
    net: number;
    /** dolara bağlananda 2027 tutarının TL karşılığı (2027 ortası kur) */
    net_tl: number | null;
    /** toplam zam: 2027 tutarı / bugünkü tutar (taban × kural × ek ile aynı) */
    total: number | null;
  } | null;
  /** prim maaşa eklenebilir mi, birim kuralında ekleniyor mu, ekleme 2027 maaşını ne kadar değiştirir */
  fold_can: boolean;
  fold_default: boolean;
  fold_delta: number | null;
  /** LLC'ye geçiş seçilebilir mi; öbür seçeneğin 2027 maaşı ve maliyeti */
  llc_can: boolean;
  llc_alt: {
    pay27: { currency: string; amount: number } | null;
    pay27_tl: number | null;
    cost27_usd: number;
  } | null;
  /** Pusula önerisi: tek cümlelik karar ve rakamlı gerekçe */
  advice: {
    headline: string;
    items: { tone: "good" | "warn" | "info"; text: string }[];
  } | null;
  /** şu an ayrılsa yaklaşık kıdem tazminatı (AŞ bordrosu) */
  severance: {
    years: number;
    gross: number;
    capped: number;
    cap: number;
    amount: number;
    net: number;
  } | null;
  germany: boolean;
  prim_2026_usd: number | null;
  raise_2026: { old: number; new: number; rate: number } | null;
  /** kpi: satış/mentor KPI primi · maas: 2026 primi maaşa katılır · yil_sonu: C-Level */
  prim_policy: "kpi" | "maas" | "yil_sonu";
  prim_fold: CompassPrimFold | null;
  converted: boolean;
  market: CompassMarket | null;
  /** AŞ asgari + döviz: sözleşmeli USD paketi (2027'de tamamı LLC'den, AŞ bordrosu kapanır) */
  package?: { usd_now: number; usd_27: number } | null;
}

export interface CompassPrimFold {
  prim_usd: number;
  /** primin bugünkü maaşa oranı */
  share: number;
  /** kuralın önerdiği artış (ödeme para biriminde) */
  rule: number;
}

export interface CompassMarket {
  country: "tr" | "de";
  currency: string;
  median: number;
  own: number;
  ratio: number;
  label: "düşük" | "denk" | "yüksek" | "çok yüksek";
  /** Piyasada denk düşen ünvan */
  title: string;
  src: string;
}

export interface KpiSalesMonth {
  person: string;
  month: string;
  /** Premium / Plus adedi */
  counted: number;
  /** o ay kazanılan tüm satışların cirosu, TL */
  ciro: number;
  rule_rate: number;
  rule: number;
  paid: number | null;
  diff: number | null;
  new_rate: number;
  new: number;
}

export interface KpiSalesPerson {
  person: string;
  months: number;
  counted_avg: number;
  counted_max: number;
  ciro_avg: number;
  rule_avg: number;
  new_avg: number;
  paid_months: number;
  paid_diff: number;
  salary: number | null;
  rule_share: number | null;
  new_share: number | null;
}

export interface KpiPayload {
  sales: {
    since: string;
    until: string;
    months: KpiSalesMonth[];
    people: KpiSalesPerson[];
    rule_tiers: { from: number; rate: number }[];
    new_tiers: { from: number; rate: number }[];
    totals: {
      counted_median: number | null;
      counted_max: number | null;
      top_tier_months: number;
      rule_total: number;
      new_total: number;
      new_change: number | null;
      paid_total: number;
      paid_rule_total: number;
      paid_months: number;
      unpaid_months: number;
    };
  };
  mentor: {
    kpis: {
      key: string;
      name: string;
      weight: number;
      measure: string;
      target: string;
      source: string;
    }[];
    /** Zoho Stores: mağazanın mentoru (Store Growth Owner) başına */
    mentors: {
      person: string;
      /** fin_payroll'da Mentor biriminde mi */
      mentor: boolean;
      stores: number;
      paid: number | null;
      ordered: number | null;
      orders_median: number;
      meet: number;
      grew_30d: number | null;
    }[];
    stores_total: number;
    target_share: number;
    cap_share: number;
  };
}

export interface CompassQuarter {
  quarter: string;
  months: number;
  kar_usd: number;
  havuz_prim_usd: number;
  satis_prim_usd: number;
  prim_usd: number;
  donation_usd: number;
}

export interface CompassPayload {
  year: number;
  today: string;
  /** Plan onayı: fazla nakit yedeği plan yılının aylarını onaylı maliyetle hesaplar */
  approval: { at: string; by: string | null; changed: boolean } | null;
  fx_date: string | null;
  missing_fx: string[];
  params: CompassParams;
  plan_people: Record<string, CompassPersonPlan>;
  derived: {
    kur_artis: number;
    kur_artis_observed: number | null;
    usdtry_now: number | null;
    usdtry_27: number | null;
    asgari: number;
    fx_rule: number;
    usd_index_raise: number | null;
    asgari_net_27: number;
  };
  people: CompassPerson[];
  kpi?: KpiPayload;
  companies: {
    company_id: CompanyId;
    headcount: number;
    staff: number;
    cost_usd: number;
    cost27_usd: number;
    rate_local: number;
    median_rate: number | null;
  }[];
  totals: {
    /** 2026 aylık ortalama işveren maliyeti, her ay o ayın kuruyla */
    cost26_avg_usd: number;
    cost26_by_company: Partial<Record<CompanyId, number>>;
    cost_usd: number;
    cost27_usd: number;
    headcount: number;
    staff_rate_median: number | null;
    staff_rate_local: number | null;
  };
  history: {
    months: (Omit<CompassQuarter, "quarter" | "months"> & {
      month: string;
      quarter: string;
    })[];
    quarters: CompassQuarter[];
    q4_2025: CompassQuarter | null;
    prim_2026_usd: number;
    prim_2026_months: number;
    donation_2026_usd: number;
    kar_2026_usd: number;
    raise_2026_median: number | null;
    raise_2026_count: number;
    raise_2026_weighted: number | null;
  };
}

export type AlertKind = "uretici" | "abonelik" | "olagandisi";
export type AlertStatus = "acik" | "guven" | "riskli" | "kapandi";

export interface FinAlert {
  id: number;
  kind: AlertKind;
  reason: string;
  status: AlertStatus;
  due: boolean;
  remind_at: string | null;
  decided_at: string | null;
  created_at: string;
  tx_id: number;
  booked_at: string;
  amount: number;
  currency: string;
  counterparty: string | null;
  description: string;
  company_id: CompanyId;
  category_id: string | null;
  account: string;
}

export interface WaitingPayment {
  tx_id: number;
  booked_at: string;
  amount: number;
  currency: string;
  counterparty: string | null;
  description: string;
  company_id: CompanyId;
  account: string;
  check_on: string;
}

export interface Alerts {
  alerts: FinAlert[];
  remind_days: number[];
  checked_at: string | null;
  rexven_scanned_until: string | null;
  waiting: WaitingPayment[];
}

// --- platform kârlılığı ------------------------------------------------------------------

export type PlatformId = "etsy" | "amazon" | "trendyol" | "manuel" | "diger";

export const PLATFORM_KEYS = [
  "urun_satis",
  "urun_maliyet",
  "tasarim_satis",
  "tasarim_maliyet",
  "hediye_satis",
  "hediye_maliyet",
  "kargo_gelir",
  "magaza_urun_maliyet",
  "magaza_tasarim_maliyet",
  "magaza_hediye_maliyet",
  "magaza_kargo_gelir",
  "duzeltme",
] as const;
export type PlatformKey = (typeof PLATFORM_KEYS)[number];

export type PlatformMonth = {
  platform: PlatformId;
  month: string;
  currency: string;
  kargo_maliyet_usd: number;
  magaza_kargo_maliyet_usd?: number;
} & Record<PlatformKey, number> &
  Record<`${PlatformKey}_usd`, number>;

export interface PlatformSupplier {
  platform: PlatformId;
  kanal: "girisimci" | "magaza";
  currency: string;
  supplier_id: number;
  name: string;
  satis: number;
  maliyet: number;
  siparis: number;
  satis_usd: number;
  maliyet_usd: number;
  /** Satıcıdan ürün bedeli alınmadan üreticiye ödenen siparişler (maliyet ve siparişin içinde) */
  yeniden: number;
  yeniden_usd: number;
  yeniden_siparis: number;
  ilk: string;
  son: string;
}

/** Girişimci (satıcı) başına Rexven'in ürün ve kargo kazancı, USD. Ürün sipariş bazlı tablodan,
 * kargo yalnız etiketi eşleşen siparişlerden (gelir ve etiket maliyeti aynı siparişler). */
export interface PlatformSeller {
  seller_id: number;
  platform: PlatformId;
  name: string;
  siparis: number;
  satis_usd: number;
  maliyet_usd: number;
  yeniden_usd: number;
  yeniden_siparis: number;
  kargo_gelir_usd: number;
  etiket_usd: number;
  etiketli: number;
}

export interface PlatformAdjustment {
  id: number;
  platform: PlatformId;
  kanal: string;
  label: string;
  start: string;
  end: string | null;
  amount: number;
  currency: string;
  monthly: boolean;
  note: string;
  in_range: number;
}

export interface PlatformScreen {
  start: string;
  end: string;
  platforms: PlatformId[];
  scanned_from: string | null;
  scanned_until: string | null;
  months: PlatformMonth[];
  suppliers: PlatformSupplier[];
  sellers: PlatformSeller[];
  adjustments: PlatformAdjustment[];
  kargo_bank_usd: number;
  kargo_gelir_all_usd: number;
  carriers: {
    name: string;
    usd: number;
    avans: number;
    borc: number;
    avans_basi: number;
    borc_basi: number;
    kullanilan: number;
    opening_day: string | null;
  }[];
  gercek?: {
    rows: {
      carrier: string;
      kaynak: string;
      from: string;
      until: string;
      etiket: number;
      firma: number;
      rexven: number;
      satici: number;
      fark: number;
      kayit_marj: number | null;
      gercek_marj: number | null;
      uyari: boolean;
    }[];
    bekleyen: { carrier: string; day: string }[];
    eksik?: { carrier: string; hesap: string[] }[];
  };
  mutabakat: {
    from: string | null;
    until: string | null;
    rows: {
      carrier: string;
      kullanilan: number;
      odenen: number;
      bakiye: number | null;
      /** firma dökümü / Rexven admin / elle kaydının notu ve günü */
      bakiye_kaynak: string | null;
      bakiye_gun: string | null;
      acilis: number;
    }[];
    manual: {
      id: number;
      carrier: string;
      kind: "odeme" | "bakiye";
      day: string;
      amount: number;
      currency: string;
      note: string;
    }[];
    bills: {
      carrier: string;
      from: string;
      until: string;
      fatura_adet: number;
      fatura: number;
      rexven_adet: number;
      rexven: number;
      fark: number;
      eksik?: string[];
      uyari: boolean;
    }[];
  };
  labels: {
    from: string | null;
    until: string | null;
    rows: {
      carrier: string;
      platform: PlatformId;
      siparis: number;
      gelir: number;
      maliyet: number;
    }[];
    no_label: { siparis: number; gelir: number } | null;
    no_wallet: { siparis: number; maliyet: number } | null;
  };
  fx_missing: string[];
}

/** Gelir tablosunun bir satırı: şirket başına tutar ve konsolide (giderler eksi). */
export interface StatementLine {
  ad: string;
  /** Sağ tık notu: satırın verisi ilk nereden geliyor */
  kaynak?: string;
  not: string;
  /** baslik: bölüm adı · satir · ara: ara toplam · son: net kâr · bilgi: FAVÖK */
  tur: "baslik" | "satir" | "ara" | "son" | "bilgi";
  seviye: number;
  /** "akis:<kategori>:<in|out>" ya da "karlilik" */
  git: string | null;
  sirket: Partial<Record<CompanyId, number>>;
  toplam: number | null;
  /** Açılır düzen: ait olduğu bölüm başlığının sırası, alt kırılımın ana satırı, alt kırılımı var mı */
  bolum: number | null;
  ust: number | null;
  alt: boolean;
  /** Bölüm başlığında kapalıyken gösterilen toplam (ara toplamla aynıysa yok) */
  ozet: { sirket: Partial<Record<CompanyId, number>>; toplam: number } | null;
}

export interface MonthlyResult {
  /** Dönemin son ayı; tek ayda dönemin kendisi */
  month: string;
  /** Dönemin ilk ayı ve ay sayısı */
  first_month?: string;
  ay_sayisi?: number;
  from: string;
  until: string;
  devam: boolean;
  aylar: string[];
  sirketler: { id: CompanyId; ad: string; ulke: string }[];
  /** Çok adımlı gelir tablosu: hasılat → brüt kâr → faaliyet kârı → net kâr */
  tablo: StatementLine[];
  hizmet: {
    satirlar: { ad: string; adet: number; tl: number; usd: number }[];
    yurtdisi: number;
    /** Hizmet satış iadesi (banka), gelirden düşülmüş */
    iade: number;
    toplam: number;
    tr_tahsilat: number;
    cuzdan: number;
    uyelik: number;
  };
  platform: {
    urun: number;
    /** Mağazaların neti (hakediş − maliyet) */
    magaza: number;
    /** Kargo marjı (kesilen − etiket) */
    kargo: number;
    /** Platformun hasılata giren tutarı: ürün marjı + mağaza satışları + kargo geliri */
    toplam: number;
    kargo_gelir: number;
    kargo_maliyet: number;
    kargo_tahmin: number;
    dokum_son: string | null;
    taranan: string | null;
  };
  affiliate: number;
  diger_gelir: number;
  /** Brüt hasılat */
  gelir: number;
  net_hasilat: number;
  /** Satışların maliyeti */
  smm: number;
  brut_kar: number;
  faaliyet_gider: number;
  tahakkuk: number;
  favok: number;
  amortisman: number;
  faaliyet_kari: number;
  finansman: number;
  vergi_oncesi: number;
  /** Konsolide etkin vergi oranı (şirket vergileri toplamı / vergi öncesi kâr) */
  vergi_orani: number;
  vergi: number;
  odenen_vergi: number;
  kategorisiz: { ad: string; usd: number }[];
  /** Gelirden net kâra düşülen her şey */
  gider: number;
  /** Net kâr */
  kar: number;
  kur_eksik: string[];
}

export interface LoanEntry {
  id: number;
  company_id: CompanyId;
  seller_id: number | null;
  name: string;
  kind: "verilen" | "odeme";
  amount: number;
  currency: string;
  day: string;
  note: string;
  source: "rexven" | "manuel";
  status: "bekliyor" | "onayli" | "red";
  decided_by: string | null;
  created_at: string;
}

/** Girişimci alacağı: Rexven cüzdanına para gelmeden borç olarak yüklenen bakiye + elle girilen. */
export interface LoanSeller {
  key: string;
  company_id: CompanyId;
  seller_id: number | null;
  name: string;
  currency: string;
  verilen: number;
  odenen: number;
  acik: number;
  acik_usd: number;
  acik_gun: number | null;
  son_odeme: string | null;
  kayitlar: LoanEntry[];
}

export interface Loans {
  /** Onaylılar: bilanço ve vergiye girenler */
  sellers: LoanSeller[];
  bekleyen: LoanSeller[];
  reddedilen: LoanSeller[];
  acik_usd: number;
  borclu: number;
  geciken: number;
  due_days: number;
}

// --- Seyir defteri -----------------------------------------------------------

export type SeyirCadence = "gunluk" | "haftalik" | "aylik";
export type SeyirStatus = "done" | "gecikti" | "bugun" | "yaklasiyor";
export type SeyirCalendar = "tr" | "us" | "tr+us";

export interface SeyirHoliday {
  date: string;
  region: "tr" | "us";
  name: string;
  half: boolean; // arife: bankalar öğlene kadar
}

export interface SeyirTask {
  id: number;
  title: string;
  note: string | null;
  cadence: SeyirCadence;
  day_from: number | null;
  day_to: number | null;
  owner: string | null;
  calendar: SeyirCalendar;
  active: boolean;
}

export interface SeyirStop {
  task_id: number;
  due: string;
  shown: string;
  until: string;
  status: SeyirStatus;
  reason: string | null; // neden öne alındı (tatil) ya da neye dikkat (arife)
  done: {
    by: string;
    name: string | null;
    at: string | null;
    note: string | null;
  } | null;
}

export interface Seyir {
  today: string;
  month: string;
  tasks: SeyirTask[];
  stops: SeyirStop[];
  todays: SeyirStop[];
  holidays: SeyirHoliday[]; // seçili ay
  upcoming: SeyirHoliday[]; // önümüzdeki iki hafta
  uncovered: number[]; // Türkiye bayram tablosunda olmayan yıllar
}

export interface SalaryMonthPerson {
  person: string;
  company_id: CompanyId;
  unit: string;
  currency: string;
  amount: number;
  amount_usd: number;
  notes: string | null;
  satis_prim: number;
  yarisma: number;
  mentor_prim: number;
  prim: number;
  prim_usd: number;
  odenecek: number;
  odenecek_usd: number;
}

export interface SalaryMonthPayload {
  month: string;
  year: number;
  errors: string[];
  people: SalaryMonthPerson[];
  sales: {
    name: string;
    sayilan: number;
    ciro: number;
    oran: number;
    iade_dusum: number;
    prim: number;
    listed: boolean;
  }[];
  mentors: {
    name: string;
    siparis: number;
    oran: number | null;
    prim: number | null;
    prim_try: number | null;
    listed: boolean;
  }[];
  totals: {
    maas_usd: number;
    prim_usd: number;
    odenecek_usd: number;
    satis_prim: number;
    yarisma: number;
    mentor_prim: number;
  };
  contest: {
    ad: string | null;
    kazanan: string | null;
    bitti: boolean | null;
    hedef: {
      orta: number;
      iyi: number;
      ekip: number;
      ekip_tahmin: number;
      bonus: number;
    } | null;
    bonus: { name: string; bonus: number; listed: boolean }[];
  } | null;
  headcount: number;
  usd_try: number | null;
  sales_tiers: { esik: number; oran: number }[];
  mentor_team: {
    siparis: number;
    hedef: number | null;
    oran: number | null;
  } | null;
  mentor_closed: boolean | null;
  mentor_data_end: string | null;
  fx_date: string | null;
  missing_fx: string[];
}
