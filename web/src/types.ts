// pusula/metrics.py finish() çıktısı ile birebir.
export interface Kpis {
  arama: number;
  giden_temas: number;
  donus: number;
  gelen: number;
  ulasilan: number;
  lead_payda: number;
  lead_pay: number;
  ulasma_orani: number | null;
  randevu: number;
  katildi: number;
  katilmadi: number;
  sonuc_girilmedi: number;
  katilim_orani: number | null;
  katilim_payda: number;
  whatsapp: number;
  sure_toplam: number;
  sure_ort: number | null;
  sure_tipik: number | null;
  call_sec: number;
  meet_dk: number;
  dolu_dk: number;
  mola_dk: number;
  kayip_dk: number;
  girilmemis_dk: number;
  toplanti_dk: number;
  muaf_dk: number;
  /** Onaylı kesinti; kayip_dk içinde. */
  kesinti_dk: number;
  /** Onaylı telafinin kapattığı kayıp; dolu_dk içinde. */
  telafi_dk: number;
  mesai_dk: number;
  doluluk: number | null;
  n_reps: number;
}

export type RepStatus =
  | "aktif"
  | "toplantida"
  | "aramada"
  | "bosta"
  | "hareketsiz"
  | "baslamadi"
  | "mesai_disi"
  | "gecmis"
  | "izinli"
  | "muaf";

export type SegmentKind = "dolu" | "toplanti" | "mola" | "kayip" | "girilmemis" | "muaf" | "kesinti" | "telafi";

export type TimeEntryKind = "mola" | "egitim" | "kesinti" | "telafi";
export type TimeEntryStatus = "bekliyor" | "onayli" | "reddedildi";

/** Temsilcinin girdiği zaman kaydı (pusula.time_entries). */
export interface TimeEntry {
  id: number;
  kind: TimeEntryKind;
  start: string;
  end: string;
  note: string | null;
  status: TimeEntryStatus;
  minutes: number;
  /** Telafinin kaybını kapattığı gün (kaydın gününden farklıysa). */
  for_day: string | null;
  /** Onaylı telafide sayılan (onay anında ölçülen) dakika. */
  credited_min: number | null;
}

/** Telafi aralığının doluluk kuralıyla ölçümü (onay anında). */
export interface MakeupMeasure {
  dolu_dk: number;
  sayilacak_dk: number;
  complete: boolean;
  data_as_of: string | null;
  arama: number;
  whatsapp: number;
  toplanti: number;
  crm: number;
}

export interface PendingTimeEntry extends TimeEntry {
  rep_id: string;
  name: string;
  day: string;
  olcum?: MakeupMeasure;
}

/** Panelden girilen muaf süre (eğitim vb.); doluluğa girmez. */
export interface Excused {
  id: number;
  start: string;
  end: string;
  reason: string | null;
}

export interface Segment {
  start: string;
  end: string;
  kind: SegmentKind;
}

export interface Gap extends Segment {
  minutes: number;
}

export interface RepCard {
  rep_id: string;
  name: string;
  today: Kpis;
  expected: Kpis;
  first_at: string | null;
  last_active_at: string | null;
  last_call_at: string | null;
  last_meeting_at: string | null;
  last_whatsapp_at: string | null;
  last_crm_at: string | null;
  idle_min: number | null;
  status: RepStatus;
  on_leave: boolean;
  excused: Excused[];
  time_entries: TimeEntry[];
  hours: HourRow[];
  timeline: Segment[];
  gaps: Gap[];
  target?: Targets;
}

/** Canlı paneldeki SatıCan satırı (/api/satican/canli). */
export interface SatiCanLive {
  durum: RepStatus;
  acik: boolean;
  arama: number;
  kisi: number;
  cevap: { baglanmadi: number; sesli_mesaj: number; sessiz: number; konustu: number; suruyor: number };
  ulasilan: number;
  ulasma_orani: number | null;
  gorusme_30: number;
  sure_ort: number | null;
  konusma_sn: number;
  sicak: number;
  saat: { hour: number; arama: number }[];
  ilk: string | null;
  son: string | null;
  sira: { ilk: number; ikinci: number; yeni_bekleyen: number };
  yeni_beklemede: boolean;
}

export interface HourRow {
  hour: number;
  done: boolean;
  today: Kpis;
  expected: Kpis;
}

export interface LivePayload {
  day: string;
  now: string;
  is_today: boolean;
  in_shift: boolean;
  data_as_of: string | null;
  crm_tracking: boolean;
  history_days: number;
  team: { today: Kpis; expected: Kpis; target?: Targets };
  hours: HourRow[];
  reps: RepCard[];
  idle_thresholds: { warn: number; alert: number };
  meetings?: Meetings;
  portfolio?: Portfolio | null;
}

export interface Me {
  email: string;
  role: "admin" | "rep";
  rep_id: string | null;
  full_name: string | null;
  // Finans operasyonu bölümünü görebilir mi (sunucu karar verir).
  finance?: boolean;
  // Görebildiği sekmeler (web/src/perms.ts anahtarları; "kullanicilar" = kullanıcı yönetimi).
  perms?: string[];
  // Yöneticinin verdiği ilk şifreyle girdi; kendi şifresini belirlemeli.
  must_change?: boolean;
  // Şifresini panelden değiştirebilir (ana yönetici hariç herkes).
  own_password?: boolean;
  // Yönetici "Ekranını gör" ile bakıyorsa yöneticinin e-postası (salt görüntüleme).
  viewer?: string | null;
}

// pusula/compare.py build_side çıktısı.
export interface ComparePoint {
  bucket: number | string;
  partial: boolean;
  kpis: Kpis;
}

export interface CompareSide {
  label: string;
  subject: string;
  first: string;
  last: string;
  cut: string;
  aligned: boolean;
  work_days: number;
  n_reps: number;
  kpis: Kpis;
  series_group: "hour" | "day";
  series: ComparePoint[];
}

export interface ComparePayload {
  now: string;
  a: CompareSide;
  b: CompareSide;
}

