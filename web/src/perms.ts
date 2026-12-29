// Panel sekmeleri ve yetki anahtarları (pusula/panel_perms.py ile aynı).
// Satış sekmesinin anahtarı "satis/<adres>", finansınki adresin kendisi ("finans/genel").

export type Area = "satis" | "finans";

export interface TabDef {
  key: string;
  route: string;
  label: string;
  // Menüde görünen ad (yoksa label). label yetki ekranında ayırt edici kalır.
  nav?: string;
  // Satış operasyonunun kısmı: müşteri edinme, Re-Co, mentorluk ya da SatıCan.
  part?: SalesPart;
  // Menüde ayrı satır değil, bu adresteki sekmenin altında: sayfanın üstündeki geçiş
  // çubuğunda `sub` adıyla durur. Kişinin üst sekmeye yetkisi yoksa menüde kendisi görünür.
  under?: string;
  sub?: string;
  // Üst sekmenin sayfasına gömülü (geçiş çubuğunda da yok).
  embed?: boolean;
  // Menüde bölümü yerine Yönetim altında (ayar niteliğinde).
  admin?: boolean;
  // Finansta menü grubu: üç temel tablo bir arada, diğer araçlar altta.
  group?: FinanceGroup;
}

export type FinanceGroup = "tablolar" | "diger";

export const GROUP_LABEL: Record<FinanceGroup, string> = {
  tablolar: "Temel tablolar",
  diger: "Diğer",
};

export type SalesPart = "edinme" | "reco" | "mentorluk" | "isgel" | "satican";

export const PART_LABEL: Record<SalesPart, string> = {
  edinme: "Müşteri edinme",
  reco: "Re-Co",
  mentorluk: "Mentorluk",
  isgel: "İş geliştirme",
  satican: "Yapay zekâ satışçı",
};

// Re-Co ve Mentorluk menüde "Müşteriyi elde tutma" çatısı altında durur.
export const PART_PARENT: Partial<Record<SalesPart, string>> = {
  reco: "Müşteriyi elde tutma",
  mentorluk: "Müşteriyi elde tutma",
};

// Menüde sıra; temsilci yalnız edinmeyi görür.
export const PARTS: SalesPart[] = ["edinme", "reco", "mentorluk", "isgel", "satican"];

export const AREA_LABEL: Record<Area, string> = {
  satis: "Satış operasyonu",
  finans: "Finans operasyonu",
};

export const TABS: Record<Area, TabDef[]> = {
  satis: [
    // Kısımların üstünde: edinme ve elde tutma tek panoda (yönetici).
    { key: "satis/genel", route: "genel", label: "Satış genel bakış", nav: "Genel" },
    { key: "satis/canli", route: "canli", label: "Canlı", part: "edinme" },
    { key: "satis/karsilastir", route: "karsilastir", label: "Karşılaştır", part: "edinme", under: "raporlar", sub: "Karşılaştır" },
    { key: "satis/pano", route: "pano", label: "OKRs", part: "edinme" },
    { key: "satis/raporlar", route: "raporlar", label: "Edinme raporları", nav: "Raporlar", sub: "Raporlar", part: "edinme" },
    { key: "satis/gorusmeler", route: "gorusmeler", label: "Görüşme Analizleri", part: "edinme" },
    { key: "satis/ceo", route: "ceo", label: "Yönetici özeti", part: "edinme", under: "raporlar", sub: "Yönetici özeti" },
    // Re-Co: mevcut müşterinin yenilemesi (Nihat, Burcu).
    { key: "satis/elde-tutma", route: "elde-tutma", label: "Re-Co raporları", nav: "Raporlar", part: "reco" },
    {
      key: "satis/elde-gorusmeler",
      route: "elde-gorusmeler",
      label: "Re-Co görüşme analizleri",
      nav: "Görüşme Analizleri",
      part: "reco",
    },
    { key: "satis/reco-prim", route: "reco-prim", label: "Re-Co primi", nav: "Prim", part: "reco" },
    { key: "satis/elde-mail", route: "elde-mail", label: "Re-Co toplu mail", nav: "Toplu mail", part: "reco" },
    // Mentorluk: mentorların canlı ürünü, primleri, KPI'ları ve aranacak mağazaları.
    { key: "satis/mentor-canli", route: "mentor-canli", label: "Mentor canlı", nav: "Canlı", part: "mentorluk" },
    { key: "satis/mentor-prim", route: "mentor-prim", label: "Mentor primi", nav: "Prim", part: "mentorluk" },
    { key: "satis/mentor-kpi", route: "mentor-kpi", label: "Mentor KPI ve aranacaklar", nav: "KPI ve aranacaklar", part: "mentorluk" },
    // İş geliştirme (Talha): katalog, yeni ürünler, prim; mentorluk değil, ayrı kısım.
    { key: "satis/katalog", route: "katalog", label: "İş geliştirme", nav: "Prim ve katalog", part: "isgel" },
    // Yapay zekâ satışçı: en sık kullanılan görüşme önce; yönetim sayfası menüde "Gelişim".
    { key: "satis/satican-gorus", route: "satican-gorus", label: "SatıCan'la Görüş", part: "satican" },
    { key: "satis/satican-arama", route: "satican-arama", label: "SatıCan · Aramalar", nav: "Aramalar", part: "satican" },
    { key: "satis/satican", route: "satican", label: "SatıCan · Gelişim", nav: "Gelişim", part: "satican" },
  ],
  finans: [
    { key: "finans/genel", route: "finans/genel", label: "Genel" },
    { key: "finans/seyir", route: "finans/seyir", label: "Seyir defteri" },
    { key: "finans/uyarilar", route: "finans/uyarilar", label: "Uyarılar", under: "finans/genel", embed: true },
    { key: "finans/gelir", route: "finans/gelir", label: "Gelir tablosu", group: "tablolar" },
    { key: "finans/akis", route: "finans/akis", label: "Nakit akış tablosu", sub: "Nakit akış tablosu", group: "tablolar" },
    { key: "finans/projeksiyon", route: "finans/projeksiyon", label: "Ödeme planı", under: "finans/akis", sub: "Ödeme planı" },
    { key: "finans/bilanco", route: "finans/bilanco", label: "Bilanço", group: "tablolar" },
    { key: "finans/karlilik", route: "finans/karlilik", label: "Kârlılık", group: "diger" },
    { key: "finans/vergi", route: "finans/vergi", label: "Vergi", group: "diger" },
    { key: "finans/personel", route: "finans/personel", label: "Maaş & prim", group: "diger" },
    { key: "finans/hesaplar", route: "finans/hesaplar", label: "Hesaplar", nav: "Finans hesapları", admin: true },
  ],
};

// Temsilciye kişi kişi açılabilen ek sekmeler (sunucuda panel_perms.REP_EXTRA): ekip verisi göstermez.
export const REP_EXTRA = ["satis/satican-gorus"];

// Kullanıcı yönetimi yalnız tam yetkiyle gelir; özel yetkide seçilemez.
export const USERS_KEY = "kullanicilar";
export const FULL = "*";

// Destek talepleri: her oturum açan kişiye açık, yetki anahtarı yok.
export const SUPPORT_ROUTE = "destek";

/** Adresin sekme tanımı. */
export function tabOf(route: string): TabDef | undefined {
  return [...TABS.satis, ...TABS.finans].find((t) => t.route === route);
}
