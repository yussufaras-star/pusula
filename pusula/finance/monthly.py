"""Gelir tablosu (Genel'deki kart): net hasılattan net kâra basamak basamak (konsolide, dolar).

Gelirler
- Hizmet satış gelirleri: CRM'de kazanılan satışlar (Premium, Plus, Re-Co, Kamp, danışmanlık),
  satış gününe göre, TL → USD o günün kuruyla. Yurt dışı hizmet satışı bankadaki "Satış" girişinden.
- Platform gelirleri: Rexven cüzdanlarından ürün marjı (satıcıdan alınan − üreticiye yazılan),
  kendi mağazaların neti (Trendyol / Amazon hakedişi − mağaza üretim ve kargo maliyeti) ve kargo marjı (satıcıdan
  kesilen kargo − etiket maliyeti). Etiket dökümünün bittiği günden sonrası son 30 günün oranıyla
  tahmin edilir.
- Diğer gelir: bankadaki proje / diğer giriş.

Hasılattan düşenler: satış iadeleri ve devlete aktarılan KDV → net hasılat.

Faaliyet giderleri (tahakkuk): kapanan ayda bankadan çıkan işletme giderleri (maaş ayın sonunda
ödendiği için ödeme ile hak ediş aynı ay). Süren ayda sabit giderler geçen günlerin payıyla en az
beklenen tutar kadar yazılır: personel listesinin işveren maliyeti ve biten ayın düzenli ödemeleri
(Fazla nakit kartıyla aynı hesap). Üretici, tedarikçi ve kargo ödemeleri platform marjının içinde,
cüzdan yüklemeleri gelir değil; aktarımlar hariç. Personel avansı alacaktır, gider sayılmaz.
Maaş stopajı personel gideridir; ödenen kurumlar / geçici vergi gider değil, aşağıdaki tahmini
vergiye dahildir.

FAVÖK − amortisman (demirbaş alımları 3 yıla yayılır) = faaliyet kârı; − finansman (banka
komisyonu) = vergi öncesi kâr; − tahmini gelir vergisi (LLC'nin vergi yapısının etkin oranı)
= net kâr.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import psycopg

from pusula.finance import analytics, platforms, reserve, store, tax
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
VAT = "KDV (devlete aktarılan)"
# 'vergi' kategorisi açıklamaya göre ayrılır
TAX_PAYROLL = "_vergi_personel"
TAX_OTHER = "_vergi_diger"
TAX_NAMES = {TAX_PAYROLL: "Maaş stopajı", TAX_OTHER: "Diğer vergi ve harçlar"}
PERSONNEL = "Personel"
# Faaliyet giderleri grupları (sırasıyla); listede olmayan kategori Genel yönetim'e girer
EXPENSE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (PERSONNEL, ("maas", "ortak", "yuklenici", "personel_yan", TAX_PAYROLL)),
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
_INCOME_TAX = re.compile(r"KUR\.?\s*GE[CÇ]|KURUMLAR|GE[CÇ][Iİ]C[Iİ] VERG|\bIRS\b|EFTPS|USATAXPYMT|K[OÖ]RPERSCHAFT", re.I)
_PAYROLL_TAX = re.compile(r"STOPAJ|MUHTASAR|SGK|LOHNSTEUER", re.I)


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


def kargo_cost(conn: psycopg.Connection, fx: FxTable, a: date, b: date) -> tuple[Decimal, date | None, Decimal | None]:
    """Etiket maliyeti (dolar) ve dökümün son günü; döküm b'den önce bitiyorsa kalan günlerin
    tahmini için son KARGO_RATIO_DAYS günün maliyet / satıcıdan kesilen oranı."""
    conn.execute(platforms.ORDER_SQL)
    last = conn.execute("SELECT max((ordered_at AT TIME ZONE 'Europe/Istanbul')::date) FROM fin_shipping_labels").fetchone()
    dump_end = last[0] if last and last[0] else None
    cost = ZERO
    for carrier, d, amount in conn.execute(
        """
        SELECT carrier, (ordered_at AT TIME ZONE 'Europe/Istanbul')::date, sum(cost) FROM fin_shipping_labels
        WHERE (ordered_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %s AND %s GROUP BY 1, 2
        """,
        (a, b),
    ).fetchall():
        cost += _usd(fx, Decimal(amount), platforms.LABEL_CURRENCY.get(carrier, "USD"), d)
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
    return cost, dump_end, ratio


def month_result(conn: psycopg.Connection, fx: FxTable, month: date, today: date) -> dict[str, Any]:
    a, b, ongoing = month_bounds(month, today)

    # --- hizmet satış gelirleri ---
    services = service_sales(conn, fx, a, b)
    txs = store.load_transactions(conn, a, b)
    kinds = analytics.category_kinds(store.load_categories(conn))
    names = {c.id: c.name for c in store.load_categories(conn)}
    live = [t for t in txs if not analytics.is_transfer(t, kinds)]
    # Kendi mağazanın platform hakedişi (Amazon → GmbH) hizmet satışı değil, mağaza kârında
    abroad = sum(
        (
            _usd(fx, t.amount, t.currency, t.booked_at)
            for t in live
            if t.amount > 0 and t.category_id == SERVICE_BANK and t.currency != "TRY"
            and not platforms.is_own_store_payout(t.company_id, t.amount, t.description, t.counterparty)
        ),
        ZERO,
    )
    tr_cash = sum((_usd(fx, t.amount, t.currency, t.booked_at) for t in live if t.amount > 0 and t.category_id == SERVICE_BANK and t.currency == "TRY"), ZERO)
    service_refund = -sum((_usd(fx, t.amount, t.currency, t.booked_at) for t in live if t.category_id == SERVICE_REFUND), ZERO)
    other_income = sum((_usd(fx, t.amount, t.currency, t.booked_at) for t in live if t.amount > 0 and t.category_id in OTHER_INCOME), ZERO)
    affiliate = sum((_usd(fx, t.amount, t.currency, t.booked_at) for t in live if t.amount > 0 and t.category_id == AFFILIATE), ZERO)

    # --- platform gelirleri (Rexven cüzdanları) ---
    scr = platforms.screen(conn, fx, a, b, platforms.PLATFORMS, today, light=True)
    u: dict[str, Decimal] = defaultdict(Decimal)
    for r in scr["months"]:
        for k in platforms._KEYS:
            u[k] += Decimal(r.get(f"{k}_usd") or 0)
    # Cüzdan dışı kalemler: kendi mağazanınki mağazaya, girişimci tarafındaki tek seferlikler ürün marjına;
    # aylık olanlar (Trendyol personeli) bankadan maaş olarak zaten giderde, ikinci kez düşülmez
    off_wallet = u["duzeltme"] - u["duzeltme_magaza"] - u["duzeltme_aylik"]
    product = (u["urun_satis"] + u["tasarim_satis"] + u["hediye_satis"]) - (u["urun_maliyet"] + u["tasarim_maliyet"] + u["hediye_maliyet"]) + off_wallet
    own_store = u["duzeltme_magaza"] - (u["magaza_urun_maliyet"] + u["magaza_tasarim_maliyet"] + u["magaza_hediye_maliyet"])
    cost, dump_end, ratio = kargo_cost(conn, fx, a, b)
    tahmin = ZERO
    if ratio is not None and dump_end is not None:
        rest = conn.execute(
            "SELECT coalesce(sum(amount), 0) FROM fin_platform_days WHERE metric = 'kargo_gelir' AND kanal = 'girisimci'"
            " AND currency = 'USD' AND day BETWEEN %s AND %s",
            (max(a, dump_end + timedelta(days=1)), b),
        ).fetchone()[0]
        tahmin = Decimal(rest) * ratio
    # Kendi mağazanın etiketleri: döküm içinde kargo ücreti payıyla, sonrası orana göre; kargo marjından mağazaya geçer
    store_kargo = ZERO
    if dump_end is not None:
        in_dump = conn.execute(
            "SELECT coalesce(sum(amount) FILTER (WHERE kanal = 'magaza'), 0), coalesce(sum(amount), 0) FROM fin_platform_days"
            " WHERE metric = 'kargo_gelir' AND currency = 'USD' AND day BETWEEN %s AND %s",
            (a, min(b, dump_end)),
        ).fetchone()
        if in_dump[1]:
            dump_part = cost * Decimal(in_dump[0]) / Decimal(in_dump[1])
            cost -= dump_part
            store_kargo += dump_part
        if ratio is not None:
            after = conn.execute(
                "SELECT coalesce(sum(amount), 0) FROM fin_platform_days WHERE metric = 'kargo_gelir' AND kanal = 'magaza'"
                " AND currency = 'USD' AND day BETWEEN %s AND %s",
                (max(a, dump_end + timedelta(days=1)), b),
            ).fetchone()[0]
            store_kargo += Decimal(after) * ratio
    own_store -= store_kargo
    kargo = u["kargo_gelir"] - cost - tahmin

    # --- giderler (kategori anahtarıyla) ---
    paid: dict[str, Decimal] = defaultdict(Decimal)
    deductions: dict[str, Decimal] = defaultdict(Decimal)
    paid_tax = ZERO  # ödenen gelir / kurumlar vergisi: tahmini vergide
    loose: dict[str, Decimal] = defaultdict(Decimal)
    for t in live:
        if t.amount >= 0 or t.category_id in NOT_EXPENSE or t.category_id == SERVICE_REFUND:
            continue
        # Kendi mağazanın platform ücreti mağaza kârında düşülü
        if platforms.is_own_store_fee(t.company_id, t.amount, t.description, t.counterparty):
            continue
        who = (t.counterparty or t.description or "").strip()
        if t.category_id is None and OWN_NAME in who.lower():
            continue
        v = -_usd(fx, t.amount, t.currency, t.booked_at)
        if t.category_id is None:
            # İhtiyatlı: gider sayılır, kartta ayrıca listelenir (sınıflandırılınca yerine geçer)
            paid[UNCATEGORIZED] += v
            loose[who[:50] or "?"] += v
        elif kinds.get(t.category_id) == "in":
            deductions[REFUNDS] += v
        elif t.category_id == tax.TAX_CATEGORY:
            kind = tax_kind(t.description, t.counterparty)
            if kind == "kdv":
                deductions[VAT] += v
            elif kind == "gelir":
                paid_tax += v
            else:
                paid[TAX_PAYROLL if kind == "personel" else TAX_OTHER] += v
        elif t.category_id != ASSET:
            paid[t.category_id] += v

    # Süren ay: sabit giderler geçen günlerin payıyla en az beklenen kadar (tahakkuk)
    accrual: dict[str, Decimal] = {}
    if ongoing:
        share = Decimal(b.day) / Decimal(month_days(b))
        for key, monthly in expected_costs(conn, a).items():
            have = sum((paid[c] for c in PERSONNEL_KEYS), ZERO) if key == PERSONNEL else paid[key]
            if monthly * share > have:
                accrual[key] = monthly * share - have
    groups = expense_groups(paid, accrual, names)
    opex = sum((g["usd"] for g in groups), ZERO)

    service_total = sum((r["usd"] for r in services), ZERO) + abroad - service_refund
    platform_total = product + own_store + kargo
    income = service_total + platform_total + affiliate + other_income
    net_revenue = income - sum(deductions.values(), ZERO)
    ebitda = net_revenue - opex
    depreciation = depreciation_for(conn, a, b)
    operating = ebitda - depreciation
    finance_cost = sum((paid[c] for c in FINANCE), ZERO)
    pretax = operating - finance_cost
    settings = store.load_tax_settings(conn, "llc")
    rate = tax_rate(settings, pretax * 12)
    income_tax = max(pretax, ZERO) * rate
    profit = pretax - income_tax

    def q(v: Decimal) -> float:
        return float(round(v, 2))

    return {
        "month": a.isoformat()[:7], "from": a, "until": b, "devam": ongoing,
        "hizmet": {
            "satirlar": [{"ad": r["ad"], "adet": r["adet"], "tl": q(r["tl"]), "usd": q(r["usd"])} for r in services],
            "yurtdisi": q(abroad), "iade": q(service_refund), "toplam": q(service_total), "tr_tahsilat": q(tr_cash),
        },
        "platform": {
            "urun": q(product), "magaza": q(own_store), "kargo": q(kargo), "toplam": q(platform_total),
            "kargo_gelir": q(u["kargo_gelir"]), "kargo_maliyet": q(cost + tahmin), "kargo_tahmin": q(tahmin),
            "dokum_son": dump_end, "taranan": scr.get("scanned_until"),
        },
        "affiliate": q(affiliate),
        "diger_gelir": q(other_income),
        "gelir": q(income),
        "indirimler": [{"ad": k, "usd": q(v)} for k, v in deductions.items() if v],
        "net_hasilat": q(net_revenue),
        "gruplar": [
            {"ad": g["ad"], "usd": q(g["usd"]), "satirlar": [{**r, "usd": q(r["usd"]), "tahmini": q(r["tahmini"])} for r in g["satirlar"]]}
            for g in groups
        ],
        "faaliyet_gider": q(opex),
        "tahakkuk": q(sum(accrual.values(), ZERO)),
        "favok": q(ebitda),
        "amortisman": q(depreciation),
        "faaliyet_kari": q(operating),
        "finansman": q(finance_cost),
        "vergi_oncesi": q(pretax),
        "vergi_orani": float(round(rate, 4)),
        "vergi_yapisi": tax.STRUCTURE_LABEL[settings.structure],
        "vergi": q(income_tax),
        "odenen_vergi": q(paid_tax),
        # gelirden net kâra kadar düşülen her şey (gelir − gider = kâr)
        "gider": q(income - profit),
        "kategorisiz": [{"ad": k, "usd": q(v)} for k, v in sorted(loose.items(), key=lambda kv: -kv[1])[:6]],
        "kar": q(profit),
        "kur_eksik": sorted(fx.missing),
    }


def tax_kind(description: str | None, counterparty: str | None) -> str:
    """'vergi' kategorisindeki ödeme: kdv | gelir (kurumlar / geçici / ABD) | personel (stopaj) | diger."""
    text = f"{description or ''} {counterparty or ''}"
    if "KDV" in text.upper() or "UMSATZSTEUER" in text.upper():
        return "kdv"
    if _INCOME_TAX.search(text):
        return "gelir"
    if _PAYROLL_TAX.search(text):
        return "personel"
    return "diger"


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
                    "ad": TAX_NAMES.get(k) or (UNCATEGORIZED if k == UNCATEGORIZED else names.get(k, k)),
                    # Akış sekmesinde süzülecek kategori (vergi parçaları süzgeçsiz)
                    "id": "_none" if k == UNCATEGORIZED else (None if k in TAX_NAMES else k),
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


def expected_costs(conn: psycopg.Connection, first: date) -> dict[str, Decimal]:
    """Ayın beklenen aylık sabit gideri (USD): personel listesi + biten ayın düzenli ödemeleri."""
    scope = [c.id for c in store.load_companies(conn)]
    start = reserve.load_start(first)
    txs = store.load_transactions(conn, start, reserve.window(first)[1], categories=reserve.FIXED_CATEGORIES)
    out = {cat: v for cat, v, _ in reserve.other_costs(txs, load_fx(conn, start), scope, first)}
    out[PERSONNEL] = reserve.payroll_forecast(conn, scope, first).now
    return out


def depreciation_for(conn: psycopg.Connection, a: date, b: date) -> Decimal:
    """Ayın amortismanı: son DEPRECIATION_MONTHS ayda alınan demirbaşların aylık payı (süren ayda gün payıyla)."""
    start = a
    for _ in range(DEPRECIATION_MONTHS - 1):
        start = (start - timedelta(days=1)).replace(day=1)
    txs = [t for t in store.load_transactions(conn, start, b, categories=(ASSET,)) if t.amount < 0]
    if not txs:
        return ZERO
    fx = load_fx(conn, start)
    total = -sum((_usd(fx, t.amount, t.currency, t.booked_at) for t in txs), ZERO)
    return total / DEPRECIATION_MONTHS * Decimal(b.day) / Decimal(month_days(b))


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