export interface RepRef {
  rep_id: string;
  full_name: string;
}

// pusula/meetings.py classify / summarize çıktısı.
export type MeetingState = "geldi" | "gelmedi" | "bekleniyor" | "suruyor" | "bilinmiyor" | "iptal";

export interface MeetingItem {
  rep_id: string;
  start: string;
  planned_min: number;
  customer: string | null;
  state: MeetingState;
  source: "zoho_meeting" | "crm" | "yok";
  crm_status: string;
  result_entered: boolean;
  mismatch: boolean;
  minutes: number;
  call_after: string | null;
  wa_after: string | null;
  followed_up: boolean;
}

export interface MeetingSummary {
  planlanan: number;
  gelen: number;
  gelmeyen: number;
  bilinmiyor: number;
  bekleyen: number;
  iptal: number;
  sonuc_girilen: number;
  sonuc_girilmemis: number;
  toplam_dk: number;
  aranan: number;
  aranmayan: number;
  uyumsuz: number;
  katilim_orani: number | null;
}

export interface Meetings {
  items: MeetingItem[];
  by_rep: Record<string, MeetingSummary>;
}

// pusula/targets.py — kural hedefleri ve "bu saate kadar" payı.
export type TargetMetric = "arama" | "ulasilan" | "ulasma_orani" | "randevu" | "sure_ort" | "doluluk";
export type TargetSource = "standart" | "ortalama";

export interface TargetItem {
  daily: number;
  by_now: number;
  source: TargetSource;
  actual: number | null;
  bonus?: number;
}

export type Targets = Partial<Record<TargetMetric, TargetItem>>;

// pusula/pace_nudges.py list_queue.
export type NudgeStatus = "bekliyor" | "gonderiliyor" | "gonderildi" | "reddedildi" | "suresi_doldu" | "hata";

export interface NudgeItem {
  id: number;
  rep_id: string;
  rep_name: string | null;
  created_at: string;
  body: string;
  ai_text: string | null;
  text: string;
  status: NudgeStatus;
  decided_by: string | null;
  sent_at: string | null;
  failure: string | null;
  shadow: boolean | null;
  kind?: "tempo" | "portfoy" | "randevu_ara" | "randevu_hatirlat" | "randevu_oda";
}

export interface NudgeQueue {
  items: NudgeItem[];
  approval_required: boolean;
  ai: boolean;
}

// pusula/portfolio.py load_portfolio.
export interface UntouchedLead {
  lead_id: string;
  rep_id: string;
  name: string | null;
  assigned_at: string | null;
  last_touch: string | null;
  hours: number | null;
}

export interface Portfolio {
  new_status: string;
  untouched_hours: number;
  by_status: { rep_id: string; status: string; count: number }[];
  untouched: UntouchedLead[];
}

// pusula/sales_report.py build_sales_report.
export interface ReportRow extends Kpis {
  rep_id?: string;
  name?: string;
  atanan: number;
  satis: number;
  ciro: number;
  dongu_gun: number | null;
  toplanti_donus: number | null;
  satis_orani: number | null;
  ort_satis: number | null;
  gunluk_arama: number;
  gunluk_ciro: number;
  work_days: number;
}

export interface CiroMonth {
  ay: string;
  ay_etiket: string;
  satis: number;
  ciro: number;
  ortalama: number | null;
  kisi_basi: number;
}

export interface SalesReport {
  start: string;
  end: string;
  data_start: string;
  work_days: number;
  reps: ReportRow[];
  team: ReportRow;
  avg: ReportRow;
  ciro_monthly: CiroMonth[];
  ciro_trend?: CiroTrend;
  /** Son başarılı Zoho senkronu. */
  data_as_of?: string | null;
}

// pusula/ciro_trend.py build_trend.
export interface ToDate {
  ciro: number;
  satis: number;
  onceki_ciro: number;
  onceki_satis: number;
  degisim: number | null;
  satis_degisim: number | null;
  bas: string;
  onceki_bas: string;
  onceki_bit: string;
}

export interface TrendPoint {
  satis: number;
  ciro: number;
  degisim: number | null;
  suruyor: boolean;
  bas?: string;
  bit?: string;
  ay?: string;
  ay_etiket?: string;
}

export interface CiroTrend {
  haftalar: TrendPoint[];
  aylar: TrendPoint[];
  ayni_gune: { hafta: ToDate; ay: ToDate };
  temsilci: Record<string, { hafta: ToDate; ay: ToDate }>;
}

// pusula/sales_report.py source_yield.
export interface SourceYieldRow {
  source: string | null;
  lead: number;
  dokunulmamis: number;
  ulasilamadi: number;
  ulasildi: number;
  musteri: number;
  satan_lead: number;
  satis: number;
  ciro: number;
  islenme: number | null;
  ulasma: number | null;
  satis_orani: number | null;
  lead_basi_ciro: number | null;
}

export interface SourceYieldPayload {
  dim: string;
  label: string;
  available: boolean;
  rows: SourceYieldRow[];
  total?: SourceYieldRow;
}

// pusula/commission.py load_commission.
export interface CommissionRep {
  rep_id: string;
  name: string;
  sayilan: number;
  toplam_satis: number;
  ciro: number;
  oran: number;
  prim: number;
  tahmin_sayilan: number;
  tahmin_ciro: number;
  tahmin_oran: number;
  tahmin_prim: number;
  sonraki: { esik: number; oran: number; kalan: number; gunluk_gereken: number | null; ek_prim: number } | null;
  ciro_sayilan: number;
  ciro_diger: number;
  diger_satis: number;
  /** 2027: ay kapandıktan sonra iade edilen satışların düşümü; prim = prim_brut − düşüm. */
  prim_brut?: number;
  iade_dusum?: number;
  iadeler?: { ay: string; tutar: number; oran: number; dusum: number }[];
}

