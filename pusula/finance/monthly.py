"""Gelir tablosu (Genel'deki kart): çok adımlı, şirket bazında (LLC, TR, GmbH) ve konsolide, dolar.

Hasılat → satışların maliyeti → brüt kâr → faaliyet giderleri (niteliğe göre) ve amortisman →
faaliyet kârı → finansman → vergi öncesi kâr → vergi (her şirketin kendi oranıyla) → net kâr.
FAVÖK bilgi satırıdır (faaliyet kârı + amortisman).

Hasılat
- Hizmet satışları: CRM'de kazanılan satışlar (Premium, Plus, Re-Co, Kamp, danışmanlık) TR'nin,
  satış gününe göre, TL → USD o günün kuruyla. Yurt dışı hizmet satışı bankadaki "Satış" girişinden, girişin şirketinde.
  Girişimcinin dolar cüzdanından kesilen hizmet bedeli (Re-Co çoğunlukla böyle ödenir) CRM'de TR satışıdır ama
  parası LLC'de: TR'den LLC'ye taşınır (wallet_services.py).
- Platform ürün satışları (brüt, kargo gibi): Rexven cüzdanlarından satıcıdan alınan ürün, tasarım ve hediye
  paketi bedeli; üretici cüzdanına yazılan (üreticiye borcumuz) satışların maliyetinde. Trendyol (TL cüzdanlar)
  TR'nin, kalanı LLC'nin.
- Rexven mağazaları satışları (brüt): Trendyol hakedişi TR'nin, Amazon hakedişi GmbH'nin; mağaza üretim
  ve kargo maliyeti satışların maliyetinde.
- Kargo hizmet geliri (brüt): satıcıdan kesilen kargo; etiket maliyeti satışların maliyetinde. Etiketi
  ödeyen şirkete (DHL → GmbH) maliyet payıyla bölünür. Etiket dökümünün bittiği günden sonrası son
  30 günün oranıyla tahmin edilir.
- Affiliate gelirleri bankadan, girişin şirketinde; Clemta komisyonu tahakkukla, şirketin açıldığı ayda
  (clemta.py), Clemta'nın ödemesi gelir değil alacağın tahsilatı. Diğer giriş faaliyet kârından önce
  "diğer faaliyet geliri".

Hasılattan düşenler: satış iadeleri ve devlete aktarılan KDV (KDV1, KDV2) → net hasılat.

Faaliyet giderleri (tahakkuk): kapanan ayda bankadan çıkan işletme giderleri, ödeyen şirkette (maaş ayın
sonunda ödendiği için ödeme ile hak ediş aynı ay). Süren ayda sabit giderler geçen günlerin payıyla en az
beklenen tutar kadar yazılır: personel listesinin işveren maliyeti ve biten ayın düzenli ödemeleri, şirket
başına (Fazla nakit kartıyla aynı hesap). Üretici, tedarikçi ve kargo ödemeleri platform kalemlerinin içinde,
cüzdan yüklemeleri gelir değil; aktarımlar hariç. Personel avansı alacaktır, gider sayılmaz.
Net maaş, SGK ve stopaj personel gideridir; ödenen kurumlar / geçici vergi gider değil, tahmini vergiye dahildir.

Şirket sütunları her şirketi ayrı şirket gibi gösterir: LLC'nin TR ve GmbH'ye ödediği hizmet faturaları
(analytics.SERVICE_FLOWS) kesen şirkette hasılat, LLC'de faaliyet gideri; tutar alan tarafın banka kaydından.
Konsolide grubu tek şirket sayar: bu gelir ve gider elenir (satırların konsolidesi sıfır, ara toplamlardan düşer).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import psycopg

from pusula.finance import analytics, clemta, memberships, platforms, reserve, store, tax, wallet_services
from pusula.finance.fx import FxTable, load_fx
from pusula.finance.payroll import month_days

ZERO = Decimal("0")
# Platform marjının içinde ya da gelir sayılmayan banka kalemleri; personel avansı alacaktır (196)
NOT_EXPENSE = frozenset({"cuzdan", "cuzdan_iade", "uretici", "kargo", "personel_avans"})
# Hizmet ücreti iadesi gider değil, hizmet gelirinden düşer
SERVICE_REFUND = "hizmet_iade"
OTHER_INCOME = frozenset({"diger_gir"})
# Clemta (Startup Law Consultancy), Mercury referans bonusları, Kittl
AFFILIATE = "affiliate"
SERVICE_BANK = "satis"
WON_STAGE = "Kapandı Kazanıldı"
# CRM paketleri → gelir satırı (eşleşmeyen: Danışmanlık ve diğer)
PACKAGE_GROUP = {
    "Rexven-Premium": "Premium",
    "Rexven-Premium-Kamp": "Premium",
    "Plustan- Premium-Geçiş": "Premium",
    "Rexven-Plus": "Plus",
    "Re-Co-Premium": "Re-Co (yenileme)",
    "Kamp": "Kamp",
}
SERVICE_ORDER = ("Premium", "Plus", "Re-Co (yenileme)", "Kamp", "Danışmanlık ve diğer")
KARGO_RATIO_DAYS = 30
# Karşı tarafı kendi şirketimiz olan çıkış (eşi henüz bağlanmamış hesaplar arası aktarım) gider değildir
OWN_NAME = "rexven"
UNCATEGORIZED = "Kategorisiz (sınıflandırılmalı)"
REFUNDS = "Satış iadeleri"
# Devlete aktarılan KDV hasılattan düşer; kurumlar / geçici vergi tahmini vergide
VAT_CATEGORIES = frozenset({"kdv1", "kdv2"})
PERSONNEL = "Personel"
# Faaliyet giderleri grupları (sırasıyla); listede olmayan kategori Genel yönetim'e girer
EXPENSE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (PERSONNEL, ("maas", "sgk", "stopaj", "ortak", "yuklenici", "personel_yan")),
    ("Ofis ve işletme", ("kira", "ofis_fatura", "telekom", "mutfak", "depo", "arac")),
    ("Yazılım", ("yazilim",)),
    ("Pazarlama", ("reklam",)),
)
PERSONNEL_KEYS = EXPENSE_GROUPS[0][1]
GENERAL = "Genel yönetim"
# Demirbaş gider değil, duran varlık: bu kadar aya eşit yayılır (amortisman)
ASSET = "demirbas"
DEPRECIATION_MONTHS = 36
FINANCE = frozenset({"banka"})
# Ana şirket (platform ve kalan her şey); CRM'deki TL hizmet satışları TR'nin
MAIN = "llc"
SERVICE_COMPANY = "tr"
# Girşimci tarafında platform → cüzdanın şirketi (Trendyol TL cüzdanları TR'de)
PLATFORM_COMPANY = {"trendyol": "tr"}
# Kargo firması → etiketi ödeyen şirket
CARRIER_COMPANY = {"dhl": "gmbh", "shipink": "tr"}
# Gelir vergisi: LLC kendi vergi yapısından; TR kurumlar %25; GmbH kurumlar + dayanışma + ticaret ≈ %30
INCOME_TAX_RATE = {"tr": Decimal("0.25"), "gmbh": Decimal("0.30")}
# Hasılat ve satışların maliyeti kalemleri (şirket başına tutarlar, maliyetler artı işaretli)
REVENUE = ("hizmet", "urun_satis", "magaza", "kargo_gelir", "affiliate", "ic_gelir")
COST_OF_SALES = ("uretici_maliyet", "magaza_maliyet", "magaza_kargo", "kargo_maliyet")


def month_bounds(month: date, today: date) -> tuple[date, date, bool]:
    a = month.replace(day=1)
    last = (a.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    b = min(last, today)
    return a, b, b < last


def _usd(fx: FxTable, amount: Decimal, cur: str, d: date) -> Decimal:
    return amount if cur == "USD" else fx.to_usd(amount, cur, d)


def service_sales(conn: psycopg.Connection, fx: FxTable, a: date, b: date) -> list[dict[str, Any]]:
    from pusula.config import get_org_id

    rows = conn.execute(
        "SELECT package, closing_date, amount FROM deal_packages WHERE org_id = %s AND stage = %s AND closing_date BETWEEN %s AND %s",
        (get_org_id(), WON_STAGE, a, b),
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for package, d, amount in rows:
        name = PACKAGE_GROUP.get((package or "").strip(), "Danışmanlık ve diğer")
        r = out.setdefault(name, {"ad": name, "adet": 0, "tl": ZERO, "usd": ZERO})
        r["adet"] += 1
        r["tl"] += Decimal(amount or 0)
        r["usd"] += _usd(fx, Decimal(amount or 0), "TRY", d)
    return [out[k] for k in SERVICE_ORDER if k in out]


def kargo_cost(
    conn: psycopg.Connection, fx: FxTable, a: date, b: date
) -> tuple[dict[str, Decimal], date | None, Decimal | None, Decimal]:
    """Etiket maliyeti (dolar, etiketi ödeyen şirket başına) ve dökümün son günü; döküm b'den önce bitiyorsa
    kalan günlerin tahmini için son KARGO_RATIO_DAYS günün maliyet / satıcıdan kesilen oranı. Döküm
    başlamadan önceki günlerde etiket yok: maliyet taşıyıcılara bankadan yapılan kargo ödemeleri (ödeyen
    şirkette); dördüncü değer bu banka payı."""
    conn.execute(platforms.ORDER_SQL)
    first, last = conn.execute(
        "SELECT min((ordered_at AT TIME ZONE 'Europe/Istanbul')::date), max((ordered_at AT TIME ZONE 'Europe/Istanbul')::date)"
        " FROM fin_shipping_labels"
    ).fetchone() or (None, None)
    dump_end = last
    cost: dict[str, Decimal] = defaultdict(Decimal)
    bank = ZERO
    bank_until = min(b, first - timedelta(days=1)) if first else b
    if a <= bank_until:
        for company, d, cur, amount in conn.execute(
            "SELECT company_id, booked_at::date, currency, -amount FROM fin_transactions"
            " WHERE category_id = %s AND booked_at >= %s AND booked_at < %s",
            (platforms.KARGO_CATEGORY, a, bank_until + timedelta(days=1)),
        ).fetchall():
            v = _usd(fx, Decimal(amount), cur, d)
            cost[company or MAIN] += v
            bank += v
    for carrier, d, amount in conn.execute(
        """
        SELECT carrier, (ordered_at AT TIME ZONE 'Europe/Istanbul')::date, sum(cost) FROM fin_shipping_labels
        WHERE (ordered_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %s AND %s GROUP BY 1, 2
        """,
        (a, b),
    ).fetchall():
        cost[CARRIER_COMPANY.get(carrier, MAIN)] += _usd(fx, Decimal(amount), platforms.LABEL_CURRENCY.get(carrier, "USD"), d)
    ratio = None
    if dump_end and dump_end < b:
        r0 = dump_end - timedelta(days=KARGO_RATIO_DAYS - 1)
        labels = conn.execute(
            "SELECT coalesce(sum(cost), 0) FROM fin_shipping_labels WHERE carrier <> ALL(%s)"
            " AND (ordered_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %s AND %s",
            (list(platforms.LABEL_CURRENCY), r0, dump_end),
        ).fetchone()[0]
        # Döküm kendi mağazanın etiketlerini de içerir: oran iki kanalın kargo ücretiyle
        gelir = conn.execute(
            "SELECT coalesce(sum(amount), 0) FROM fin_platform_days WHERE metric = 'kargo_gelir'"
            " AND currency = 'USD' AND day BETWEEN %s AND %s",
            (r0, dump_end),
        ).fetchone()[0]
        ratio = Decimal(labels) / Decimal(gelir) if gelir else None
    return dict(cost), dump_end, ratio, bank


def _split(total: Decimal, weights: dict[str, Decimal]) -> dict[str, Decimal]:
    """Tutarı ağırlık payıyla şirketlere böler; ağırlık yoksa tamamı ana şirkette."""
    base = sum(weights.values(), ZERO)
    if not base:
        return {MAIN: total}
    return {c: total * w / base for c, w in weights.items()}


def subtotals(p: dict[str, dict[str, Decimal]], companies: list[str]) -> dict[str, dict[str, Decimal]]:
    """Çok adımlı ara toplamlar, şirket başına. p: kalem → şirket → tutar (maliyetler artı işaretli)."""

    def s(keys: tuple[str, ...], c: str) -> Decimal:
        return sum((p.get(k, {}).get(c, ZERO) for k in keys), ZERO)

    out: dict[str, dict[str, Decimal]] = defaultdict(dict)
    for c in companies:
        gross = s(REVENUE, c)
        net = gross - s(("indirim",), c)
        gp = net - s(COST_OF_SALES, c)
        operating = gp - s(("faaliyet", "ic_gider", "amortisman"), c) + s(("diger_gelir",), c)
        pretax = operating - s(("finansman",), c)
        out["brut_hasilat"][c] = gross
        out["net_hasilat"][c] = net
        out["smm"][c] = s(COST_OF_SALES, c)
        out["brut_kar"][c] = gp
        out["faaliyet_kari"][c] = operating
        out["favok"][c] = operating + s(("amortisman",), c)
        out["vergi_oncesi"][c] = pretax
        out["net_kar"][c] = pretax - s(("vergi",), c)
    return out


def _txt(v: Decimal) -> str:
    return f"${round(v):,}".replace(",", ".")


def _rate(v: Decimal) -> str:
    return f"%{float(v) * 100:.1f}".replace(".0", "").replace(".", ",")


def _pct(v: Decimal, base: Decimal) -> str:
    return _rate(v / base) if base else "—"


# Satırın verisi ilk nereden geliyor (panelde sağ tık); ara toplamlar hesaplanır
LINE_SOURCE = {
    "Hizmet satışları": "CRM (Zoho) kazanılan satışlar + yurt dışı banka girişleri (Satış kategorisi)",
    "Cüzdandan ödenen hizmet": "Rexven cüzdan hareketleri (iç API): girişimci cüzdanından kesilen hizmet bedeli",
    "Yurt dışı hizmet satışı (banka)": "Banka hareketleri (Mercury, Wise, Revolut, Commerzbank API): Satış kategorisi",
    "Yıllık üyelik ve LLC hizmetleri": "Banka hareketleri: üyelik hesabına gelen ödemeler",
    "Hizmet satış iadesi": "Banka hareketleri: Hizmet iadesi kategorisi",
    "Platform ürün satışları": "Rexven cüzdan hareketleri (iç API): satıcıdan alınan ürün, tasarım, hediye paketi",
    "Rexven mağazaları satışları": "Rexven cüzdan hareketleri: Trendyol ve Amazon mağaza hakedişi düzeltmeleri",
    "Kargo hizmet geliri": "Rexven cüzdan hareketleri: satıcıdan kesilen kargo",
    "Affiliate gelirleri": "Banka hareketleri (Affiliate kategorisi) + Clemta tahakkuku",
    "Clemta komisyonu (tahakkuk)": "Clemta API: açılan şirketler × komisyon oranı",
    "Diğer affiliate": "Banka hareketleri: Affiliate kategorisi",
    "Satış iadeleri": "Banka hareketleri: giriş türündeki kategoriye çıkış",
    "Üretici maliyeti": "Rexven cüzdan hareketleri: üretici cüzdanına yazılan",
    "Mağaza ürün maliyeti": "Rexven cüzdan hareketleri: mağaza siparişlerinin üretim maliyeti",
    "Mağaza kargo maliyeti": "Kargo etiket dökümü (Rexven) + firma dökümü oranı",
    "Kargo etiket maliyeti": "Kargo etiket dökümü (Rexven); döküm sonrası son 30 günün oranıyla tahmin",
    "Amortisman": "Banka hareketleri: Demirbaş kategorisi, 36 aya yayılır",
    "Şirketler arası hizmet geliri": "Banka hareketleri: TR / GmbH hesabına LLC'den gelen şirketler arası havale (fatura ödemesi)",
    "Şirketler arası hizmet alımı": "Banka hareketleri: aynı havaleler, alan tarafın tutarıyla LLC'de gider",
    "Diğer faaliyet gelirleri": "Banka hareketleri: Diğer giriş kategorisi",
    "Finansman giderleri": "Banka hareketleri: Banka komisyonu kategorisi",
    "Gelir vergisi (tahmini)": "Pusula hesabı: dönem kârı × şirketin oranı (Vergi sekmesi ayarları)",
}


def line_source(ad: str, tur: str, level: int, parent: str | None) -> str:
    if tur in ("ara", "son", "bilgi"):
        return "Pusula hesabı: üstteki satırlardan"
    if ad in LINE_SOURCE:
        return LINE_SOURCE[ad]
    if parent == "Hizmet satışları":
        return "CRM (Zoho): Kapandı Kazanıldı aşamasındaki satışlar, satış gününün kuruyla"
    if ad == "Bu ayın birikmiş personel gideri":
        return "Tahakkuk: personel listesi / bankadan maaş ödemesinin yıl ortalaması, geçen gün payıyla"
    if ad.startswith("KDV") or ad.lower().startswith("kdv"):
        return "Banka hareketleri: KDV ödemesi kategorisi"
    return "Banka hareketleri: gider kategorisi (ödeyen şirkette); süren ayda sabit gider tahakkuku"


def statement(
    p: dict[str, dict[str, Decimal]],
    companies: list[str],
    services: list[dict[str, Any]],
    deductions: dict[str, dict[str, Decimal]],
    groups: list[dict[str, Any]],
    notes: dict[str, str],
) -> list[dict[str, Any]]:
    """Gelir tablosunun satırları: her satırda şirket başına tutar ve konsolide toplam (giderler eksi).

    tur: baslik (tutarsız bölüm adı) · satir · ara (ara toplam) · son (net kâr) · bilgi (FAVÖK).
    git: satıra tıklanınca açılacak liste ("akis:<kategori>:<in|out>" ya da "karlilik")."""
    sub = subtotals(p, companies)
    # Konsolide: şirketler arası hizmet geliri elenir (gideri faaliyet kârında zaten karşılar)
    ic = sum(p.get("ic_gelir", {}).values(), ZERO)
    net = sum(sub["net_hasilat"].values(), ZERO) - ic
    lines: list[dict[str, Any]] = []
    parent: list[str | None] = [None]

    def add(
        ad: str, vals: dict[str, Decimal], tur: str = "satir", note: str = "", level: int = 0,
        git: str | None = None, sign: int = 1, elim: Decimal | None = None,
    ) -> None:
        values = {c: sign * vals.get(c, ZERO) or ZERO for c in companies}
        total = sum(values.values(), ZERO) if elim is None else sum(values.values(), ZERO) - elim
        if tur == "satir" and not any(values.values()):
            return
        if not level:
            parent[0] = ad
        lines.append({
            "ad": ad, "not": note, "tur": tur, "seviye": level, "git": git,
            "sirket": {c: float(round(v, 2)) for c, v in values.items()}, "toplam": float(round(total, 2)),
            "kaynak": line_source(ad, tur, level, parent[0] if level else None),
        })

    def head(ad: str) -> None:
        lines.append({"ad": ad, "not": "", "tur": "baslik", "seviye": 0, "git": None, "sirket": {}, "toplam": None, "kaynak": ""})

    def margin(key: str) -> str:
        return f"marj {_pct(sum(sub[key].values(), ZERO) - (ic if key == 'brut_kar' else ZERO), net)}"

    head("Hasılat")
    add("Hizmet satışları", p["hizmet"], note="CRM'de kazanılan satış ve yurt dışı banka girişi")
    for r in services:
        add(r["ad"], {SERVICE_COMPANY: r["usd"]}, note=f"{r['adet']} satış · {r['tl_txt']}", level=1)
    add("Cüzdandan ödenen hizmet", p["cuzdan_hizmet"], note=notes.get("cuzdan_hizmet", ""), level=1)
    add("Yurt dışı hizmet satışı (banka)", p["yurtdisi"], level=1, git="akis:satis:in")
    add("Yıllık üyelik ve LLC hizmetleri", p.get("uyelik", {}), note="girişimci LLC'lerinin annual report, vergi beyanı, kuruluş ücreti", level=1, git="akis:satis:in")
    add("Hizmet satış iadesi", p["hizmet_iade"], level=1, git="akis:hizmet_iade:out", sign=-1)
    add("Platform ürün satışları", p["urun_satis"], note="satıcıdan alınan ürün, tasarım, hediye paketi", git="karlilik")
    add("Rexven mağazaları satışları", p["magaza"], note="Trendyol ve Amazon hakedişi", git="karlilik")
    add("Kargo hizmet geliri", p["kargo_gelir"], note="satıcıdan kesilen kargo", git="karlilik")
    if any(p.get("clemta", {}).values()):
        add("Affiliate gelirleri", p["affiliate"])
        add("Clemta komisyonu (tahakkuk)", p["clemta"], note=notes.get("clemta", ""), level=1)
        add("Diğer affiliate", p.get("affiliate_banka", {}), note="Mercury referans, Kittl", level=1, git="akis:affiliate:in")
    else:
        add("Affiliate gelirleri", p["affiliate"], note="Clemta, Mercury referans, Kittl", git="akis:affiliate:in")
    add("Şirketler arası hizmet geliri", p.get("ic_gelir", {}), note="LLC'ye kesilen fatura · konsolidede elenir", elim=ic)
    add("Brüt hasılat", sub["brut_hasilat"], tur="ara", elim=ic)
    for name, vals in deductions.items():
        add(name, vals, sign=-1)
    add("Net hasılat", sub["net_hasilat"], tur="ara", elim=ic)

    head("Satışların maliyeti")
    add("Üretici maliyeti", p["uretici_maliyet"], note="üretici cüzdanına yazılan", git="karlilik", sign=-1)
    add("Mağaza ürün maliyeti", p["magaza_maliyet"], note="üretim, tasarım, hediye paketi", git="karlilik", sign=-1)
    add("Mağaza kargo maliyeti", p["magaza_kargo"], git="karlilik", sign=-1)
    add("Kargo etiket maliyeti", p["kargo_maliyet"], note=notes.get("kargo", ""), git="karlilik", sign=-1)
    add("Brüt kâr", sub["brut_kar"], tur="ara", note=margin("brut_kar"), elim=ic)

    head("Faaliyet giderleri")
    for g in groups:
        add(g["ad"], g["sirket"], sign=-1)
        for r in g["satirlar"]:
            git = f"akis:{r['id']}:out" if r["id"] else None
            add(r["ad"], r["sirket"], note=r["not"], level=1, git=git, sign=-1)
    add("Şirketler arası hizmet alımı", p.get("ic_gider", {}), note="TR ve GmbH faturaları · konsolidede elenir", sign=-1, elim=-ic)
    add("Amortisman", p["amortisman"], note="demirbaş alımları 3 yıla yayılır", git="akis:demirbas:out", sign=-1)
    add("Diğer faaliyet gelirleri", p["diger_gelir"], note="diğer giriş", git="akis:diger_gir:in")
    add("Faaliyet kârı", sub["faaliyet_kari"], tur="ara", note=margin("faaliyet_kari"))

    add("Finansman giderleri", p["finansman"], note="banka komisyonu", git="akis:banka:out", sign=-1)
    add("Vergi öncesi kâr", sub["vergi_oncesi"], tur="ara")
    add("Gelir vergisi (tahmini)", p["vergi"], note=notes.get("vergi", ""), sign=-1)
    add("Net kâr", sub["net_kar"], tur="son", note=f"net {margin('net_kar')}")
    add("FAVÖK", sub["favok"], tur="bilgi", note=f"faaliyet kârı + amortisman · {margin('favok')}")
    return lines


def outline(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tablonun açılır düzeni (panel ve Cliq görseli aynı kural): her satıra 'bolum' (ait olduğu bölüm
    başlığının sırası) ve 'ust' (alt kırılımın ana satırı) eklenir. Bölüm, başlıktan ilk ara toplama kadar
    sürer; sonrasındaki satırlar (KDV, finansman, vergi) her zaman görünür. Başlığa 'ozet' yazılır: bölümün
    ana satırlarının toplamı, hemen arkasındaki ara toplamla aynıysa (Hasılat → Brüt hasılat) yazılmaz."""
    out = [dict(line, bolum=None, ust=None, alt=False, ozet=None) for line in lines]
    sec = parent = None
    for i, line in enumerate(out):
        if line["tur"] == "baslik":
            sec, parent = i, None
        elif line["tur"] != "satir":
            sec = parent = None
        elif line["seviye"]:
            line["bolum"], line["ust"] = sec, parent
            if parent is not None:
                out[parent]["alt"] = True
        else:
            line["bolum"], parent = sec, i
    for i, head in enumerate(out):
        if head["tur"] != "baslik":
            continue
        rows = [line for line in out if line["bolum"] == i and line["ust"] is None]
        after = next((line for line in out[i + 1:] if line["tur"] != "satir"), None)
        total = round(sum(line["toplam"] for line in rows), 2)
        if rows and not (after and after["tur"] == "ara" and abs(after["toplam"] - total) < 1):
            companies = {c for line in rows for c in line["sirket"]}
            head["ozet"] = {"sirket": {c: round(sum(line["sirket"].get(c, 0.0) for line in rows), 2) for c in companies}, "toplam": total}
    return out


def _merge_groups(by_company: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Şirket başına gider gruplarını tek listede birleştirir: grup ve satır başına şirket tutarları."""
    order = [name for name, _ in EXPENSE_GROUPS] + [GENERAL]
    merged: dict[str, dict[str, Any]] = {}
    for c, groups in by_company.items():
        for g in groups:
            mg = merged.setdefault(g["ad"], {"ad": g["ad"], "sirket": defaultdict(Decimal), "rows": {}})
            mg["sirket"][c] += g["usd"]
            for r in g["satirlar"]:
                mr = mg["rows"].setdefault(r["ad"], {"ad": r["ad"], "id": r["id"], "sirket": defaultdict(Decimal), "tahmini": ZERO})
                mr["sirket"][c] += r["usd"]
                mr["tahmini"] += r["tahmini"]
    out = []
    for name in order:
        if name not in merged:
            continue
        mg = merged[name]
        rows = sorted(mg["rows"].values(), key=lambda r: -sum(r["sirket"].values(), ZERO))
        for r in rows:
            total = sum(r["sirket"].values(), ZERO)
            r["not"] = "" if not r["tahmini"] else ("tahmini" if r["tahmini"] == total else f"{_txt(r['tahmini'])} tahmini")
        out.append({"ad": name, "sirket": dict(mg["sirket"]), "satirlar": rows})
    return out


def period_months(months: list[date], b: date) -> Decimal:
    """Dönemin ay sayısı; süren ay geçen günlerin payıyla."""
    last = months[-1]
    tail = Decimal(b.day) / Decimal(month_days(b)) if b.replace(day=1) == last else Decimal(1)
    return Decimal(len(months) - 1) + tail


def company_tax(conn: psycopg.Connection, company: str, pretax: Decimal, months: Decimal = Decimal(1)) -> tuple[Decimal, Decimal]:
    """Şirketin tahmini gelir vergisi ve oranı: LLC vergi yapısının etkin oranı (dönem kârı yıllığa çevrilir),
    diğerleri yasal oran."""
    if pretax <= 0:
        return ZERO, ZERO
    if company == MAIN:
        rate = tax_rate(store.load_tax_settings(conn, MAIN), pretax * 12 / max(months, Decimal(1)))
    else:
        rate = INCOME_TAX_RATE.get(company, ZERO)
    return pretax * rate, rate


def month_result(conn: psycopg.Connection, fx: FxTable, month: date, today: date) -> dict[str, Any]:
    return period_result(conn, fx, month, month, today)


def months_between(first: date, last: date) -> list[date]:
    """first ve last ayları dahil, ay başları."""
    out, m = [], first.replace(day=1)
    while m <= last:
        out.append(m)
        m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def period_result(conn: psycopg.Connection, fx: FxTable, first: date, last: date, today: date) -> dict[str, Any]:
    """first ayının başından last ayının sonuna (süren ayda bugüne) gelir tablosu. Tarih aralığı alan
    kalemler tek seferde; süren ayın tahakkuku yalnız o ayın ödemeleriyle, amortisman ay ay, vergi dönemin
    toplam kârına (LLC oranı yıllığa çevrilerek)."""
    months = months_between(first, last)
    a = months[0]
    _, b, ongoing = month_bounds(months[-1], today)
    companies = store.load_companies(conn)
    cos = [c.id for c in companies]
    p: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))

    # --- hizmet satışları ---
    services = service_sales(conn, fx, a, b)
    txs = store.load_transactions(conn, a, b)
    kinds = analytics.category_kinds(store.load_categories(conn))
    names = {c.id: c.name for c in store.load_categories(conn)}
    live = [t for t in txs if not analytics.is_transfer(t, kinds)]
    # Kardeş şirkete ödenen hizmet faturası: alan tarafın kaydı, kesende gelir, ödeyende gider
    for t in txs:
        if t.amount > 0 and analytics.is_intercompany_service(t):
            v = _usd(fx, t.amount, t.currency, t.booked_at)
            p["ic_gelir"][t.company_id] += v
            p["ic_gider"][t.counterparty_company_id] += v
    book = clemta.load_book(conn)
    member_accounts = memberships.accounts(store.load_accounts(conn))
    tr_cash = ZERO
    for t in live:
        if t.amount <= 0 and t.category_id != SERVICE_REFUND:
            continue
        v = _usd(fx, t.amount, t.currency, t.booked_at)
        if t.category_id == SERVICE_BANK:
            if t.currency == "TRY":
                tr_cash += v
            # Kendi mağazanın platform hakedişi (Amazon → GmbH) hizmet satışı değil, mağaza satışında
            elif memberships.is_membership(t, member_accounts):
                p["uyelik"][t.company_id] += v
            elif not platforms.is_own_store_payout(t.company_id, t.amount, t.description, t.counterparty):
                p["yurtdisi"][t.company_id] += v
        elif t.category_id == SERVICE_REFUND:
            p["hizmet_iade"][t.company_id] -= v
        elif t.category_id in OTHER_INCOME:
            p["diger_gelir"][t.company_id] += v
        elif t.category_id == AFFILIATE:
            # Clemta ödemesi tahakkuk eden alacağın tahsilatı, gelir açılış ayında yazılır
            if book.active and clemta.is_payout(t.company_id, t.description, t.counterparty):
                continue
            p["affiliate_banka"][t.company_id] += v
    clemta_n, clemta_usd = book.earned(a, b)
    if clemta_usd:
        p["clemta"][clemta.COMPANY] += clemta_usd
    for c in {*p["affiliate_banka"], *p["clemta"]}:
        p["affiliate"][c] = p["affiliate_banka"][c] + p["clemta"][c]
    p["hizmet"][SERVICE_COMPANY] += sum((r["usd"] for r in services), ZERO)
    wallet_n, wallet_usd = wallet_services.usd(conn, fx, a, b)
    if wallet_usd:
        p["cuzdan_hizmet"][MAIN] += wallet_usd
        p["cuzdan_hizmet"][SERVICE_COMPANY] -= wallet_usd
        p["hizmet"][MAIN] += wallet_usd
        p["hizmet"][SERVICE_COMPANY] -= wallet_usd
    for c in cos:
        p["hizmet"][c] += p["yurtdisi"][c] + p["uyelik"][c] - p["hizmet_iade"][c]

    # --- platform (Rexven cüzdanları): ürün, mağaza ve kargo brüt; maliyetleri satışların maliyetinde ---
    scr = platforms.screen(conn, fx, a, b, platforms.PLATFORMS, today, light=True)
    kargo_gelir = ZERO
    store_kargo_base: dict[str, Decimal] = defaultdict(Decimal)
    for r in scr["months"]:
        def g(k: str, r: dict[str, Any] = r) -> Decimal:
            return Decimal(r.get(f"{k}_usd") or 0)

        side = PLATFORM_COMPANY.get(r["platform"], MAIN)
        shop = platforms.OWN_STORE_PAYOUTS.get(r["platform"], (MAIN,))[0]
        # Cüzdan dışı kalemler: kendi mağazanınki mağazaya, girişimci tarafındaki tek seferlikler ürün satışına;
        # aylık olanlar (Trendyol personeli) bankadan maaş olarak zaten giderde, ikinci kez düşülmez
        p["urun_satis"][side] += sum((g(f"{x}_satis") for x in ("urun", "tasarim", "hediye")), ZERO) + (
            g("duzeltme") - g("duzeltme_magaza") - g("duzeltme_aylik")
        )
        p["uretici_maliyet"][side] += sum((g(f"{x}_maliyet") for x in ("urun", "tasarim", "hediye")), ZERO)
        p["magaza"][shop] += g("duzeltme_magaza")
        p["magaza_maliyet"][shop] += sum((g(f"magaza_{x}_maliyet") for x in ("urun", "tasarim", "hediye")), ZERO)
        kargo_gelir += g("kargo_gelir")
        store_kargo_base[shop] += g("magaza_kargo_gelir")
    cost_by, dump_end, ratio, kargo_banka = kargo_cost(conn, fx, a, b)
    cost = sum(cost_by.values(), ZERO)
    tahmin = ZERO
    if ratio is not None and dump_end is not None:
        rest = conn.execute(
            "SELECT coalesce(sum(amount), 0) FROM fin_platform_days WHERE metric = 'kargo_gelir' AND kanal = 'girisimci'"
            " AND currency = 'USD' AND day BETWEEN %s AND %s",
            (max(a, dump_end + timedelta(days=1)), b),
        ).fetchone()[0]
        tahmin = Decimal(rest) * ratio
    # Kendi mağazanın etiketleri: döküm içinde kargo ücreti payıyla, sonrası orana göre; kargodan mağazaya geçer
    store_kargo = dump_part = ZERO
    if dump_end is not None:
        in_dump = conn.execute(
            "SELECT coalesce(sum(amount) FILTER (WHERE kanal = 'magaza'), 0), coalesce(sum(amount), 0) FROM fin_platform_days"
            " WHERE metric = 'kargo_gelir' AND currency = 'USD' AND day BETWEEN %s AND %s",
            (a, min(b, dump_end)),
        ).fetchone()
        if in_dump[1]:
            dump_part = cost * Decimal(in_dump[0]) / Decimal(in_dump[1])
            store_kargo += dump_part
        if ratio is not None:
            after = conn.execute(
                "SELECT coalesce(sum(amount), 0) FROM fin_platform_days WHERE metric = 'kargo_gelir' AND kanal = 'magaza'"
                " AND currency = 'USD' AND day BETWEEN %s AND %s",
                (max(a, dump_end + timedelta(days=1)), b),
            ).fetchone()[0]
            store_kargo += Decimal(after) * ratio
    # Tahmin yalnız girişimci kargosunu kapsar; mağazanın döküm sonrası payı etiket toplamında yok
    kargo_maliyet = cost - dump_part + tahmin
    # Kargo geliri ve etiket maliyeti etiketi ödeyen şirkete maliyet payıyla; mağaza kargosu mağazanın şirketine
    for c, v in _split(kargo_gelir, cost_by).items():
        p["kargo_gelir"][c] += v
    for c, v in _split(kargo_maliyet, cost_by).items():
        p["kargo_maliyet"][c] += v
    for c, v in _split(store_kargo, dict(store_kargo_base)).items():
        p["magaza_kargo"][c] += v

    # --- giderler (kategori anahtarıyla, ödeyen şirkette) ---
    paid, deductions, paid_tax, loose = expenses(live, fx, kinds, names, cos)

    # Süren ay: sabit giderler geçen günlerin payıyla en az beklenen kadar (tahakkuk), şirket başına
    accrual: dict[str, dict[str, Decimal]] = {c: {} for c in cos}
    if ongoing:
        share = Decimal(b.day) / Decimal(month_days(b))
        current = b.replace(day=1)
        # Dönem birden çok aysa tahakkuk yalnız süren ayın ödemeleriyle karşılaştırılır
        paid_now = paid if current == a else expenses([t for t in live if t.booked_at >= current], fx, kinds, names, cos)[0]
        for c, costs in expected_costs(conn, current, cos).items():
            for key, monthly in costs.items():
                have = sum((paid_now[c][k] for k in PERSONNEL_KEYS), ZERO) if key == PERSONNEL else paid_now[c][key]
                if monthly * share > have:
                    accrual[c][key] = monthly * share - have
    by_company = {c: expense_groups(paid[c], accrual[c], names) for c in cos}
    groups = _merge_groups(by_company)
    for c in cos:
        p["faaliyet"][c] = sum((g["usd"] for g in by_company[c]), ZERO)
        p["finansman"][c] = sum((paid[c][k] for k in FINANCE), ZERO)
        p["indirim"][c] = sum((d[c] for d in deductions.values()), ZERO)
    for c, v in depreciation_for(conn, months, today).items():
        p["amortisman"][c if c in cos else MAIN] += v

    # --- vergi: her şirketin kendi kârına kendi oranıyla ---
    pre = subtotals(p, cos)["vergi_oncesi"]
    rates: dict[str, Decimal] = {}
    for c in cos:
        p["vergi"][c], rates[c] = company_tax(conn, c, pre[c], period_months(months, b))
    sub = subtotals(p, cos)
    settings = store.load_tax_settings(conn, MAIN)
    label = {c.id: c.name.replace("Rexven ", "") for c in companies}
    notes = {
        "kargo": "girişimci siparişlerinin etiketleri"
        + (f" · {round(kargo_banka):,} $ döküm öncesi banka ödemesi".replace(",", ".") if kargo_banka else "")
        + (f" · {dump_end.day}.{dump_end.month:02d} sonrası tahmin" if tahmin and dump_end else ""),
        "clemta": clemta.label(book, clemta_n),
        "vergi": " · ".join(
            f"{label[c]} {tax.STRUCTURE_LABEL[settings.structure] + ' ' if c == MAIN else ''}{_rate(rates[c])}"
            for c in cos if rates[c]
        ) or "kâr yok",
        "cuzdan_hizmet": f"{wallet_n} kesinti · CRM'de TR satışı, parası LLC'deki girişimci cüzdanından",
    }
    services_out = [{**r, "tl_txt": f"{round(r['tl']):,} TL".replace(",", ".")} for r in services]
    lines = statement(p, cos, services_out, deductions, groups, notes)

    def q(v: Decimal) -> float:
        return float(round(v, 2))

    def tot(key: str) -> Decimal:
        return sum(p[key].values(), ZERO) if key in p else sum(sub[key].values(), ZERO)

    pretax, profit = tot("vergi_oncesi"), tot("net_kar")
    # Konsolide özet rakamları: şirketler arası hizmet elenir
    ic = tot("ic_gelir")
    service_total = tot("hizmet")
    platform_total = tot("urun_satis") + tot("magaza") + tot("kargo_gelir")
    opex = tot("faaliyet")
    return {
        "month": months[-1].isoformat()[:7], "first_month": a.isoformat()[:7], "ay_sayisi": len(months),
        "from": a, "until": b, "devam": ongoing,
        "sirketler": [{"id": c.id, "ad": label[c.id], "ulke": c.country} for c in companies],
        "tablo": outline(lines),
        "hizmet": {
            "satirlar": [{"ad": r["ad"], "adet": r["adet"], "tl": q(r["tl"]), "usd": q(r["usd"])} for r in services],
            "yurtdisi": q(tot("yurtdisi")), "iade": q(tot("hizmet_iade")), "toplam": q(service_total), "tr_tahsilat": q(tr_cash),
            "cuzdan": q(wallet_usd),
            "uyelik": q(tot("uyelik")),
        },
        "platform": {
            "urun": q(tot("urun_satis") - tot("uretici_maliyet")), "magaza": q(tot("magaza") - tot("magaza_maliyet") - tot("magaza_kargo")),
            "kargo": q(kargo_gelir - kargo_maliyet), "toplam": q(platform_total),
            "kargo_gelir": q(kargo_gelir), "kargo_maliyet": q(kargo_maliyet), "kargo_tahmin": q(tahmin),
            "dokum_son": dump_end, "taranan": scr.get("scanned_until"),
        },
        "affiliate": q(tot("affiliate")),
        "clemta": {"adet": clemta_n, "usd": q(clemta_usd), "oran": q(book.rate or ZERO)},
        "diger_gelir": q(tot("diger_gelir")),
        "gelir": q(tot("brut_hasilat") - ic),
        "net_hasilat": q(tot("net_hasilat") - ic),
        "smm": q(tot("smm")),
        "brut_kar": q(tot("brut_kar") - ic),
        "faaliyet_gider": q(opex),
        "tahakkuk": q(sum((v for acc in accrual.values() for v in acc.values()), ZERO)),
        "favok": q(tot("favok")),
        "amortisman": q(tot("amortisman")),
        "faaliyet_kari": q(tot("faaliyet_kari")),
        "finansman": q(tot("finansman")),
        "vergi_oncesi": q(pretax),
        "vergi_orani": float(round(tot("vergi") / pretax, 4)) if pretax > 0 else 0.0,
        "vergi": q(tot("vergi")),
        "odenen_vergi": q(paid_tax),
        # gelirden net kâra kadar düşülen her şey (gelir − gider = kâr)
        "gider": q(tot("brut_hasilat") - ic + tot("diger_gelir") - profit),
        "kategorisiz": [{"ad": k, "usd": q(v)} for k, v in sorted(loose.items(), key=lambda kv: -kv[1])[:6]],
        "kar": q(profit),
        "kur_eksik": sorted(fx.missing),
    }


def expenses(
    live: list[Any], fx: FxTable, kinds: dict[str, str], names: dict[str, str], cos: list[str]
) -> tuple[dict[str, dict[str, Decimal]], dict[str, dict[str, Decimal]], Decimal, dict[str, Decimal]]:
    """Bankadan çıkan giderler: (şirket → kategori → USD, hasılattan düşenler, ödenen vergi, kategorisizler)."""
    paid: dict[str, dict[str, Decimal]] = {c: defaultdict(Decimal) for c in cos}
    deductions: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    paid_tax = ZERO  # ödenen gelir / kurumlar vergisi: tahmini vergide
    loose: dict[str, Decimal] = defaultdict(Decimal)
    for t in live:
        if t.amount >= 0 or t.category_id in NOT_EXPENSE or t.category_id == SERVICE_REFUND:
            continue
        # Kendi mağazanın platform ücreti mağaza hakedişinde düşülü
        if platforms.is_own_store_fee(t.company_id, t.amount, t.description, t.counterparty):
            continue
        who = (t.counterparty or t.description or "").strip()
        if t.category_id is None and OWN_NAME in who.lower():
            continue
        v = -_usd(fx, t.amount, t.currency, t.booked_at)
        c = t.company_id if t.company_id in paid else MAIN
        if t.category_id is None:
            # İhtiyatlı: gider sayılır, kartta ayrıca listelenir (sınıflandırılınca yerine geçer)
            paid[c][UNCATEGORIZED] += v
            loose[who[:50] or "?"] += v
        elif kinds.get(t.category_id) == "in":
            deductions[REFUNDS][c] += v
        elif t.category_id in VAT_CATEGORIES:
            deductions[names.get(t.category_id, t.category_id)][c] += v
        elif t.category_id == tax.TAX_CATEGORY:
            paid_tax += v
        elif t.category_id != ASSET:
            paid[c][t.category_id] += v
    return paid, deductions, paid_tax, loose


def expense_groups(paid: dict[str, Decimal], accrual: dict[str, Decimal], names: dict[str, str]) -> list[dict[str, Any]]:
    """Faaliyet giderleri gruplar hâlinde (amortisman ve finansman hariç). Personelin tahakkuku
    grubun ayrı satırı, diğer kategorilerinki kendi satırında ('tahmini' payı)."""
    grouped = {k for _, keys in EXPENSE_GROUPS for k in keys} | FINANCE | {ASSET}
    rest = tuple(sorted(k for k in {*paid, *accrual} if k not in grouped and k != PERSONNEL))
    out = []
    for name, keys in (*EXPENSE_GROUPS, (GENERAL, rest)):
        rows = []
        for k in keys:
            v, est = paid.get(k, ZERO), accrual.get(k, ZERO)
            if v or est:
                rows.append({
                    "ad": UNCATEGORIZED if k == UNCATEGORIZED else names.get(k, k),
                    # Akış sekmesinde süzülecek kategori
                    "id": "_none" if k == UNCATEGORIZED else k,
                    "usd": v + est,
                    "tahmini": est,
                })
        if name == PERSONNEL and accrual.get(PERSONNEL):
            est = accrual[PERSONNEL]
            rows.append({"ad": "Bu ayın birikmiş personel gideri", "id": None, "usd": est, "tahmini": est})
        rows.sort(key=lambda r: -r["usd"])
        total = sum((r["usd"] for r in rows), ZERO)
        if total:
            out.append({"ad": name, "usd": total, "satirlar": rows})
    return out


def expected_costs(conn: psycopg.Connection, first: date, companies: list[str]) -> dict[str, dict[str, Decimal]]:
    """Ayın beklenen aylık sabit gideri (USD), şirket başına: bankadan personel ödemesinin yıl ortalaması
    (kayıt yoksa personel listesi) + biten ayın düzenli ödemeleri."""
    start = reserve.load_start(first)
    txs = store.load_transactions(conn, start, reserve.window(first)[1], categories=reserve.FIXED_CATEGORIES)
    fx = load_fx(conn, start)
    out = {c: {cat: v for cat, v, _ in reserve.other_costs(txs, fx, [c], first)} for c in companies}
    listed = reserve.payroll_by_company(conn, companies, first)
    for c in companies:
        bank, _ = reserve.payroll_bank(txs, fx, [c], first)
        v = bank if bank > 0 else listed.get(c, ZERO)
        if v:
            out[c][PERSONNEL] = v
    return out


def depreciation_for(conn: psycopg.Connection, months: list[date], today: date) -> dict[str, Decimal]:
    """Dönemin amortismanı, şirket başına: her ay, son DEPRECIATION_MONTHS ayda alınan demirbaşların
    aylık payı (süren ayda gün payıyla)."""
    start = months[0]
    for _ in range(DEPRECIATION_MONTHS - 1):
        start = (start - timedelta(days=1)).replace(day=1)
    end = month_bounds(months[-1], today)[1]
    txs = [t for t in store.load_transactions(conn, start, end, categories=(ASSET,)) if t.amount < 0]
    if not txs:
        return {}
    fx = load_fx(conn, start)
    out: dict[str, Decimal] = defaultdict(Decimal)
    for m in months:
        b = month_bounds(m, today)[1]
        since = m
        for _ in range(DEPRECIATION_MONTHS - 1):
            since = (since - timedelta(days=1)).replace(day=1)
        share = Decimal(b.day) / Decimal(month_days(b))
        for t in txs:
            if since <= t.booked_at <= b:
                out[t.company_id] -= _usd(fx, t.amount, t.currency, t.booked_at) / DEPRECIATION_MONTHS * share
    return dict(out)


def tax_rate(settings: Any, yearly_profit: Decimal) -> Decimal:
    """LLC'nin vergi yapısının yıllık kâra etkin oranı (aylık kâr × 12); kâr yoksa 0."""
    if yearly_profit <= 0:
        return ZERO
    return tax.structure_tax(yearly_profit, settings, settings.fdii_share or ZERO) / yearly_profit


def months_list(today: date, n: int = 12) -> list[str]:
    out, m = [], today.replace(day=1)
    for _ in range(n):
        out.append(m.isoformat()[:7])
        m = (m - timedelta(days=1)).replace(day=1)
    return out
