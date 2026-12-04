// Panel sekmeleri ve yetki anahtarları (pusula/panel_perms.py ile aynı).
// Satış sekmesinin anahtarı "satis/<adres>", finansınki adresin kendisi ("finans/genel").

export type Area = "satis" | "finans";

export interface TabDef {
  key: string;
  route: string;
  label: string;
  // Menüde görünen ad (yoksa label). label yetki ekranında ayırt edici kalır.
  nav?: string;
  // Satış operasyonunun kısmı: müşteri edinme ya da müşteriyi elde tutma.
  part?: SalesPart;
}

export type SalesPart = "edinme" | "elde";

export const PART_LABEL: Record<SalesPart, string> = {
  edinme: "Müşteri edinme",
  elde: "Müşteriyi elde tutma",
};

export const AREA_LABEL: Record<Area, string> = {
  satis: "Satış operasyonu",
  finans: "Finans operasyonu",
};

export const TABS: Record<Area, TabDef[]> = {
  satis: [
    { key: "satis/canli", route: "canli", label: "Canlı", part: "edinme" },
    { key: "satis/karsilastir", route: "karsilastir", label: "Karşılaştır", part: "edinme" },
    { key: "satis/pano", route: "pano", label: "OKRs", part: "edinme" },
    { key: "satis/raporlar", route: "raporlar", label: "Edinme raporları", nav: "Raporlar", part: "edinme" },
    { key: "satis/gorusmeler", route: "gorusmeler", label: "Görüşme Analizleri", part: "edinme" },
    { key: "satis/ceo", route: "ceo", label: "Yönetici özeti", part: "edinme" },
    { key: "satis/elde-tutma", route: "elde-tutma", label: "Elde tutma raporları", nav: "Raporlar", part: "elde" },
    {
      key: "satis/elde-gorusmeler",
      route: "elde-gorusmeler",
      label: "Elde tutma görüşme analizleri",
      nav: "Görüşme Analizleri",
      part: "elde",
    },
    { key: "satis/elde-mail", route: "elde-mail", label: "Elde tutma toplu mail", nav: "Toplu mail", part: "elde" },
  ],
  finans: [
    { key: "finans/genel", route: "finans/genel", label: "Genel" },
    { key: "finans/uyarilar", route: "finans/uyarilar", label: "Uyarılar" },
    { key: "finans/akis", route: "finans/akis", label: "Nakit akışı" },
    { key: "finans/karlilik", route: "finans/karlilik", label: "Kârlılık" },
    { key: "finans/projeksiyon", route: "finans/projeksiyon", label: "Ödeme planı" },
    { key: "finans/bilanco", route: "finans/bilanco", label: "Bilanço" },
    { key: "finans/vergi", route: "finans/vergi", label: "Vergi" },
    { key: "finans/personel", route: "finans/personel", label: "Maaş & prim" },
    { key: "finans/hesaplar", route: "finans/hesaplar", label: "Hesaplar" },
  ],
};

// Kullanıcı yönetimi yalnız tam yetkiyle gelir; özel yetkide seçilemez.
export const USERS_KEY = "kullanicilar";
export const FULL = "*";

// Destek talepleri: her oturum açan kişiye açık, yetki anahtarı yok.
export const SUPPORT_ROUTE = "destek";