export interface CommissionPayload {
  month: string;
  /** Geçmiş gün görünümü: satışlar bu güne kadar. */
  asof?: string | null;
  available: boolean;
  elapsed_workdays: number;
  month_workdays: number;
  packages: string[];
  tiers: { esik: number; oran: number }[];
  reps: CommissionRep[];
  /** Zoho'dan satışların en son kontrol edildiği an. */
  satis_kontrol?: string | null;
}

// pusula/commission.py load_rep_deals.
export interface CommissionDeal {
  deal_id: string;
  paket: string | null;
  asama: string | null;
  tutar: number | null;
  kapanis: string | null;
  olusturma: string | null;
  owner_rep_id: string | null;
  musteri: string | null;
  guncellendi: string | null;
  ciro: boolean;
  sayilan: boolean;
  neden: string | null;
}

export interface CommissionDeals {
  month: string;
  rep_id: string | null;
  deals: CommissionDeal[];
}

// pusula/reco.py reco_pricing: yenileme kademeleri ve paket payları (0,10 = %10).
export interface RecoTier {
  ust: number;
  indirim: number;
  tutar: number;
}

export interface RecoPricing {
  tiers: RecoTier[];
  markup: { freemium: number; plus: number; premium: number };
  updated_by?: string | null;
  updated_at?: string | null;
}

// pusula/reco.py load_reco.
export interface RecoSegment {
  key: "satiyor_yenilememis" | "satiyor_yenilemis" | "satmiyor";
  label: string;
  musteri: number;
  abonelik_bitmis: number;
  bitis_30: number;
  bitis_90: number;
  abonelik_yok: number;
  reco_satis: number;
  reco_ciro: number;
  medyan_son1: number | null;
}

export interface RecoItem {
  contact_id: string;
  name: string | null;
  owner: string | null;
  paket: string | null;
  abonelik_bit: string | null;
  gun: number | null;
  son1_satis: number | null;
  toplam_satis: number | null;
  // Mağaza kaydının sahibi (Store Growth Owner).
  mentor?: string | null;
  // Son 1 yıllık satışa göre yenileme kademesi; 10.000 üstü null.
  teklif?: { indirim: number; tutar: number } | null;
  // Yıllık üretici maliyeti ve Premium'un Freemium / Plus'a göre avantajı (TL).
  avantaj?: { uretim: number; freemium_fark: number; plus_fark: number } | null;
}

export interface RecoPayload {
  available: boolean;
  owner?: string | null;
  owners?: [string, number][];
  bu_ay?: { owner: string; satis: number; ciro: number }[];
  mentor?: string | null;
  mentors?: [string, number][];
  // Üretici maliyetinin kapsadığı gün (365'ten kısaysa yıllığa çevrilir).
  uretim_gun?: number | null;
  // Yenileme fiyatları girilmiş mi (yoksa teklif ve avantaj boş).
  fiyat_var?: boolean;
  segments?: RecoSegment[];
  toplam?: number;
  liste?: RecoItem[];
  liste_toplam?: number;
  // Listelenen grup (segments[].key).
  liste_grup?: string;
}

// pusula/churn.py load_churn.
export interface ChurnMonth {
  ay: string;
  vadesi_gelen: number;
  yeniledi: number;
  yeniledi_paket: number;
  kaybedildi: number;
  geri_kazanildi: number;
  ucretsiz: number;
  tamamen: number;
  bekliyor: number;
  kayip_ciro: number;
  churn: number | null;
  tam_churn: number | null;
  iade: number;
  satis: number;
  iade_orani: number | null;
}

export interface ChurnPeriod {
  yeniledi: number;
  yeniledi_paket: number;
  kaybedildi: number;
  geri_kazanildi: number;
  ucretsiz: number;
  tamamen: number;
  kayip_ciro: number;
  churn: number | null;
  tam_churn: number | null;
  yenileme: number | null;
}

export interface ChurnPayload {
  available: boolean;
  aylar?: ChurnMonth[];
  son_12_ay?: ChurnPeriod;
  bu_yil?: ChurnPeriod;
  yenileme_sirasi?: { ilk: ChurnPeriod; sonraki: ChurnPeriod };
  musteri?: number;
  packages?: string[];
  yaklasan?: ChurnItem[];
  kaybedilen?: ChurnItem[];
  yaklasan_gun?: number;
  kaybedilen_gun?: number;
  crm_oncesi?: number;
  baslangic?: string;
  olcum?: { bas: string | null; bit: string | null };
  kayip_sonrasi?: AfterChurnPayload | null;
}

// pusula/churn.py after_churn_margin: ücretsize düşenlerin kayıp sonrası ürün marjı (TL).
export interface AfterChurnRow {
  contact_id: string;
  musteri: string;
  sahip: string | null;
  vade: string;
  tutar: number;
  eslesti: boolean;
  gun: number;
  siparis_once?: number;
  marj_once?: number | null;
  siparis?: number;
  marj_orani?: number | null;
  marj?: number;
  fazla?: number;
  abonelik_ay: number;
  marj_ay?: number | null;
  fazla_ay?: number | null;
  net_ay?: number | null;
  premium_fiyat?: boolean;
}

export interface AfterChurnPayload {
  musteri: number;
  eslesen: number;
  gonderen: number;
  olculen: number;
  abonelik_ay: number;
  marj_ay: number;
  fazla_ay: number;
  net_ay: number;
  karsilama: number | null;
  kazandiran: number;
  premium_fiyat: number;
  premium_marj: number;
  kur: number;
  veri_son: string;
  satirlar: AfterChurnRow[];
}

export interface ChurnItem {
  contact_id: string;
  musteri: string;
  sahip: string | null;
  paket: string | null;
  son_satis: string;
  satis_sayisi: number;
  vade: string;
  kalan_gun?: number;
  gecen_gun?: number;
  crm_oncesi?: boolean;
  free?: boolean;
  paket_zoho?: string | null;
  son1?: number | null;
  tutar?: number;
  durum?: "ucretsiz" | "tamamen" | "geri_kazanildi";
}

