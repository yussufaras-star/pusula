"""Panel yetkileri: bölüm (satış / finans) ve sekme bazında.

Kayıt panel_passwords.perms (text[]):
- NULL: eski yönetici kaydı. Tüm satış sekmeleri ve kullanıcı yönetimi; finans
  PUSULA_FINANCE_EMAILS listesine göre (eski davranış aynen sürer).
- ["*"]: tam yetki. Her sekme ve kullanıcı yönetimi.
- ["satis/canli", "finans/genel", ...]: özel yetki. Yalnız seçilen sekmeler;
  kullanıcı yönetimi özel yetkiyle verilmez.
Temsilci her zaman yalnız kendi verisini, temsilci sekmelerinde görür.

Sunucu finansı sekme sekme korur (finance_tab_for). Satışta uçlar sekmeler
arasında paylaşıldığından bölüm düzeyinde korunur; sekme yalnız menüden gizlenir.
Yönetici özeti ve kullanıcı yönetimi ayrıca korunur.
"""

from __future__ import annotations

from collections.abc import Iterable

# Satış operasyonu kısımları: müşteri edinme (satış ekibi), Re-Co (yenileme: Nihat, Burcu),
# mentorluk (mentorlar), iş geliştirme ve SatıCan. Anahtarların hepsi "satis/".
SALES_TABS = (
    "genel", "canli", "karsilastir", "pano", "raporlar", "gorusmeler", "ceo", "elde-tutma", "elde-gorusmeler", "elde-mail",
    "reco-prim", "satican", "satican-gorus", "satican-arama", "mentor-canli", "mentor-prim", "mentor-kpi", "katalog",
)
FINANCE_TABS = ("genel", "seyir", "uyarilar", "gelir", "akis", "karlilik", "projeksiyon", "bilanco", "vergi", "personel", "hesaplar")
USERS = "kullanicilar"
FULL = "*"

SALES = frozenset(f"satis/{t}" for t in SALES_TABS)
FINANCE = frozenset(f"finans/{t}" for t in FINANCE_TABS)
ALL_TABS = SALES | FINANCE
EVERYTHING = ALL_TABS | {USERS}
# Temsilci yönetici özetini, satış genel bakışını, elde tutma sekmelerini ve SatıCan'ı (yönetici uçları) görmez.
RETENTION_CALLS = "satis/elde-gorusmeler"
SALES_OVERVIEW = "satis/genel"
# SatıCan (yapay zekâ satışçı): eğitimi yönetici yapar, temsilci görmez.
SATICAN = "satis/satican"
# SatıCan'la Görüş: yalnız sesli görüşme; beyne dokunmaz. Yusuf temsilcilere açana kadar yalnız yetki verilen görür.
SATICAN_TALK = "satis/satican-gorus"
# SatıCan'ın giden aramaları (operasyon): arama listesi, etiketle toplu arama. Yönetici yetkisiyle.
SATICAN_CALLS = "satis/satican-arama"
# Mentorluk: canlı ürün, mentor primi, mentor KPI'ları ve aranacaklar. İş geliştirme (Talha). Re-Co primi.
# Yönetici yetkisiyle; Katalog sekmesi Talha'ya ayrıca açılabilir (yeni ürün kararını tam yetkili verir).
MENTOR_CANLI = "satis/mentor-canli"
MENTOR_PRIM = "satis/mentor-prim"
MENTOR_KPI = "satis/mentor-kpi"
KATALOG = "satis/katalog"
RECO_PRIM = "satis/reco-prim"
REP_TABS = SALES - {
    SALES_OVERVIEW, "satis/ceo", "satis/elde-tutma", RETENTION_CALLS, "satis/elde-mail", RECO_PRIM,
    SATICAN, SATICAN_TALK, SATICAN_CALLS, MENTOR_CANLI, MENTOR_PRIM, MENTOR_KPI, KATALOG,
}
# Temsilciye kişi kişi açılabilen ek sekmeler: ekip verisi göstermez, temsilci yine yalnız kendi verisini görür.
REP_EXTRA = frozenset({SATICAN_TALK})

# /api/finance/<ilk parça> → sekme. Listede olmayan uç (meta, şirketler,
# senkron, kart paylaşımı) finansta herhangi bir sekmesi olana açıktır.
FINANCE_API_TAB = {
    "overview": "genel",
    "decisions": "genel",
    "monthly": "gelir",
    "reserve": "genel",
    "seyir": "seyir",
    "alerts": "uyarilar",
    "flows": "akis",
    "transactions": "akis",
    "intercompany": "akis",
    "rules": "akis",
    "uncategorized": "akis",
    "platforms": "karlilik",
    "projection": "projeksiyon",
    "planned": "projeksiyon",
    "recurring": "projeksiyon",
    "snapshots": "bilanco",
    "snapshot-lines": "bilanco",
    "loans": "bilanco",
    "tax": "vergi",
    "tax-settings": "vergi",
    "wallets": "vergi",
    "payroll": "personel",
    "compass": "personel",
    "accounts": "hesaplar",
    "tr-bills": "hesaplar",
    "parasut": "hesaplar",
}


def effective(role: str, perms: Iterable[str] | None, *, main_admin: bool = False, legacy_finance: bool = False) -> frozenset[str]:
    """Kişinin görebildiği sekmeler (+ kullanıcı yönetimi)."""
    if main_admin:
        return EVERYTHING
    if role == "rep":
        return REP_TABS | (frozenset(perms or ()) & REP_EXTRA)
    if perms is None:
        return SALES | {USERS} | (FINANCE if legacy_finance else frozenset())
    perms = set(perms)
    if FULL in perms:
        return EVERYTHING
    return frozenset(perms & ALL_TABS)


def clean(perms: Iterable[str]) -> list[str]:
    """Panelden gelen seçimi doğrular: ["*"] ya da bilinen sekmeler (sıralı)."""
    chosen = set(perms)
    if FULL in chosen:
        return [FULL]
    unknown = chosen - ALL_TABS
    if unknown:
        raise ValueError(f"Bilinmeyen sekme: {', '.join(sorted(unknown))}")
    if not chosen:
        raise ValueError("En az bir sekme seçin")
    return sorted(chosen)


def clean_rep(perms: Iterable[str] | None) -> list[str] | None:
    """Temsilcinin ek sekmeleri: yalnız REP_EXTRA'dakiler; hiç yoksa None (eski temsilci kaydı gibi)."""
    chosen = set(perms or ())
    unknown = chosen - REP_EXTRA
    if unknown:
        raise ValueError(f"Temsilciye açılamaz: {', '.join(sorted(unknown))}")
    return sorted(chosen) or None


def can_grant(granter: frozenset[str], wanted: frozenset[str]) -> bool:
    """Kimse sahip olmadığı sekmeyi başkasına veremez."""
    return wanted <= granter


def finance_tab_for(path: str) -> str | None:
    """/api/finance/payroll/3 → "finans/personel"; sekmeye bağlı değilse None."""
    if path == "/api/finance-summary":  # Genel'deki sabah özeti
        return "finans/genel"
    rest = path.split("/api/finance/", 1)
    if len(rest) != 2:
        return None
    tab = FINANCE_API_TAB.get(rest[1].split("/", 1)[0])
    return f"finans/{tab}" if tab else None


def has_sales(perms: frozenset[str]) -> bool:
    return bool(perms & SALES)


def has_finance(perms: frozenset[str]) -> bool:
    return bool(perms & FINANCE)