// pusula/paket.py load_paket.
export interface PaketGroup {
  key: string;
  ad: string;
  tur: "aktif" | "pasif" | "bos";
  musteri: number;
  pay: number | null;
  sahip: Record<string, number>;
  satiyor: number;
  bitis_gecmis: number;
  bitis_yakin: number;
  bitis_ileri: number;
  bitis_yok: number;
  abonelik_satisi: number;
  reco: number;
  cikis_30g: number;
  cikis_bu_yil: number;
}

export interface PaketExitMonth {
  ay: string;
  toplam: number;
  [key: string]: number | string;
}

export interface PaketPayload {
  available: boolean;
  toplam?: number;
  aktif?: number;
  pasif?: number;
  bos?: number;
  gruplar?: PaketGroup[];
  cikislar?: PaketExitMonth[];
  yakin_gun?: number;
}

// pusula/lead_ciro.py
export type LeadCiroGran = "gun" | "hafta" | "ay" | "yil";

export interface LeadCiroPoint {
  bas: string;
  bit: string;
  etiket: string;
  lead: number;
  ciro: number;
  satis: number;
  ciro_per_lead: number | null;
  suruyor: boolean;
}

export interface LeadCiroLag {
  gecikme: number;
  r: number | null;
  n: number;
  yorum: string | null;
}

export interface LeadCiroPayload {
  available: boolean;
  gran: LeadCiroGran;
  seri?: LeadCiroPoint[];
  r?: number | null;
  yorum?: string | null;
  n?: number;
  gecikmeler?: LeadCiroLag[];
  en_iyi?: LeadCiroLag | null;
  lead_basi_ciro?: number | null;
  min_nokta?: number;
  /** Toplu aktarım günleri: lead'leri sayılmaz. */
  toplu_aktarim?: { gun: string; lead: number }[];
}

// pusula/okr.py build_board + pusula/web/okr.py board çıktısı.
export type OkrKind = "taahhut" | "iddiali";
export type OkrStatus = "taslak" | "aktif" | "kapandi";
export type OkrUnit = "tl" | "adet" | "yuzde" | "sn" | "gun" | "sayi";
export type KrStatus = "baslamadi" | "veri_yok" | "yolunda" | "risk" | "geride" | "tamam" | "kacti";
export type CfrKind = "konusma" | "geri_bildirim" | "takdir";

export interface OkrCheckin {
  id: number;
  kr_id: number;
  value: number | null;
  confidence: number | null;
  note: string | null;
  author: string | null;
  created_at: string;
}

export interface OkrKeyResult {
  id: number;
  objective_id: number;
  title: string;
  metric: string | null;
  metric_label: string | null;
  unit: OkrUnit;
  direction: "up" | "down";
  start_value: number;
  target_value: number;
  owner_rep_id: string | null;
  owner_name: string | null;
  phasing: number[] | null;
  sort: number;
  // yedek: otomatik ölçüm bu dönemde yok, son check-in değeri kullanılıyor.
  source: "otomatik" | "elle" | "yedek";
  note: string | null;
  current: number | null;
  progress: number | null;
  score: number | null;
  expected: number | null;
  status: KrStatus;
  confidence: number | null;
  checkin_due: boolean;
  checkins: OkrCheckin[];
}

export interface OkrObjective {
  id: number;
  year: number;
  quarter: number;
  owner: string;
  owner_name: string;
  title: string;
  description: string | null;
  kind: OkrKind;
  status: OkrStatus;
  parent_id: number | null;
  parent_title: string | null;
  children: number;
  final_score: number | null;
  reflection: string | null;
  sort: number;
  krs: OkrKeyResult[];
  score: number | null;
  tone: "good" | "warning" | "critical" | "neutral";
  bar: number;
}

export interface OkrCfr {
  id: number;
  kind: CfrKind;
  rep_id: string | null;
  rep_name: string | null;
  objective_id: number | null;
  text: string;
  author: string | null;
  created_at: string;
}

export interface OkrMetric {
  key: string;
  label: string;
  unit: OkrUnit;
  cumulative: boolean;
  direction: "up" | "down";
}

export interface OkrBoard {
  year: number;
  quarter: number;
  label: string;
  first: string;
  last: string;
  share: number;
  state: "gelecek" | "suruyor" | "bitti";
  objectives: OkrObjective[];
  annual: { id: number; title: string; owner: string }[];
  aligned_parents: { id: number; title: string; owner: string; quarter: number }[];
  counts: Record<string, number>;
  summary: {
    team_score: number | null;
    objectives: number;
    krs: number;
    on_track: number;
    at_risk: number;
    checkin_due: number;
  };
  warnings: string[];
  cfr: OkrCfr[];
  reps: { rep_id: string; name: string }[];
  metrics: OkrMetric[];
  can_edit_team: boolean;
  template_available: boolean;
  today: string;
}

// pusula/conversations.py — Görüşme Analizleri.
// SONAR-41 boyutları (K1-K5); etiketler API'den gelir.
export type ConvScoreKey = string;
export type ConvStatus = "bekliyor" | "yazildi" | "analiz_edildi" | "hata" | "atlandi";

export interface ConvObjectionStat {
  adet: number;
  karsilandi: number;
  kismen: number;
  oran: number;
}

export interface ConvStats {
  gorusme: number;
  analiz: number;
  telefon: number;
  toplanti: number;
  dakika: number;
  puanlar: Record<ConvScoreKey, number | null>;
  puan_ort: number | null;
  davranislar: Record<string, { ort: number | null; adet: number; zayif: number }>;
  crm: { notlu: number; oran: number | null; puanlar: Record<string, number | null> };
  ilgi_ort: number | null;
  musaitlik?: {
    adet: number;
    tuttu: number;
    kismen: number;
    birakti: number;
    net_geri_arama: number;
    temsilci_sordu?: number;
  };
  sonraki_adim_orani: number | null;
  tarihli_adim_orani: number | null;
  itirazlar: Record<string, ConvObjectionStat>;
  turler: Record<string, number>;
  riskler: Record<string, number>;
}

export interface ConvRepNarrative {
  ozet: string;
  odak: { kod?: string; baslik: string; neden: string; alinti: string; nasil: string };
  guclu: string[];
  dikkat: string[];
}

export interface ConvTeamNarrative {
  ozet: string;
  musteri_sesi: string[];
  itirazlar: string;
  iyi_ornekler: string[];
  aksiyonlar: string[];
}

export interface ConvItemSummary {
  id: number;
  kind: "call" | "meeting";
  rep_id: string | null;
  rep_name: string | null;
  customer: string | null;
  occurred_at: string;
  duration_sec: number | null;
  crm_outcome: string | null;
  status: ConvStatus;
  error: string | null;
  analiz_edilebilir: boolean | null;
  tur: string | null;
  ozet: string | null;
  puan: number | null;
  ilgi: number | null;
  sonraki_adim: boolean | null;
  crm_not: boolean | null;
  itirazlar: string[];
  risk: number;
}

export interface ConvRequest {
  id: number;
  phone: string;
  days: number;
  customer: string | null;
  requested_by: string | null;
  created_at: string;
  items: ConvItemSummary[];
  durum: Partial<Record<ConvStatus, number>>;
}

export interface ConvSonarRef {
  behaviors: Record<string, { dim: string; name: string; def?: string }>;
  crm: Record<string, string>;
}

export interface ConvWeek {
  week_start: string;
  week_end: string;
  durum: Record<ConvStatus, number> & { kota_disi?: number };
  team: { stats: ConvStats; narrative: ConvTeamNarrative | null; created_at: string } | null;
  reps: {
    rep_id: string;
    name: string;
    stats: ConvStats;
    narrative: ConvRepNarrative | null;
    sent_at: string | null;
    dagilim: ConvSpread;
  }[];
  items: ConvItemSummary[];
  dagilim: ConvSpread;
  maliyet?: { analiz_usd: number; analiz_adet: number; haftalik_usd: number };
  bugs: ConvBug[];
  ornekler?: ConvExample[];
  ornek_temsilci?: { rep_id: string; rep_name: string; ornek: ConvExample | null }[];
  score_labels: Record<ConvScoreKey, string>;
  sonar: ConvSonarRef;
}

/** Boyut başına davranış puanlarının 1-5 dağılımı (dizi sırası puan 1..5). */
export type ConvSpread = Record<ConvScoreKey, number[]>;

export interface ConvExample {
  item_id: number;
  rep_id: string | null;
  rep_name: string | null;
  kind: "call" | "meeting";
  occurred_at: string;
  duration_sec: number | null;
  crm_outcome: string | null;
  tur: string | null;
  ozet: string;
  puan: number;
  puanlar: Partial<Record<ConvScoreKey, number>>;
  sonraki_adim: string;
  anlar: { kod: string; puan: number; alinti: string }[];
}

export interface ConvBug {
  kod: string;
  puan: number;
  alinti: string;
  /** Alıntı yerine durum (B39: not yok / eksik). */
  ihlal?: string;
  dogrusu: string;
  /** Alıntıyı kim söyledi: musteri ise temsilcinin hatası değil, o anın kendisi. */
  konusan?: string;
  rep_id: string | null;
  item_id: number;
}

export interface ConvWeeks {
  weeks: { week_start: string; gorusme: number; analiz: number }[];
  setup: { son_calisma: string | null; rapor?: Record<string, unknown> };
}

interface ConvQuoted {
  kod?: string;
  madde: string;
  alinti: string;
}

export interface ConvAnalysis {
  analiz_edilebilir: boolean;
  neden: string;
  ozet: string;
  tur: string;
  temsilci_konusmaci: string;
  musteri: { ihtiyaclar: string[]; ilgi: number; duygu: "olumlu" | "notr" | "olumsuz" };
  itirazlar: { tip: string; alinti: string; karsilandi: "evet" | "kismen" | "hayir" }[];
  sonar?: { kod: string; puan: number; alinti: string; dogrusu?: string }[];
  crm?: { not_var: boolean; gerekmez?: boolean; gerekmez_neden?: "kisa" | "kart"; puanlar: Record<string, number>; yorum: string };
  guclu: ConvQuoted[];
  gelisim: ConvQuoted[];
  sonraki_adim: { var: boolean; tarih_net: boolean; aciklama: string };
  musaitlik?: { temsilci_sordu?: boolean; musait_degil: boolean; tutma: "tuttu" | "kismen" | "birakti" | "uygulanmaz"; geri_arama_net: boolean; alinti: string };
  riskler: { tip: string; aciklama: string; alinti: string }[];
  sozler: string[];
}

export interface ConvItemDetail
  extends Omit<
    ConvItemSummary,
    "itirazlar" | "puan" | "ilgi" | "sonraki_adim" | "crm_not" | "risk" | "tur" | "ozet" | "analiz_edilebilir"
  > {
  notes?: { bu: string[]; onceki: string[] };
  analysis: ConvAnalysis | null;
  transcript: string | null;
  speakers: boolean | null;
  stt_provider: string | null;
  ai_model: string | null;
  lead_id: string | null;
}

// pusula/lead_flow.py build çıktısı.
export interface LeadFlowWeek {
  bas: string;
  bit: string;
  gelen: number;
  /** Tam haftada gelen / 7; süren haftada null. */
  gunluk_gelen: number | null;
  atanan: number;
  temsilci: number;
  /** Temsilci başına günlük atanan lead (süren haftada düne kadar). */
  kisi_gunluk: number | null;
  suruyor: boolean;
  degisim_gelen: number | null;
  degisim_kisi_gunluk: number | null;
}

export interface LeadFlowToDate {
  gun: number;
  bit: string;
  onceki_bas: string;
  onceki_bit: string;
  gelen: number;
  onceki_gelen: number;
  degisim_gelen: number | null;
  kisi_gunluk: number | null;
  onceki_kisi_gunluk: number | null;
  degisim_kisi_gunluk: number | null;
}

export interface LeadFlowFour {
  bas: string;
  onceki_bas: string;
  gelen: number | null;
  onceki_gelen: number | null;
  degisim_gelen: number | null;
  kisi_gunluk: number | null;
  onceki_kisi_gunluk: number | null;
  degisim_kisi_gunluk: number | null;
}

export interface LeadFlowRep {
  rep_id: string;
  name: string;
  /** Hafta başına günlük ortalama; lead almadığı hafta null. */
  seri: (number | null)[];
  son: number | null;
  onceki: number | null;
  degisim: number | null;
  ort4: number | null;
  onceki_ort4: number | null;
  degisim_ort4: number | null;
}

export interface LeadFlowPayload {
  available: boolean;
  haftalar?: LeadFlowWeek[];
  son_hafta?: LeadFlowWeek | null;
  ayni_gune?: LeadFlowToDate | null;
  dort_hafta?: LeadFlowFour | null;
  temsilciler?: LeadFlowRep[];
}

// pusula/scoreboard.py build çıktısı (yalnız yönetici).
export type DimScores = Record<string, number | null>;

export interface ScoreRow {
  rep_id: string;
  name: string;
  n: number;
  puanlar: DimScores;
  ort: number | null;
  onceki_n: number;
  onceki_puanlar: DimScores;
  onceki_ort: number | null;
  gecen_donem_ort: number | null;
  gelisim: DimScores;
  gelisim_ort: number | null;
  yeterli: boolean;
  kiyas_var: boolean;
  en_iyi_gelisim: string | null;
  odak: string | null;
  sira_gelisim: number | null;
  sira_puan: number | null;
}

export type ScorePeriod = "hafta" | "ay" | "ceyrek";

export interface Scoreboard {
  donem: ScorePeriod;
  bas: string;
  son: string;
  etiket: string;
  kiyas_bas: string;
  kiyas_etiket: string;
  min_gorusme: number;
  score_labels: Record<string, string>;
  temsilciler: ScoreRow[];
  en_cok_gelisen: string[];
  liderler: Record<string, { puan: string[]; gelisim: string[] }>;
  ekip: {
    n: number;
    puanlar: DimScores;
    ort: number | null;
    onceki_puanlar: DimScores;
    onceki_ort: number | null;
    gelisim: DimScores;
    gelisim_ort: number | null;
  };
}

// pusula/lead_channels.py build çıktısı.
export type LeadChannelDim = "kanal" | "kampanya" | "form";

export interface LeadChannelQuality {
  lead: number;
  ulasildi: number | null;
  randevu: number | null;
  nitelikli_degil: number | null;
  hatali: number | null;
  satis: number;
  satis_orani: number | null;
}

export interface LeadChannelRow {
  ad: string;
  seri: number[];
  son: number;
  onceki: number;
  degisim: number | null;
  ort4: number;
  onceki_ort4: number;
  degisim_ort4: number | null;
  toplam: number;
  pay: number | null;
  kalite: LeadChannelQuality;
}

export interface LeadChannelsPayload {
  available: boolean;
  dim: LeadChannelDim;
  haftalar?: { bas: string; bit: string; suruyor: boolean }[];
  son_hafta?: string | null;
  kalite_bas?: string;
  kalite_bit?: string;
  satirlar?: LeadChannelRow[];
  toplam?: LeadChannelRow;
  utm_payi?: number | null;
}

// pusula/praise.py build çıktısı (yalnız yönetici).
export interface PraiseRow {
  rep_id: string;
  name: string;
  is_gunu: number;
  girdigi_gun: number;
  analiz_dk: number;
  tebrik: boolean;
  maddeler: string[];
  puan_ort: number | null;
}

export interface Praise {
  week_start: string;
  kiyas_hafta: number;
  temsilciler: PraiseRow[];
  tebrik_sayisi: number;
}

// --- satış genel bakışı ----------------------------------------------------------

export type OverviewSpan = "3" | "6" | "12" | "yil";

/** Haftalık nokta; edinme = Re-Co hariç ciro, elde = Re-Co yenileme cirosu (yalnız Genel'de). */
export interface CiroLeadWeek {
  bas: string;
  bit: string;
  lead: number;
  satis: number;
  edinme: number;
  suruyor: boolean;
  elde?: number;
  ciro?: number;
  yenileme?: number;
}

export interface CiroLeadPayload {
  available: boolean;
  span: OverviewSpan;
  seri?: CiroLeadWeek[];
  lead_basi_ciro?: number | null;
}

export interface OverviewAlert {
  ton: "critical" | "warning";
  baslik: string;
  metin: string;
  href?: string;
  kisim: "edinme" | "elde";
  tutar?: number;
}

/** Geçen yılla kıyasın bir kısmı; geçen yıl ölçülemediyse önceki değerler null.
 * kaynak: "tablo" = Ocak–Ağustos 2025 edinmesi satış takip tablosundan. */
export interface YoyPart {
  ciro: number;
  adet: number;
  onceki_ciro: number | null;
  onceki_adet: number | null;
  degisim: number | null;
  kaynak: "pusula" | "tablo" | "verimor" | "gecmis" | null;
}

export interface YoyTotal extends YoyPart {
  ay_sayisi: number;
  bas: string | null;
  bit: string | null;
}

export interface YoyMonth {
  ay: string;
  bit: string;
  onceki_ay: string;
  onceki_bit: string;
  suruyor: boolean;
  /** Geçen yılın kaydı ay ortasında bitiyor: iki yıl da aynı güne kadar. */
  kesik: boolean;
  ciro: YoyPart;
  edinme: YoyPart;
  elde: YoyPart;
  lead: { sayi: number; onceki: number | null; degisim: number | null };
}

/** Geçen yılla kıyasın tespiti; kisim panodaki kapsam (konsolidede hepsi görünür). */
export interface YoyFinding {
  ton: "good" | "bad";
  kisim: "ciro" | "edinme" | "elde";
  baslik: string;
  metin: string;
}

/** Satış genel · geçen yılla: edinme = Premium/Plus/Premium-Kamp, elde = Re-Co. */
export interface SalesYoy {
  available: boolean;
  ilk: string;
  aylar: YoyMonth[];
  toplam: { ciro: YoyTotal; edinme: YoyTotal; elde: YoyTotal };
  tespitler: YoyFinding[];
  gecmis_notu: string | null;
}

export interface SalesOverview {
  available: boolean;
  span: OverviewSpan;
  bas: string;
  seri: CiroLeadWeek[];
  toplam: {
    ciro: number;
    edinme: number;
    elde: number;
    lead: number;
    satis: number;
    yenileme: number;
    lead_basi_ciro: number | null;
  };
  bu_ay: {
    bas: string;
    bit: string;
    onceki_bas: string;
    onceki_bit: string;
    ciro: number;
    onceki_ciro: number;
    degisim: number | null;
    edinme: {
      ciro: number;
      onceki_ciro: number;
      degisim: number | null;
      satis: number;
      onceki_satis: number;
      lead: number;
      onceki_lead: number;
      degisim_lead: number | null;
    };
    elde: { ciro: number; onceki_ciro: number; degisim: number | null; yenileme: number; onceki_yenileme: number };
  };
  elde: {
    churn?: number | null;
    tam_churn?: number | null;
    vadesi_dolan?: number;
    kaybedildi?: number;
    ucretsiz?: number;
    tamamen?: number;
    olcum?: { bas: string | null; bit: string | null };
    yaklasan?: number;
    yaklasan_gun?: number;
  };
  uyarilar: OverviewAlert[];
}

// pusula/contest.py load_contest.
export interface ContestMember {
  rep_id: string;
  ad: string;
  puan: number;
  bugun: number;
}

export interface ContestTeam {
  key: string;
  ad: string;
  ikon: string;
  slogan: string;
  /** Takım rengi (web: .ct-team-<renk>). */
  renk: string;
  /** Ekip sorumlusunun rep_id'si; boşsa yok. */
  sorumlu?: string;
  puan: number;
  bugun: number;
  tahmin: number;
  uyeler: ContestMember[];
  /** Ay başından skor gününe kümülatif takım puanı. */
  seri: number[];
}

export interface ContestPayload {
  month: string;
  /** Ay için yarışma tanımı yoksa null; kart görünmez. */
  contest: { ad: string; odul: string } | null;
  asof?: string | null;
  available?: boolean;
  lider?: string | null;
  fark?: number;
  kazanan?: string | null;
  bitti?: boolean;
  kalan_is_gunu?: number;
  yetisme?: number | null;
  takipci?: string | null;
  el_degisti?: number;
  mvp?: string[];
  mvp_puan?: number;
  takimlar?: ContestTeam[];
  akis?: { ad: string; takim: string; renk: string; ikon: string; gun: string; reco?: boolean }[];
  ilk_gun?: string;
  son_gun?: string;
  /** 2027: ekip eşiği (Orta / İyi) ve kazanan takımın üye başı bonusu. */
  hedef?: ContestTarget | null;
}

export interface ContestTarget {
  orta: number;
  iyi: number;
  ekip: number;
  ekip_tahmin: number;
  bonus: number;
  tahmin_bonus: number;
  bonus_tl: [number, number];
  odenecek: { rep_id: string; ad: string; bonus: number }[];
}

// pusula/web/app.py /api/contests (yarışma yönetimi, yalnız yönetici).
export interface ContestTeamDef {
  key?: string;
  ad: string;
  ikon: string;
  slogan: string;
  renk: string;
  uyeler: { rep_id: string; ad: string }[];
  sorumlu?: string;
}

export interface ContestDef {
  month: string;
  ad: string;
  odul: string;
  takimlar: ContestTeamDef[];
  guncellendi?: string;
  guncelleyen?: string | null;
}

export interface ContestAdminPayload {
  yarismalar: ContestDef[];
  renkler: string[];
  en_az: number;
  en_fazla: number;
  temsilciler: RepRef[];
}

// --- Mentor primi (/api/mentor-prim) ---

// Mentorluk ve Re-Co primleri: Rexven senaryosu (Çok kötü / Kötü / Orta / İyi) ve oranı.
export interface ScenarioTeam {
  toplam: number;
  tahmin: number;
  hedef: { kotu: number; orta: number; iyi: number } | null;
  kademe: number | null;
  oran: number | null;
  tahmin_kademe: number | null;
  tahmin_oran: number | null;
  sonraki: { ad: string; esik: number; oran: number; kalan: number; gunluk_gereken: number | null } | null;
  /** Kademe adları alttan üste (mentor/katalog: Çok kötü…İyi; Re-Co: Kötü…İyi). */
  adlar: string[];
  /** Bir üst kademeye geçiş eşikleri (adlar[i + 1]'in eşiği esikler[i]). */
  esikler: number[] | null;
}

export interface MentorPrimTeam extends ScenarioTeam {
  mentor_urun: number;
  havuz: number | null;
  tahmin_havuz: number | null;
}

export interface MentorPrimRow {
  rep_id: string;
  name: string;
  magaza: number;
  urun: number;
  pay: number;
  prim: number | null;
  tahmin_urun: number;
  tahmin_prim: number | null;
  olursa: number[] | null;
}

export interface MentorPrimPayload {
  month: string;
  available: boolean;
  veri_sonu: string | null;
  kapandi: boolean;
  gecen_gun: number;
  ay_gunu: number;
  oranlar: number[];
  team: MentorPrimTeam;
  mentors: MentorPrimRow[];
  gunler: { day: string; rexven: number; mentorlar: Record<string, number> }[];
}

// --- Mentor canlı (/api/mentor-canli) ---

export interface MentorSnapshot {
  asof: string;
  rexven: number;
  mentorlar: Record<string, number>;
}

export interface MentorLiveRow extends MentorPrimRow {
  dun: number;
  son7: number;
  onceki7: number;
  degisim7: number | null;
  /** Son 14 kapanmış gün, eskiden yeniye. */
  egri: number[];
  bugun: number | null;
  /** Bu ay, bugünün saatlik görüntüsü dahil. */
  urun_canli: number;
  dun_ayni: number | null;
  gecen_ay: number | null;
  gecen_ay_degisim: number | null;
}

export interface MentorLivePayload extends Omit<MentorPrimPayload, "mentors"> {
  bugun: MentorSnapshot | null;
  dun_ayni: MentorSnapshot | null;
  canli: {
    toplam: number;
    hiz7: number;
    kalan: number | null;
    gunluk_gereken: number | null;
    hedef_ad: string | null;
    yetisir: boolean | null;
    bugun_dahil: boolean;
  };
  gecen_ay: { ay: string; rexven: number; degisim: number | null } | null;
  yukselen: string | null;
  mentors: MentorLiveRow[];
}

/** Şirket churn tanımı (pusula.churn): müşteri bazında, aboneliği dolanlar; yaklaşan = 60 günde dolacak. */
export interface KpiChurn {
  vadesi_dolan: number;
  yeniledi: number;
  kaybedildi: number;
  ucretsiz: number;
  tamamen: number;
  churn: number | null;
  tam_churn: number | null;
  yaklasan: number;
}

export interface KpiStore {
  store_id: string;
  name: string | null;
  paket: string | null;
  eski_paket: string | null;
  siparis: number | null;
  abonelik_bit: string | null;
}

export interface MentorKpiRow {
  rep_id: string;
  name: string;
  magaza: number;
  ucretli: number;
  baslangic_ucretli: number;
  siparis: number;
  siparissiz: number;
  yukselen: number;
  churn: KpiChurn;
  esik_alti_sayi: number;
  dusen_sayi: number;
  urun: number;
  urun_magaza: number | null;
  esik_alti: KpiStore[];
  dusen: KpiStore[];
  trend: { day: string; ucretli: number }[];
}

export interface MentorKpiPayload {
  available: boolean;
  baslangic?: string;
  bitis?: string;
  gun?: number;
  esik: number;
  esik_donem?: number;
  esikler: number[];
  urun_ayi?: string;
  ekip?: {
    magaza: number;
    ucretli: number;
    esik_alti: number;
    siparissiz: number;
    dusen: number;
    yukselen: number;
    urun: number;
    churn: KpiChurn;
    mentorsuz_churn: KpiChurn;
  };
  churn_donem?: { bas: string | null; bit: string | null };
  mentors: MentorKpiRow[];
}

// --- Mentor verimliliği (/api/mentor-verim) ---
export interface MentorVerimStats {
  ucretli: number;
  olculen: number;
  olculemeyen: number;
  aktif: number;
  aktif_oran: number | null;
  urun: number;
  urun_musteri: number | null;
  gorusme: number;
  gelmedi: number;
  gorusme_saat: number;
  gorusme_musteri: number | null;
  mail_giden: number;
  mail_gelen: number;
  mail_saat: number;
  mail_musteri: number | null;
  toplam_saat: number;
  dk_musteri: number | null;
  kapsanan: number;
  kapsama: number | null;
}

export interface DurationStats {
  adet: number;
  ortanca: number | null;
  ortalama: number | null;
  bir_gun: number;
  uc_gun: number;
  yedi_gun: number;
}

export interface FirstMeeting extends DurationStats {
  devir: number;
  bekleyen: number;
  geciken: number;
}

export interface MentorVerimPayload {
  available: boolean;
  esik: number;
  esikler: number[];
  gun: number;
  baslangic: string;
  bitis: string;
  urun_gunu: string | null;
  temas_senkron: string | null;
  mail_dk: { giden: number; gelen: number };
  ekip: MentorVerimStats & { ilk_gorusme: FirstMeeting };
  mentors: (MentorVerimStats & { rep_id: string; name: string; ilk_gorusme: FirstMeeting })[];
  devir_gun: number;
  onboarding: DurationStats & {
    satis: number;
    aylik: { ay: string; adet: number; ortanca: number }[];
    bekleyen: number;
    bekleyen_durum: { durum: string; adet: number; en_eski_gun: number }[];
  };
}

export interface KatalogNew {
  product_id: number;
  name: string | null;
  ilk_gun: string;
  durum: "aday" | "onayli" | "red";
  tur: "tip" | "ulke" | null;
  notes: string | null;
  bu_ay: number;
  sayilir: boolean;
  bitis: string;
}

export interface KatalogProduct {
  product_id: number;
  name: string | null;
  urun: number;
}

export interface KatalogPayload {
  month: string;
  kisi: string | null;
  unvan: string;
  available: boolean;
  veri_sonu: string | null;
  kapandi: boolean;
  gecen_gun: number;
  ay_gunu: number;
  oranlar: number[];
  yeni_oran: number;
  team: ScenarioTeam;
  parca1: { prim: number | null; tahmin_prim: number | null; olursa: number[] | null };
  parca2: { urun: number; prim: number; tahmin_prim: number };
  prim: number | null;
  tahmin_prim: number | null;
  urunler: { cesit: number; top: KatalogProduct[]; tum: KatalogProduct[] };
  yeni: KatalogNew[];
  trend: { month: string; urun: number; cesit: number }[];
  /** Yalnız bu ay: bugünün saatlik ürünü ve senaryoya kalan (mentor canlıyla aynı veri). */
  canli: CompanyLive | null;
  karar_verebilir: boolean;
}

export interface CompanyLive {
  bugun: number | null;
  asof: string | null;
  dun_ayni: number | null;
  dun: number | null;
  toplam: number;
  kalan: number | null;
  gunluk_gereken: number | null;
  hiz7: number;
  hedef_ad: string | null;
  yetisir: boolean | null;
  bugun_dahil: boolean;
  gecen_ay: { ay: string; rexven: number; degisim: number | null } | null;
  /** Son 14 kapanmış gün, eskiden yeniye. */
  egri: number[];
}

export interface RecoPrimPayload {
  month: string;
  kisi: string | null;
  unvan: string;
  kapandi: boolean;
  gecen_gun: number;
  ay_gunu: number;
  oranlar: number[];
  adet: number;
  team: ScenarioTeam;
  prim: number | null;
  tahmin_prim: number | null;
  olursa: number[] | null;
}
