"""Platform kârlılığı: Rexven cüzdan hareketlerinden platform başına ürün ve kargo marjı.

Her siparişte satıcının cüzdanından ürün bedeli (productPayment) ve kargo ücreti
(cargoPayment) düşer, üreticinin cüzdanına üretici fiyatı (productRevenue) yazılır.
Ürün marjı = satıcıdan alınan − üreticiye yazılan. Tasarım ve hediye paketi aynı
mantıkla ayrı izlenir. İptalde adminCredit / adminDebit kaydı işlemi tersine çevirir
("... tersine çevrildi. İşlem: productPayment ..."): ilgili kalemden düşülür.

Kargo geliri cüzdandan gelir; kargo maliyeti bankadaki Kargo / Lojistik kategorisidir
(Stamps.com, ShipStation, taşıyıcılar). Banka ödemesi platforma ayrılmadığından
platformlara kargo gelirleri oranında dağıtılır.

Platform sipariş numarasından: TL siparişleri Trendyol, satıcı adı "-Manuel-" içerenler
manuel sipariş, 111-1234567-1234567 Amazon, 10 hane Etsy, kalanı diğer.

Kendi mağazalarımız (PLATFORM_OWN_SELLERS, satıcı userId listesi) da cüzdandan alım
yapar: o siparişlerde satıcı ödemesi iç transferdir, gelir sayılmaz; üretici maliyeti
"mağaza" kanalında kalır. Kargo ücreti "mağaza" kanalında kargo_gelir olarak tutulur:
gelir değil, banka kargo maliyetinden mağazaya düşen payın tabanıdır. Listede
"userId=platform" yazılan mağazanın siparişleri numarasına bakılmadan o platforma
yazılır (Amazon mağazasının Rexven siparişleri 9 haneli iç numarayla gelir).
Mağaza geliri bankadan (OWN_STORE_PAYOUTS), cüzdan öncesi dönem gibi cüzdanda
olmayan kalemler fin_platform_adjustments'a elle yazılır.

Kayıt ucu (/wallets/logs) gün aralığını UTC'ye göre ve bitiş günü dahil alır, kayıtlar
artan zamanla gelir; günde ~10 bin kayıt. Günler İstanbul saatine göre sayılır.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg

from pusula.config import panel_url
from pusula.finance import deposits, loans, wallet_services
from pusula.finance.fx import FxTable
from pusula.metrics import TZ

PLATFORMS = ("etsy", "amazon", "trendyol", "manuel", "diger")
NATIVE = {"trendyol": "TRY"}  # kalanı USD
# Kendi mağazalarımızın hakedişi: platform → (şirket, açıklama ya da karşı tarafta aranan düzenli ifade, etiket, not).
# Amazon mağazası ABD'de (dolar ödemesi euroya çevrilip gelir) ve Almanya'da (Amazon Payments Europe, euro) satar;
# kartla yapılan Amazon alışverişinin iadesi mağaza hakedişi değildir.
OWN_STORE_PAYOUTS = {
    "trendyol": ("tr", "trendyol marketpla", "Rexven Trendyol Mağazası: hakediş (banka)", "Garanti'ye gelen Trendyol ödemeleri; her senkronda otomatik"),
    "amazon": ("gmbh", "^amazon (payments|services)", "Rexven Amazon Mağazası: hakediş (banka)", "Commerzbank'a gelen Amazon ABD ve Almanya ödemeleri; her senkronda otomatik"),
}
# Kendi mağazanın bankadan/karttan çekilen platform ücreti: platform → (şirket, düzenli ifade, etiket, not); mağaza maliyeti
OWN_STORE_FEES = {
    "amazon": ("gmbh", r"amazon \*mktplce", "Rexven Amazon Mağazası: Amazon.de ücreti (kart)", "Commerzbank kartından çekilen Amazon Mktplce EU-DE ücreti; her senkronda otomatik"),
}
PLATFORM_LABEL = {"etsy": "Etsy", "amazon": "Amazon", "trendyol": "Trendyol", "manuel": "Manuel sipariş", "diger": "Diğer"}
# Satıcı cüzdanından çıkan → gelir kalemi; üretici cüzdanına giren → maliyet kalemi
SELLER_METRIC = {
    "productPayment": "urun_satis",
    "designPayment": "tasarim_satis",
    "giftWrapPayment": "hediye_satis",
    "cargoPayment": "kargo_gelir",
}
SUPPLIER_METRIC = {
    "productRevenue": "urun_maliyet",
    "designRevenue": "tasarim_maliyet",
    "giftWrapRevenue": "hediye_maliyet",
}
REVERSAL = re.compile(r"tersine çevrildi\.\s*İşlem:\s*(\w+)")
AMAZON = re.compile(r"\d{3}-\d{7}-\d{7}")
ETSY = re.compile(r"\d{10}")
CHUNK_DAYS = 14
KARGO_CATEGORY = "kargo"
# Sipariş bazında kargo geliri bu günden itibaren tutulur (Rexven etiket dökümü buradan başlar)
ORDER_DETAIL_FROM = date(2026, 7, 1)
# Etiket dökümündeki sold_platform → kargo firması adı
LABEL_CARRIER = {
    # Parkbey = Parknes: ABD çıkışlı gönderilere DHL hizmeti. "dhl" = Almanya'da açılan kendi DHL hesabımız (GmbH öder)
    "nestshipper": "Nestshipper", "parkbey": "Parknes (DHL)", "shiphunt": "ShipHunt", "mysys": "Mysys Shipping",
    "shipstation": "ShipStation / Stamps.com", "dhl": "DHL Almanya (GmbH)", "inkteo": "InkTeo", "shipentegra": "Shipentegra",
    "manual_upload": "Elle yüklenen", "shipink": "Shipink", "fedex": "FedEx", "domestic": "Yurt içi",
}

# Etiket dökümünde para birimi yok: Türkiye'deki manuel siparişlerin etiketi (Shipink) TL
LABEL_CURRENCY = {"shipink": "TRY"}

ORDER_SQL = """
CREATE TABLE IF NOT EXISTS fin_platform_orders (
    order_id    text NOT NULL,
    day         date NOT NULL,
    platform    text NOT NULL,
    kargo_gelir numeric(12, 2) NOT NULL,
    PRIMARY KEY (order_id, day)
);
CREATE INDEX IF NOT EXISTS fin_platform_orders_day ON fin_platform_orders (day);

-- Sipariş başı ürün: satıcıdan alınan ↔ üreticiye ödenen (rastgele ürün kontrolü için; girişimci)
CREATE TABLE IF NOT EXISTS fin_platform_order_products (
    order_id    text NOT NULL,
    day         date NOT NULL,
    platform    text NOT NULL,
    currency    text NOT NULL,
    satis       numeric(12, 2) NOT NULL,
    maliyet     numeric(12, 2) NOT NULL,
    supplier_id bigint NOT NULL,
    PRIMARY KEY (order_id, day)
);
CREATE INDEX IF NOT EXISTS fin_platform_order_products_day ON fin_platform_order_products (day);
ALTER TABLE fin_platform_order_products ENABLE ROW LEVEL SECURITY;

-- Rexven'in satın aldığı kargo etiketleri (sipariş başı gerçek maliyet, dolar)
CREATE TABLE IF NOT EXISTS fin_shipping_labels (
    order_id   text PRIMARY KEY,
    carrier    text NOT NULL,
    cost       numeric(12, 2) NOT NULL,
    ordered_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS fin_shipping_labels_at ON fin_shipping_labels (ordered_at);
-- Rexven'in etiket numarası (dökümdeki id): ShipHunt "Order Ref" bununla aynı
ALTER TABLE fin_shipping_labels ADD COLUMN IF NOT EXISTS label_id text;
CREATE INDEX IF NOT EXISTS fin_shipping_labels_label ON fin_shipping_labels (label_id);
ALTER TABLE fin_platform_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_shipping_labels ENABLE ROW LEVEL SECURITY;
-- Siparişin girişimcisi (satıcı userId): girişimci kârlılığı için
ALTER TABLE fin_platform_orders ADD COLUMN IF NOT EXISTS seller_id bigint;
ALTER TABLE fin_platform_order_products ADD COLUMN IF NOT EXISTS seller_id bigint;
CREATE TABLE IF NOT EXISTS fin_platform_sellers (
    seller_id bigint PRIMARY KEY,
    name      text NOT NULL
);
ALTER TABLE fin_platform_sellers ENABLE ROW LEVEL SECURITY;
"""
# Banka karşı tarafı / tablo kalemi → kargo firması (anahtar küçük harfle adda geçerse).
# Bazı firmalara aracı şirket üzerinden ödenir; eşleşme ödemeler ile etiket maliyetinin
# ay ay örtüşmesinden (Tem–Kas 2026): UNA TX → Nestshipper, Yelmer → Mysys, Lorenda → ShipHunt.
CARRIERS = (
    (("shipstation", "stamps", "auctane"), "ShipStation / Stamps.com"),
    (("nestshipper", "una tx"), "Nestshipper"),
    (("amazon shipping", "parknes", "parkbey"), "Parknes (DHL)"),  # Amazon Shipping: tablodaki eski ad
    (("shiphunt", "lorenda", "primeway"), "ShipHunt"),  # Primeway: Kasım 2026 sonrası ödeme hesabı
    (("mysys", "yelmer"), "Mysys Shipping"),
    (("fedex",), "FedEx"),
    (("shipentegra",), "Shipentegra"),
    (("inkteo", "mura llc", " mura "), "InkTeo"),  # Mura LLC / MURA: ödeme hesabı
    (("shipink",), "Shipink"),
    (("17track", "17returns"), "17track"),
    (("dhl",), "DHL Almanya (GmbH)"),  # GmbH'nin kendi DHL hesabı; ABD çıkışlı DHL Parknes'te
    ((" ups ",), "UPS"),
    (("usps",), "USPS"),
)
def carrier_of(name: str) -> str | None:
    # "SHİPENTEGRA" gibi Türkçe büyük harfler: İ küçülünce i + birleşik nokta olur, eşleşmez
    plain = unicodedata.normalize("NFKD", name.replace("İ", "I").replace("ı", "i")).encode("ascii", "ignore").decode()
    low = f" {plain.lower()} "
    for keys, carrier in CARRIERS:
        if any(k in low for k in keys):
            return carrier
    return None


@dataclass(frozen=True)
class KargoBalance:
    label: str
    kind: str  # avans | borc
    currency: str
    amount: Decimal


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_platform_days (
    day       date NOT NULL,
    platform  text NOT NULL,
    kanal     text NOT NULL CHECK (kanal IN ('girisimci', 'magaza')),
    currency  text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    metric    text NOT NULL,
    amount    numeric(18, 2) NOT NULL,
    PRIMARY KEY (day, platform, kanal, currency, metric)
);

CREATE TABLE IF NOT EXISTS fin_platform_supplier_days (
    day          date NOT NULL,
    platform     text NOT NULL,
    kanal        text NOT NULL,
    currency     text NOT NULL,
    supplier_id  bigint NOT NULL,
    satis        numeric(18, 2) NOT NULL,
    maliyet      numeric(18, 2) NOT NULL,
    siparis      integer NOT NULL,
    PRIMARY KEY (day, platform, kanal, currency, supplier_id)
);

CREATE TABLE IF NOT EXISTS fin_platform_suppliers (
    supplier_id bigint PRIMARY KEY,
    name        text NOT NULL
);

CREATE TABLE IF NOT EXISTS fin_platform_scans (
    id            text PRIMARY KEY,
    scanned_from  date NOT NULL,
    scanned_until date NOT NULL,
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- Cüzdanda olmayan kalemler (mağaza geliri, cüzdan öncesi dönem, personel ...).
-- monthly: amount her ay için (period_end boşsa bugüne kadar sürer).
CREATE TABLE IF NOT EXISTS fin_platform_adjustments (
    id           bigserial PRIMARY KEY,
    platform     text NOT NULL,
    kanal        text NOT NULL DEFAULT 'girisimci',
    label        text NOT NULL,
    period_start date NOT NULL,
    period_end   date,
    amount       numeric(18, 2) NOT NULL,
    currency     text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    monthly      boolean NOT NULL DEFAULT false,
    note         text NOT NULL DEFAULT ''
);

ALTER TABLE fin_platform_days ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_platform_supplier_days ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_platform_suppliers ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_platform_scans ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_platform_adjustments ENABLE ROW LEVEL SECURITY;
"""


def ensure_schema(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT to_regclass('fin_platform_adjustments')").fetchone()
    if row is None or row[0] is None:
        conn.execute(SCHEMA_SQL)


def own_sellers() -> frozenset[int]:
    raw = os.environ.get("PLATFORM_OWN_SELLERS", "")
    return frozenset(int(x) for x in re.findall(r"\d+", raw))


def own_platforms() -> dict[int, str]:
    """PLATFORM_OWN_SELLERS'ta "userId=platform" yazılan mağazalar."""
    raw = os.environ.get("PLATFORM_OWN_SELLERS", "")
    return {int(sid): name for sid, name in re.findall(r"(\d+)\s*=\s*([a-z]+)", raw) if name in PLATFORMS}


def is_own_store_payout(company_id: str, amount: Decimal, description: str | None, counterparty: str | None) -> bool:
    """Banka hareketi kendi mağazamızın platform hakedişi mi (gelir tablosunda hizmet satışı sayılmaz)."""
    if amount <= 0:
        return False
    return any(
        company_id == company and any(re.search(pattern, text or "", re.I) for text in (description, counterparty))
        for company, pattern, *_ in OWN_STORE_PAYOUTS.values()
    )


def is_own_store_fee(company_id: str, amount: Decimal, description: str | None, counterparty: str | None) -> bool:
    """Banka hareketi kendi mağazamızın platform ücreti mi (mağaza maliyetinde; gelir tablosunda ayrıca gider sayılmaz)."""
    if amount >= 0:
        return False
    return any(
        company_id == company and any(re.search(pattern, text or "", re.I) for text in (description, counterparty))
        for company, pattern, *_ in OWN_STORE_FEES.values()
    )


# --- sınıflandırma ve toplama (saf) -------------------------------------------------------


def platform_of(log: Mapping[str, Any]) -> str:
    if str(log.get("currency") or "").upper() == "TRY":
        return "trendyol"
    if "-Manuel-" in str(log.get("description") or ""):
        return "manuel"
    order = str(log.get("platformOrderId") or "")
    if AMAZON.fullmatch(order):
        return "amazon"
    if ETSY.fullmatch(order):
        return "etsy"
    return "diger"


def local_day(created_at: str) -> date:
    return datetime.fromisoformat(created_at.replace("Z", "+00:00")).astimezone(TZ).date()


def effect(log: Mapping[str, Any]) -> tuple[str, str, int] | None:
    """(taraf, kalem, işaret): satıcı ödemesi / üretici geliri ya da bunun iptali."""
    tx = str(log.get("transactionType") or "")
    sign = 1
    if tx in ("adminCredit", "adminDebit"):
        m = REVERSAL.search(str(log.get("description") or ""))
        if not m:
            return None
        tx, sign = m.group(1), -1
    if tx in SELLER_METRIC:
        return "seller", SELLER_METRIC[tx], sign
    if tx in SUPPLIER_METRIC:
        return "supplier", SUPPLIER_METRIC[tx], sign
    return None


@dataclass
class Aggregate:
    """Gün × platform × kanal × para birimi × kalem toplamları ve üretici kırılımı."""

    days: dict[tuple[date, str, str, str, str], Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    suppliers: dict[tuple[date, str, str, str, int], list[Any]] = field(default_factory=dict)
    names: dict[int, str] = field(default_factory=dict)
    # (gün, sipariş, platform) → dolar kargo geliri; etiket maliyetiyle eşleştirmek için
    orders: dict[tuple[date, str, str], Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    # (gün, sipariş, platform, para birimi) → (satıcıdan alınan ürün, üreticilere ödenen, ana üretici)
    products: dict[tuple[date, str, str, str], tuple[Decimal, Decimal, int]] = field(default_factory=dict)
    # (gün, sipariş) → girişimci (satıcı userId) ve girişimci adları
    seller_of: dict[tuple[date, str], int] = field(default_factory=dict)
    seller_names: dict[int, str] = field(default_factory=dict)

    def supplier(self, key: tuple[date, str, str, str, int]) -> list[Any]:
        return self.suppliers.setdefault(key, [Decimal("0"), Decimal("0"), 0])


def aggregate(logs: Iterable[Mapping[str, Any]], own: frozenset[int] = frozenset(), store_platform: Mapping[int, str] | None = None) -> Aggregate:
    """Kayıtları siparişe göre gruplar. Satış, siparişin üreticilerine maliyetleri
    oranında dağıtılır; üreticisi aynı pencerede görünmeyen satış 0 numaralı
    (bilinmeyen) üreticiye yazılır."""
    agg = Aggregate()
    orders: dict[tuple[date, str], list[tuple[Mapping[str, Any], str, str, int]]] = defaultdict(list)
    seen: set[int] = set()
    for log in logs:
        lid = int(log.get("id") or 0)
        if lid in seen:
            continue
        seen.add(lid)
        eff = effect(log)
        if eff is None:
            continue
        order = str(log.get("platformOrderId") or f"#{lid}")
        orders[(local_day(str(log["createdAt"])), order)].append((log, *eff))

    for (day, order_id), items in orders.items():
        sellers = {int(log.get("userId") or 0) for log, side, _, _ in items if side == "seller"}
        kanal = "magaza" if sellers & own else "girisimci"
        if kanal == "girisimci" and sellers and not order_id.startswith("#"):
            seller = min(sellers)
            agg.seller_of[(day, order_id)] = seller
            log = next(log for log, side, _, _ in items if side == "seller" and int(log.get("userId") or 0) == seller)
            agg.seller_names.setdefault(seller, f"{log.get('firstName') or ''} {log.get('lastName') or ''}".strip())
        first = items[0][0]
        forced = {store_platform[s] for s in sellers if s in store_platform} if store_platform else set()
        platform = min(forced) if forced else platform_of(next((log for log, side, _, _ in items if side == "seller"), first))
        currency = str(first.get("currency") or "").upper()
        cost_by: dict[int, Decimal] = defaultdict(Decimal)
        sale = Decimal("0")
        count = 0
        for log, side, metric, sign in items:
            amount = Decimal(str(log.get("amount") or "0")) * sign
            internal = side == "seller" and kanal == "magaza" and metric != "kargo_gelir"
            agg.days[(day, platform, kanal, currency, "ic_transfer" if internal else metric)] += amount
            if metric == "kargo_gelir" and currency == "USD" and kanal == "girisimci" and not order_id.startswith("#"):
                agg.orders[(day, order_id, platform)] += amount
            if metric == "urun_satis":
                sale += amount
                count += sign
            elif metric == "urun_maliyet":
                sid = int(log.get("userId") or 0)
                cost_by[sid] += amount
                agg.names.setdefault(sid, f"{log.get('firstName') or ''} {log.get('lastName') or ''}".strip())
        if kanal == "magaza":
            sale = Decimal("0")
        if not cost_by and not sale and not count:
            continue
        total_cost = sum(cost_by.values(), Decimal("0"))
        shares = cost_by or {0: Decimal("0")}
        top = max(shares, key=lambda s: abs(shares[s]))
        if kanal == "girisimci" and not order_id.startswith("#") and (sale or total_cost):
            agg.products[(day, order_id, platform, currency)] = (sale, total_cost, top)
        for sid, cost in shares.items():
            row = agg.supplier((day, platform, kanal, currency, sid))
            row[0] += sale * cost / total_cost if total_cost else (sale if sid == top else Decimal("0"))
            row[1] += cost
            row[2] += count if sid == top else 0
    return agg


# --- tarama ----------------------------------------------------------------------------------


Fetch = Callable[[date, date, int], Mapping[str, Any]]


def fetch_window(fetch: Fetch, start: date, end: date, page_limit: int = 1000) -> list[Mapping[str, Any]]:
    """İstanbul günleri [start, end) için kayıtlar: UTC'de bir gün önceden başlar
    (İstanbul gece yarısı UTC'de önceki gün 21:00), bitiş günü dahil."""
    logs: list[Mapping[str, Any]] = []
    page = 1
    while True:
        data = fetch(start - timedelta(days=1), end - timedelta(days=1), page)
        batch = data.get("logs") or []
        logs.extend(batch)
        total = int((data.get("pagination") or {}).get("total") or 0)
        if not batch or page * page_limit >= total:
            return logs
        page += 1


def save_days(conn: psycopg.Connection, agg: Aggregate, start: date, end: date) -> int:
    """[start, end) günlerini siler ve yeniden yazar (tekrar çalıştırılabilir)."""
    conn.execute("DELETE FROM fin_platform_days WHERE day >= %s AND day < %s", (start, end))
    conn.execute("DELETE FROM fin_platform_supplier_days WHERE day >= %s AND day < %s", (start, end))
    conn.execute(ORDER_SQL)
    conn.execute("DELETE FROM fin_platform_orders WHERE day >= %s AND day < %s", (start, end))
    conn.execute("DELETE FROM fin_platform_order_products WHERE day >= %s AND day < %s", (start, end))
    rows = [(k[0], k[1], k[2], k[3], k[4], round(v, 2)) for k, v in agg.days.items() if start <= k[0] < end and v]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fin_platform_days (day, platform, kanal, currency, metric, amount) VALUES (%s, %s, %s, %s, %s, %s)",
            rows,
        )
        cur.executemany(
            """
            INSERT INTO fin_platform_supplier_days (day, platform, kanal, currency, supplier_id, satis, maliyet, siparis)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [(*k, round(v[0], 2), round(v[1], 2), v[2]) for k, v in agg.suppliers.items() if start <= k[0] < end],
        )
        # Kayıttaki ad yalnız yeni üretici için; cüzdan listesinden gelen ad (save_names) ezilmez
        cur.executemany(
            "INSERT INTO fin_platform_suppliers (supplier_id, name) VALUES (%s, %s) ON CONFLICT (supplier_id) DO NOTHING",
            [(sid, name) for sid, name in agg.names.items() if name],
        )
        cur.executemany(
            "INSERT INTO fin_platform_sellers (seller_id, name) VALUES (%s, %s) ON CONFLICT (seller_id) DO UPDATE SET name = EXCLUDED.name",
            [(sid, name) for sid, name in agg.seller_names.items() if name],
        )
        with cur.copy("COPY fin_platform_orders (order_id, day, platform, kargo_gelir, seller_id) FROM STDIN") as copy:
            for (day, order_id, platform), v in agg.orders.items():
                if start <= day < end and day >= ORDER_DETAIL_FROM and v:
                    copy.write_row((order_id, day, platform, round(v, 2), agg.seller_of.get((day, order_id))))
        with cur.copy("COPY fin_platform_order_products (order_id, day, platform, currency, satis, maliyet, supplier_id, seller_id) FROM STDIN") as copy:
            for (day, order_id, platform, currency), (sale, cost, sid) in agg.products.items():
                if start <= day < end and day >= ORDER_DETAIL_FROM:
                    copy.write_row((order_id, day, platform, currency, round(sale, 2), round(cost, 2), sid, agg.seller_of.get((day, order_id))))
    return len(rows)


def wallet_names(wallets: Iterable[Mapping[str, Any]]) -> dict[int, str]:
    """Üretici adları cüzdan listesinden: kayıttaki kişi adına e-postanın başı eklenir
    (ör. Aspol'ün cüzdanı kişi adıyla açılmış; e-posta markayı gösterir)."""
    out: dict[int, str] = {}
    for w in wallets:
        if w.get("type") != "supplier" or not w.get("userId"):
            continue
        name = f"{w.get('firstName') or ''} {w.get('lastName') or ''}".strip()
        mail = str(w.get("email") or "").split("@", 1)[0]
        out[int(w["userId"])] = " · ".join(x for x in (name, mail) if x)
    return out


def save_names(conn: psycopg.Connection, names: Mapping[int, str]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fin_platform_suppliers (supplier_id, name) VALUES (%s, %s)"
            " ON CONFLICT (supplier_id) DO UPDATE SET name = EXCLUDED.name",
            [(k, v) for k, v in names.items() if v],
        )


def scanned(conn: psycopg.Connection) -> tuple[date, date] | None:
    row = conn.execute("SELECT scanned_from, scanned_until FROM fin_platform_scans WHERE id = 'wallets'").fetchone()
    return (row[0], row[1]) if row else None


def mark_scanned(conn: psycopg.Connection, start: date, until: date) -> None:
    conn.execute(
        """
        INSERT INTO fin_platform_scans (id, scanned_from, scanned_until) VALUES ('wallets', %s, %s)
        ON CONFLICT (id) DO UPDATE SET scanned_from = LEAST(fin_platform_scans.scanned_from, EXCLUDED.scanned_from),
            scanned_until = GREATEST(fin_platform_scans.scanned_until, EXCLUDED.scanned_until), updated_at = now()
        """,
        (start, until),
    )


def scan(
    connect: Callable[[], Any],
    fetch: Fetch,
    start: date,
    end: date,
    own: frozenset[int] = frozenset(),
    progress: Callable[[date, date, int], None] | None = None,
    store_platform: Mapping[int, str] | None = None,
) -> int:
    """[start, end) günlerini CHUNK_DAYS'lik parçalarla tarar; her parça ayrı işlemde yazılır."""
    with connect() as conn:
        ensure_schema(conn)
    written = 0
    a = start
    while a < end:
        b = min(a + timedelta(days=CHUNK_DAYS), end)
        logs = fetch_window(fetch, a, b)
        agg = aggregate(logs, own, store_platform)
        with connect() as conn:
            written += save_days(conn, agg, a, b)
            loans.save_rexven(conn, loans.from_logs(logs, own))
            wallet_services.save(conn, wallet_services.from_logs(logs, own))
            # Mercury / Wise yüklemeleri: banka hareketi cüzdan yüklemesi olur
            deposits.save(conn, deposits.from_logs(logs))
            deposits.apply(conn, a)
            mark_scanned(conn, start, b)
        if progress:
            progress(a, b, len(logs))
        a = b
    return written


MAX_GAP_DAYS = 7


def incremental_range(last: tuple[date, date] | None, today: date, overlap: int = 2) -> tuple[date, date] | None:
    """Senkronda taranacak günler: son taramadan iki gün geri (geç düşen iptaller) → bugün dahil.
    İlk tarama ya da uzun boşluk scripts/platform_scan.py ile elle yapılır (saatler sürer)."""
    if last is None or (today - last[1]).days > MAX_GAP_DAYS:
        return None
    return last[1] - timedelta(days=overlap), today + timedelta(days=1)


# --- ekran -----------------------------------------------------------------------------------


def _month(d: date) -> str:
    return d.strftime("%Y-%m")


def _months_between(a: date, b: date) -> list[date]:
    out, m = [], a.replace(day=1)
    while m <= b:
        out.append(m)
        m = (m + timedelta(days=32)).replace(day=1)
    return out


def kargo_costs(conn: psycopg.Connection, start: date, end: date) -> list[tuple[date, str, str, Decimal]]:
    rows = conn.execute(
        """
        SELECT t.booked_at::date, t.currency, coalesce(nullif(t.counterparty, ''), left(t.description, 40)), -t.amount
        FROM fin_transactions t
        WHERE t.category_id = %s AND t.booked_at >= %s AND t.booked_at < %s
        """,
        (KARGO_CATEGORY, start, end + timedelta(days=1)),
    ).fetchall()
    return [(r[0], r[1], r[2] or "?", Decimal(r[3])) for r in rows]


def screen(
    conn: psycopg.Connection,
    fx: FxTable,
    start: date,
    end: date,
    platforms: Sequence[str],
    today: date,
    light: bool = False,
) -> dict[str, Any]:
    """Seçili platformların aylık ürün ve kargo kârlılığı. Tutarlar hem kendi para
    biriminde hem dolar karşılığında (Tümü görünümü için)."""
    ensure_schema(conn)
    plats = list(platforms)
    day_rows = conn.execute(
        """
        SELECT day, platform, kanal, currency, metric, amount FROM fin_platform_days
        WHERE day >= %s AND day <= %s AND platform = ANY(%s)
        """,
        (start, end, plats),
    ).fetchall()
    sup_rows = conn.execute(
        """
        SELECT d.platform, d.kanal, d.currency, d.supplier_id, coalesce(s.name, ''), d.day, d.satis, d.maliyet, d.siparis
        FROM fin_platform_supplier_days d LEFT JOIN fin_platform_suppliers s ON s.supplier_id = d.supplier_id
        WHERE d.day >= %s AND d.day <= %s AND d.platform = ANY(%s)
        """,
        (start, end, plats),
    ).fetchall()
    # Yeniden gönderim: satıcıdan ürün bedeli alınmadan (0 $) üreticiye ödenen sipariş
    # (kargoda kayıp, üretim hatası); iptali aynı sipariş için eksi tutarla düşer
    resend_rows = conn.execute(
        """
        SELECT platform, currency, supplier_id, day, sum(maliyet), sum(sign(maliyet))::int
        FROM fin_platform_order_products
        WHERE satis = 0 AND maliyet <> 0 AND day >= %s AND day <= %s AND platform = ANY(%s)
        GROUP BY platform, currency, supplier_id, day
        """,
        (start, end, plats),
    ).fetchall()
    conn.execute(ORDER_SQL)
    # Girişimci başına ürün (sipariş bazlı, ORDER_DETAIL_FROM sonrası) ve kargo (yalnız etiketi eşleşen siparişler)
    seller_product_rows = conn.execute(
        """
        SELECT seller_id, platform, currency, day, sum(satis), sum(maliyet), sum(maliyet) FILTER (WHERE satis = 0),
               count(*) FILTER (WHERE satis > 0), (sum(sign(maliyet)) FILTER (WHERE satis = 0))::int
        FROM fin_platform_order_products
        WHERE seller_id IS NOT NULL AND day >= %s AND day <= %s AND platform = ANY(%s)
        GROUP BY seller_id, platform, currency, day
        """,
        (start, end, plats),
    ).fetchall()
    seller_cargo_rows = conn.execute(
        """
        SELECT o.seller_id, o.platform, o.day, l.carrier, sum(o.kargo_gelir), sum(l.cost), count(*)
        FROM fin_platform_orders o JOIN fin_shipping_labels l USING (order_id)
        WHERE o.seller_id IS NOT NULL AND o.day >= %s AND o.day <= %s AND o.platform = ANY(%s)
        GROUP BY o.seller_id, o.platform, o.day, l.carrier
        """,
        (start, end, plats),
    ).fetchall()
    seller_names = dict(conn.execute("SELECT seller_id, name FROM fin_platform_sellers").fetchall())
    adj_rows = conn.execute(
        """
        SELECT id, platform, kanal, label, period_start, period_end, amount, currency, monthly, note
        FROM fin_platform_adjustments WHERE platform = ANY(%s) ORDER BY period_start, id
        """,
        (plats,),
    ).fetchall()
    scan_row = scanned(conn)
    costs = kargo_costs(conn, start, end)

    def usd(amount: Decimal, cur: str, d: date) -> Decimal:
        return fx.to_usd(amount, cur, d) if cur != "USD" else amount

    def native(amount: Decimal, cur: str, d: date, platform: str) -> Decimal:
        target = NATIVE.get(platform, "USD")
        if cur == target:
            return amount
        rate = fx.rate(target, d) if target != "USD" else Decimal("1")
        if not rate:
            fx.missing.add(target)
            return Decimal("0")
        return usd(amount, cur, d) / rate

    # platform × ay: kalemler (kendi para birimi ve USD)
    months: dict[tuple[str, str], dict[str, Any]] = {}

    def cell(platform: str, m: str, cur: str) -> dict[str, Any]:
        return months.setdefault((platform, m), {"platform": platform, "month": m, "currency": cur, "native": defaultdict(Decimal), "usd": defaultdict(Decimal)})

    for d, platform, kanal, cur, metric, amount in day_rows:
        c = cell(platform, _month(d), cur)
        key = f"magaza_{metric}" if kanal == "magaza" else metric
        c["native"][key] += amount
        c["usd"][key] += usd(amount, cur, d)

    def adjust(c: dict[str, Any], v: Decimal, v_usd: Decimal, kanal: str, monthly: bool) -> None:
        # duzeltme hepsi; alt kırılımlar gelir tablosu için: kendi mağaza ve aylık (personel, bankada zaten gider)
        for key in ("duzeltme", *(("duzeltme_magaza",) if kanal == "magaza" else ()), *(("duzeltme_aylik",) if monthly else ())):
            c["native"][key] += v
            c["usd"][key] += v_usd

    adjustments = []
    for aid, platform, kanal, label, p0, p1, amount, cur, monthly, note in adj_rows:
        total_native = Decimal("0")
        if monthly:
            last = min(p1 or today, end)
            for m in _months_between(max(p0, start), last):
                c = cell(platform, _month(m), NATIVE.get(platform, "USD"))
                v = native(amount, cur, m, platform)
                adjust(c, v, usd(amount, cur, m), kanal, True)
                total_native += v
        else:
            # Dönemli tek tutar: bitiş ayına yazılır, aralığa düşüyorsa sayılır
            at = p1 or p0
            if start <= at <= end:
                c = cell(platform, _month(at), NATIVE.get(platform, "USD"))
                v = native(amount, cur, at, platform)
                adjust(c, v, usd(amount, cur, at), kanal, False)
                total_native += v
        adjustments.append(
            {
                "id": aid, "platform": platform, "kanal": kanal, "label": label, "start": p0, "end": p1,
                "amount": amount, "currency": cur, "monthly": monthly, "note": note, "in_range": total_native,
            }
        )

    # Kendi mağazalar: elle girilen son dönemden sonra hakediş doğrudan bankadan (Trendyol → AŞ, Amazon → GmbH)
    for store, (company, pattern, label, note) in OWN_STORE_PAYOUTS.items():
        if store not in plats:
            continue
        cutoff = max((p1 or p0 for _, platform, kanal, _l, p0, p1, *_ in adj_rows if platform == store and kanal == "magaza"), default=None)
        first = max(start, cutoff + timedelta(days=1)) if cutoff else start
        payouts = conn.execute(
            "SELECT booked_at, amount, currency FROM fin_transactions"
            " WHERE company_id = %s AND amount > 0 AND (description ~* %s OR counterparty ~* %s)"
            " AND booked_at >= %s AND booked_at <= %s",
            (company, pattern, pattern, first, end),
        ).fetchall()
        if not payouts and store != "trendyol":
            continue
        total_native = Decimal("0")
        for d, amount, cur in payouts:
            c = cell(store, _month(d), NATIVE.get(store, "USD"))
            v = native(amount, cur, d, store)
            adjust(c, v, usd(amount, cur, d), "magaza", False)
            total_native += v
        adjustments.append(
            {
                "id": 0, "platform": store, "kanal": "magaza", "label": label,
                "start": first, "end": None, "amount": total_native, "currency": NATIVE.get(store, "USD"), "monthly": False,
                "note": note, "in_range": total_native,
            }
        )

    # Kendi mağazanın karttan çekilen platform ücreti mağaza maliyetidir
    for store, (company, pattern, label, note) in OWN_STORE_FEES.items():
        if store not in plats:
            continue
        fees = conn.execute(
            "SELECT booked_at, amount, currency FROM fin_transactions"
            " WHERE company_id = %s AND amount < 0 AND (description ~* %s OR counterparty ~* %s)"
            " AND booked_at >= %s AND booked_at <= %s",
            (company, pattern, pattern, start, end),
        ).fetchall()
        if not fees:
            continue
        total_native = Decimal("0")
        for d, amount, cur in fees:
            c = cell(store, _month(d), NATIVE.get(store, "USD"))
            v = native(amount, cur, d, store)
            adjust(c, v, usd(amount, cur, d), "magaza", False)
            total_native += v
        adjustments.append(
            {
                "id": 0, "platform": store, "kanal": "magaza", "label": label,
                "start": start, "end": None, "amount": total_native, "currency": NATIVE.get(store, "USD"), "monthly": False,
                "note": note, "in_range": total_native,
            }
        )

    # Kargo maliyeti: ay başına banka toplamı, platformlara kargo geliri oranında
    kargo_month: dict[str, Decimal] = defaultdict(Decimal)
    carriers: dict[str, Decimal] = defaultdict(Decimal)
    for d, cur, cp, amount in costs:
        v = usd(amount, cur, d)
        kargo_month[_month(d)] += v
        carriers[carrier_of(cp) or cp] += v
    all_gelir = {
        m: v
        for m, v in _kargo_gelir_all(conn, start, end, fx).items()
    }

    out_months = []
    for (platform, m), c in sorted(months.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        n, u = c["native"], c["usd"]
        share = (u["kargo_gelir"] / all_gelir[m]) if all_gelir.get(m) else Decimal("0")
        kargo_cost = kargo_month.get(m, Decimal("0")) * share if platform != "trendyol" else Decimal("0")
        # Kendi mağazanın kargo payı mağaza maliyetidir (kargo marjına girmez)
        store_share = (u["magaza_kargo_gelir"] / all_gelir[m]) if all_gelir.get(m) else Decimal("0")
        store_kargo = kargo_month.get(m, Decimal("0")) * store_share if platform != "trendyol" else Decimal("0")
        out_months.append(
            {
                "platform": platform,
                "month": m,
                "currency": c["currency"],
                **{k: n[k] for k in _KEYS},
                **{f"{k}_usd": u[k] for k in _KEYS},
                "kargo_maliyet_usd": round(kargo_cost, 2),
                "magaza_kargo_maliyet_usd": round(store_kargo, 2),
            }
        )

    sup: dict[tuple[str, str, int], dict[str, Any]] = {}
    for platform, kanal, cur, sid, name, d, satis, maliyet, siparis in sup_rows:
        r = sup.setdefault(
            (platform, kanal, sid),
            {"platform": platform, "kanal": kanal, "currency": cur, "supplier_id": sid, "name": name or ("Bilinmiyor" if not sid else f"#{sid}"),
             "satis": Decimal("0"), "maliyet": Decimal("0"), "siparis": 0, "satis_usd": Decimal("0"), "maliyet_usd": Decimal("0"),
             "yeniden": Decimal("0"), "yeniden_usd": Decimal("0"), "yeniden_siparis": 0, "ilk": d, "son": d},
        )
        r["satis"] += satis
        r["maliyet"] += maliyet
        r["siparis"] += siparis
        r["satis_usd"] += usd(satis, cur, d)
        r["maliyet_usd"] += usd(maliyet, cur, d)
        r["ilk"] = min(r["ilk"], d)
        r["son"] = max(r["son"], d)
    # Yeniden gönderimler maliyet ve siparişin içinde; ayrıca gösterilir (sipariş tablosu yalnız girişimci)
    for platform, cur, sid, d, maliyet, n in resend_rows:
        r = sup.get((platform, "girisimci", sid))
        if r is None:
            continue
        r["yeniden"] += maliyet
        r["yeniden_usd"] += usd(maliyet, cur, d)
        r["yeniden_siparis"] += n

    sellers: dict[tuple[int, str], dict[str, Any]] = {}

    def seller_row(sid: int, platform: str) -> dict[str, Any]:
        return sellers.setdefault(
            (sid, platform),
            {"seller_id": sid, "platform": platform, "name": seller_names.get(sid) or f"#{sid}", "siparis": 0, "satis_usd": Decimal("0"), "maliyet_usd": Decimal("0"),
             "yeniden_usd": Decimal("0"), "yeniden_siparis": 0, "kargo_gelir_usd": Decimal("0"), "etiket_usd": Decimal("0"), "etiketli": 0},
        )

    for sid, platform, cur, d, satis, maliyet, yeniden, n, n_yeniden in seller_product_rows:
        r = seller_row(sid, platform)
        r["siparis"] += n
        r["satis_usd"] += usd(satis, cur, d)
        r["maliyet_usd"] += usd(maliyet, cur, d)
        r["yeniden_usd"] += usd(yeniden or Decimal("0"), cur, d)
        r["yeniden_siparis"] += n_yeniden or 0
    for sid, platform, d, carrier, gelir, cost, n in seller_cargo_rows:
        r = seller_row(sid, platform)
        r["kargo_gelir_usd"] += gelir
        r["etiket_usd"] += usd(cost, LABEL_CURRENCY.get(carrier, "USD"), d)
        r["etiketli"] += n

    return {
        "start": start,
        "end": end,
        "platforms": plats,
        "scanned_from": scan_row[0] if scan_row else None,
        "scanned_until": scan_row[1] if scan_row else None,
        "months": out_months,
        "suppliers": sorted(sup.values(), key=lambda r: r["maliyet_usd"] - r["satis_usd"]),
        "sellers": [{k: round(v, 2) if isinstance(v, Decimal) else v for k, v in r.items()} for r in sellers.values() if r["siparis"] or r["etiketli"]],
        "adjustments": adjustments,
        "kargo_bank_usd": round(sum(kargo_month.values(), Decimal("0")), 2),
        "kargo_gelir_all_usd": round(sum(all_gelir.values(), Decimal("0")), 2),
        # light: yalnız aylık kalemler (gelir tablosu kartı); kargo mutabakatı ve firma kıyasları atlanır
        **({} if light else {
            "labels": label_profit(conn, start, end, platforms),
            "mutabakat": reconciliation(conn, fx, start, end, today),
            "gercek": real_margin(conn, fx),
            # Bugünkü avans / borç: firmanın panelinden elle girilen son bakiye; dönem başı kaydı yok
            "carriers": carrier_rows(carriers, manual_balances(manual_entries(conn)), fx, today, None, []),
        }),
        "fx_missing": sorted(fx.missing),
    }


_KEYS = (
    "urun_satis", "urun_maliyet", "tasarim_satis", "tasarim_maliyet", "hediye_satis", "hediye_maliyet",
    "kargo_gelir", "magaza_urun_maliyet", "magaza_tasarim_maliyet", "magaza_hediye_maliyet", "magaza_kargo_gelir", "duzeltme",
    "duzeltme_magaza", "duzeltme_aylik",
)


def _kargo_gelir_all(conn: psycopg.Connection, start: date, end: date, fx: FxTable) -> dict[str, Decimal]:
    """Bütün dolar platformlarının aylık kargo geliri (banka maliyetinin dağıtım tabanı)."""
    rows = conn.execute(
        """
        SELECT date_trunc('month', day)::date, currency, sum(amount) FROM fin_platform_days
        WHERE day >= %s AND day <= %s AND metric = 'kargo_gelir' AND platform <> 'trendyol' GROUP BY 1, 2
        """,
        (start, end),
    ).fetchall()
    out: dict[str, Decimal] = defaultdict(Decimal)
    for m, cur, amount in rows:
        out[_month(m)] += fx.to_usd(amount, cur, m) if cur != "USD" else amount
    return out


def carrier_rows(
    paid: Mapping[str, Decimal],
    now: Sequence[KargoBalance],
    fx: FxTable,
    today: date,
    opening_day: date | None,
    opening: Sequence[KargoBalance],
) -> list[dict[str, Any]]:
    """Kargo firması başına: dönemde bankadan ödenen, bugünkü avans ve borç, kullanılan.
    Kullanılan = ödenen − (avans artışı) + (borç artışı). Dönem başı bakiyesi kayıtlı değilse
    sıfır sayılır: bu yalnız başlangıçtan bugüne bakışta doğrudur (opening_day None döner)."""

    def to_usd(r: KargoBalance, d: date) -> Decimal:
        return fx.to_usd(r.amount, r.currency, d) if r.currency != "USD" else r.amount

    out: dict[str, dict[str, Any]] = {}

    def row(name: str) -> dict[str, Any]:
        return out.setdefault(name, {"name": name, "usd": Decimal("0"), "avans": Decimal("0"), "borc": Decimal("0"),
                                     "avans_basi": Decimal("0"), "borc_basi": Decimal("0"), "opening_day": opening_day})

    for name, v in paid.items():
        row(name)["usd"] += v
    for r in now:
        row(carrier_of(r.label) or r.label)[r.kind] += to_usd(r, today)
    for r in opening:
        row(carrier_of(r.label) or r.label)[f"{r.kind}_basi"] += to_usd(r, opening_day or today)
    for r in out.values():
        r["kullanilan"] = r["usd"] - (r["avans"] - r["avans_basi"]) + (r["borc"] - r["borc_basi"])
        for k in ("usd", "avans", "borc", "avans_basi", "borc_basi", "kullanilan"):
            r[k] = round(r[k], 2)
    return sorted(out.values(), key=lambda r: -r["kullanilan"])


# --- etiket dökümü (sipariş başı kargo maliyeti) ---------------------------------------------


def parse_labels(rows: Iterable[Mapping[str, str]]) -> list[tuple[str, str, Decimal, datetime, str]]:
    """Rexven etiket dökümü (CSV): id, platform_order_id, sold_platform, purchased_shipping_cost, order_date."""
    out = []
    for r in rows:
        order = (r.get("platform_order_id") or "").strip()
        raw = (r.get("purchased_shipping_cost") or "").strip()
        if not order or not raw:
            continue
        at = datetime.fromisoformat(r["order_date"].strip())  # "2026-11-30 12:13:16.041+01"
        out.append((order, (r.get("sold_platform") or "").strip().lower(), Decimal(raw), at, (r.get("id") or "").strip()))
    return out


def save_labels(conn: psycopg.Connection, labels: Sequence[tuple[str, str, Decimal, datetime, str]]) -> int:
    """Upsert (aynı dökümü yeniden yüklemek güvenli)."""
    conn.execute(ORDER_SQL)
    conn.execute("CREATE TEMP TABLE _labels (LIKE fin_shipping_labels) ON COMMIT DROP")
    with conn.cursor() as cur:
        with cur.copy("COPY _labels (order_id, carrier, cost, ordered_at, label_id) FROM STDIN") as copy:
            for row in {r[0]: r for r in labels}.values():
                copy.write_row(row)
        cur.execute(
            """
            INSERT INTO fin_shipping_labels (order_id, carrier, cost, ordered_at, label_id)
            SELECT order_id, carrier, cost, ordered_at, label_id FROM _labels
            ON CONFLICT (order_id) DO UPDATE SET carrier = EXCLUDED.carrier, cost = EXCLUDED.cost, ordered_at = EXCLUDED.ordered_at,
                label_id = EXCLUDED.label_id
            """
        )
        return cur.rowcount


def label_profit(conn: psycopg.Connection, start: date, end: date, plats: Sequence[str]) -> dict[str, Any]:
    """Kargo firması × platform: cüzdandan alınan kargo − etiket maliyeti (sipariş eşleşmesiyle).
    Eşleşmeyenler ayrıca sayılır: geliri olup etiketi bulunmayan, etiketi olup cüzdanda kargo
    ödemesi olmayan siparişler."""
    conn.execute(ORDER_SQL)
    rng = conn.execute("SELECT min(ordered_at AT TIME ZONE 'Europe/Istanbul')::date, max(ordered_at AT TIME ZONE 'Europe/Istanbul')::date FROM fin_shipping_labels").fetchone()
    if not rng or not rng[0]:
        return {"from": None, "until": None, "rows": [], "no_label": None, "no_wallet": None}
    a, b = max(start, rng[0]), min(end, rng[1])
    base = """
        WITH o AS (
            SELECT order_id, min(platform) AS platform, sum(kargo_gelir) AS gelir FROM fin_platform_orders
            WHERE day >= %(a)s AND day <= %(b)s AND platform = ANY(%(p)s) GROUP BY order_id
        ), l AS (
            SELECT order_id, carrier, cost FROM fin_shipping_labels
            WHERE (ordered_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %(a)s AND %(b)s AND carrier <> ALL(%(tl)s)
        )
    """
    args = {"a": a, "b": b, "p": list(plats), "tl": list(LABEL_CURRENCY)}
    rows = conn.execute(
        base + """
        SELECT l.carrier, o.platform, count(*), sum(o.gelir), sum(l.cost)
        FROM o JOIN l USING (order_id) WHERE o.gelir > 0 GROUP BY 1, 2
        """,
        args,
    ).fetchall()
    no_label = conn.execute(base + "SELECT count(*), coalesce(sum(o.gelir), 0) FROM o LEFT JOIN l USING (order_id) WHERE l.order_id IS NULL AND o.gelir > 0", args).fetchone()
    no_wallet = conn.execute(
        base + "SELECT count(*), coalesce(sum(l.cost), 0) FROM l LEFT JOIN fin_platform_orders x USING (order_id) WHERE x.order_id IS NULL",
        args,
    ).fetchone()
    return {
        "from": a,
        "until": b,
        "rows": [
            {"carrier": LABEL_CARRIER.get(r[0], r[0]), "platform": r[1], "siparis": r[2], "gelir": round(r[3], 2), "maliyet": round(r[4], 2)}
            for r in rows
        ],
        "no_label": {"siparis": no_label[0], "gelir": round(no_label[1], 2)} if no_label else None,
        "no_wallet": {"siparis": no_wallet[0], "maliyet": round(no_wallet[1], 2)} if no_wallet else None,
    }


# --- kargo mutabakatı ---------------------------------------------------------------------------

MANUAL_SQL = """
CREATE TABLE IF NOT EXISTS fin_kargo_manual (
    id         bigserial PRIMARY KEY,
    carrier    text NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('odeme', 'bakiye')),
    day        date NOT NULL,
    amount     numeric(14, 2) NOT NULL,
    currency   text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    note       text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE fin_kargo_manual ENABLE ROW LEVEL SECURITY;
"""


def manual_entries(conn: psycopg.Connection) -> list[dict[str, Any]]:
    conn.execute(MANUAL_SQL)
    rows = conn.execute("SELECT id, carrier, kind, day, amount, currency, note FROM fin_kargo_manual ORDER BY day DESC, id DESC").fetchall()
    return [dict(zip(("id", "carrier", "kind", "day", "amount", "currency", "note"), r)) for r in rows]


def add_manual(conn: psycopg.Connection, carrier: str, kind: str, day: date, amount: Decimal, currency: str, note: str) -> int:
    conn.execute(MANUAL_SQL)
    row = conn.execute(
        "INSERT INTO fin_kargo_manual (carrier, kind, day, amount, currency, note) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (carrier, kind, day, amount, currency, note),
    ).fetchone()
    return int(row[0])


def delete_manual(conn: psycopg.Connection, entry_id: int) -> bool:
    conn.execute(MANUAL_SQL)
    return conn.execute("DELETE FROM fin_kargo_manual WHERE id = %s", (entry_id,)).rowcount > 0


# Kargo kategorisinde olup etiket satmayan servisler (takip): mutabakata girmez
NOT_SHIPPING = frozenset({"17track"})


def reconcile(
    used: Mapping[str, Decimal],
    paid: Mapping[str, Decimal],
    balance: Mapping[str, tuple[Decimal, str, date | None]],
) -> list[dict[str, Any]]:
    """Firma başına: etiket kullanımı, bankadan (ve elle) ödenen, bugünkü bakiye.
    Açılış = bakiye − ödenen + kullanılan: dönem başında hesapta olması gereken avans.
    Dönemde başlayan bir firmada sıfıra yakın olmalı; büyük artı = bulunamayan ödeme,
    eksi = kullanımdan fazla ödeme (etiket dökümünde olmayan kullanım ya da başka iş)."""
    out = []
    for name in sorted(set(used) | set(paid) | set(balance)):
        if name in NOT_SHIPPING or not (used.get(name) or paid.get(name) or (balance.get(name) or (0,))[0]):
            continue
        bal = balance.get(name)
        u, p = used.get(name, Decimal("0")), paid.get(name, Decimal("0"))
        out.append(
            {
                "carrier": name,
                "kullanilan": round(u, 2),
                "odenen": round(p, 2),
                "bakiye": round(bal[0], 2) if bal else None,
                "bakiye_kaynak": bal[1] if bal else None,
                "bakiye_gun": bal[2] if bal else None,
                "acilis": round(bal[0] - p + u, 2) if bal else round(u - p, 2),
            }
        )
    return sorted(out, key=lambda r: -max(r["kullanilan"], r["odenen"]))


def reconciliation(conn: psycopg.Connection, fx: FxTable, start: date, end: date, today: date) -> dict[str, Any]:
    """Etiket dökümünün kapsadığı dönemde kargo firması başına mutabakat (dolar)."""
    conn.execute(ORDER_SQL)
    rng = conn.execute("SELECT min(ordered_at AT TIME ZONE 'Europe/Istanbul')::date, max(ordered_at AT TIME ZONE 'Europe/Istanbul')::date FROM fin_shipping_labels").fetchone()
    if not rng or not rng[0]:
        return {"from": None, "until": None, "rows": [], "manual": manual_entries(conn)}
    a, b = max(start, rng[0]), min(end, today)

    def usd(amount: Decimal, cur: str, d: date) -> Decimal:
        return fx.to_usd(amount, cur, d) if cur != "USD" else amount

    used: dict[str, Decimal] = defaultdict(Decimal)
    for carrier, d, cost in conn.execute(
        """
        SELECT carrier, (ordered_at AT TIME ZONE 'Europe/Istanbul')::date AS d, sum(cost) FROM fin_shipping_labels
        WHERE (ordered_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %s AND %s GROUP BY 1, 2
        """,
        (a, b),
    ).fetchall():
        used[LABEL_CARRIER.get(carrier, carrier)] += usd(Decimal(cost), LABEL_CURRENCY.get(carrier, "USD"), d)
    paid: dict[str, Decimal] = defaultdict(Decimal)
    for d, cur, cp, amount in kargo_costs(conn, a, b):
        name = carrier_of(cp)
        if name:
            paid[name] += usd(amount, cur, d)
    manual = manual_entries(conn)
    balance: dict[str, tuple[Decimal, str, date | None]] = {}
    for m in manual:
        if m["kind"] == "odeme" and a <= m["day"] <= b:
            paid[m["carrier"]] += usd(Decimal(m["amount"]), m["currency"], m["day"])
    # Bakiye: elle girilen / firma panelinden gelen son değer; kaynak notu kaydın notları
    from pusula.finance.sources import kargo_source

    for name, entries in current_balances(manual).items():
        d = max(m["day"] for m in entries)
        note = kargo_source([(m["note"], m["day"]) for m in entries])
        balance[name] = (sum((usd(Decimal(m["amount"]), m["currency"], m["day"]) for m in entries), Decimal("0")), note, d)
    return {"from": a, "until": b, "rows": reconcile(used, paid, balance), "manual": manual, "bills": bill_check(conn, a, b)}


# --- kargo kontrolleri: rastgele sipariş örnekleri ve fiyat uyarıları ---------------------------

SPOT_BUCKETS = 5
LOW_MARGIN = Decimal("0.10")
ALERT_RECENT_DAYS = 7
ALERT_BASE_DAYS = 28
PRICE_JUMP = Decimal("0.15")
# Satıcıdan kesilen de neredeyse aynı oranda arttıysa ürün/ülke karışımı değişmiştir (ör. küçükler
# InkTeo'ya, büyükler Nestshipper'a geçti): maliyet artışı kesilenden bu kadar fazla değilse uyarı yok
PRICE_GAP = Decimal("0.05")
MARGIN_DROP = Decimal("5")  # puan
LOSS_MIN_USD = Decimal("100")
LOSS_MIN_SHARE = Decimal("0.02")
LOSS_MIN_ORDERS = 5  # tek tük sipariş uyarı üretmesin
MIN_ORDERS = 50

_MATCHED = """
    WITH o AS (SELECT order_id, min(platform) AS platform, sum(kargo_gelir) AS gelir FROM fin_platform_orders GROUP BY order_id),
    l AS (
        SELECT order_id, carrier, cost, label_id, (ordered_at AT TIME ZONE 'Europe/Istanbul')::date AS d FROM fin_shipping_labels
        WHERE carrier <> ALL(%(tl)s)
    )
"""


def spot_checks(conn: psycopg.Connection, start: date, end: date, seed: str) -> list[dict[str, Any]]:
    """Bağımsız sipariş örnekleri: yalnız kargo firmasının kendi dökümünde aynı etiketin bulunduğu
    siparişler (ShipHunt: Order Ref = Rexven etiket numarası). Firma başına dönem SPOT_BUCKETS
    dilime bölünür, her dilimden rastgele bir sipariş: satıcıdan kesilen ↔ Rexven kaydı ↔ firmanın
    kestiği (etiket − iade + ek ücret). Aynı tohum aynı örnekleri verir."""
    conn.execute(ORDER_SQL)
    conn.execute(BILL_SQL)
    rows = conn.execute(
        _MATCHED
        + """
        , m AS (
            SELECT l.carrier, l.d, l.order_id, o.platform, o.gelir, l.cost, fl.amount AS firma,
                   floor((l.d - %(a)s::date) * %(n)s::numeric / (%(b)s::date - %(a)s::date + 1)) AS dilim
            FROM l JOIN o USING (order_id) JOIN fin_carrier_labels fl ON fl.ref = l.label_id
            -- Rexven numarası gönderiye ait: firmada iptal edilip başka firmayla kesilen gönderi eşleşmesin
            JOIN unnest(%(keys)s::text[], %(names)s::text[]) AS km(k, n) ON km.k = l.carrier AND km.n = fl.carrier
            WHERE o.gelir > 0 AND l.d BETWEEN %(a)s AND %(b)s
        ), r AS (
            SELECT *, row_number() OVER (PARTITION BY carrier, dilim ORDER BY md5(order_id || %(seed)s)) AS sira FROM m
        )
        SELECT carrier, d, order_id, platform, gelir, cost, firma FROM r WHERE sira = 1 ORDER BY carrier, d
        """,
        {"a": start, "b": end, "n": SPOT_BUCKETS, "seed": seed, "tl": list(LABEL_CURRENCY),
         "keys": list(LABEL_CARRIER), "names": list(LABEL_CARRIER.values())},
    ).fetchall()
    out = []
    for carrier, d, order_id, platform, gelir, cost, firma in rows:
        gelir, cost, real = Decimal(gelir), Decimal(cost), Decimal(firma)
        margin = (gelir - real) / gelir if gelir else Decimal("0")
        out.append(
            {
                "carrier": LABEL_CARRIER.get(carrier, carrier), "day": d, "order_id": order_id, "platform": platform,
                "kesilen": round(gelir, 2), "etiket": round(cost, 2), "fark": round(gelir - real, 2),
                "firma": round(real, 2),
                "marj": float(round(margin * 100, 1)),
                "durum": "zarar" if real > gelir else "dusuk" if margin < LOW_MARGIN else "ok",
            }
        )
    return out


def spot_weeks(conn: psycopg.Connection, start: date, end: date, seed: str) -> list[dict[str, Any]]:
    """Etiket numarası vermeyen firma dökümleri (Parknes, Nestshipper): firma başına rastgele
    SPOT_BUCKETS hafta; etiket başına firmanın kestiği ↔ Rexven kaydı ↔ satıcıdan kesilen. Hesabı eksik
    firma alınmaz. Rexven penceresi LABEL_LAG kadar geriden alınır; hafta sınırında yine az kayma olur."""
    import hashlib

    conn.execute(ORDER_SQL)
    conn.execute(BILL_SQL)
    with_refs = {r[0] for r in conn.execute("SELECT DISTINCT carrier FROM fin_carrier_labels").fetchall()}
    out = []
    for bc in bill_check(conn, start, end):
        if bc["eksik"] or bc["carrier"] in with_refs:
            continue
        first = bc["from"] - timedelta(days=bc["from"].weekday())
        weeks = []
        w = first
        while w + timedelta(days=6) <= bc["until"]:
            if w >= bc["from"]:
                weeks.append(w)
            w += timedelta(days=7)
        weeks.sort(key=lambda x: hashlib.md5(f"{bc['carrier']}{x}{seed}".encode()).hexdigest())
        for w in sorted(weeks[:SPOT_BUCKETS]):
            b = w + timedelta(days=6)
            n_f, firma = conn.execute(
                "SELECT coalesce(sum(labels), 0), coalesce(sum(amount), 0) FROM fin_carrier_bills"
                " WHERE carrier = %s AND (%s::text IS NULL OR account = %s) AND day BETWEEN %s AND %s",
                (bc["_firma"], bc["_hesap"], bc["_hesap"], w, b),
            ).fetchone()
            n_r, rex, sat = _label_side(conn, bc["_keys"], w - LABEL_LAG, b - LABEL_LAG, BILL_TZ, bc["_sup"])
            if not n_f or not n_r or not sat:
                continue
            # Hafta sınırında etiket adedi kayar: etiket başına karşılaştırılır
            firma_b, rex_b, sat_b = Decimal(firma) / n_f, rex / n_r, sat / n_r
            out.append({
                "carrier": bc["carrier"], "from": w, "until": b, "firma_adet": int(n_f), "rexven_adet": n_r,
                "firma": round(firma_b, 2), "rexven": round(rex_b, 2), "satici": round(sat_b, 2),
                "kayit_marj": float(round((sat_b - rex_b) / sat_b * 100, 1)),
                "gercek_marj": float(round((sat_b - firma_b) / sat_b * 100, 1)),
            })
    return out


def spot_missing(conn: psycopg.Connection, start: date, end: date) -> list[str]:
    """Dönemde etiketi olup kendi dökümü yüklenmemiş (ya da hesabı eksik) firmalar."""
    conn.execute(BILL_SQL)
    have = {bc["_firma"] for bc in bill_check(conn, start, end) if not bc["eksik"]}
    have |= {r[0] for r in conn.execute("SELECT DISTINCT carrier FROM fin_carrier_labels").fetchall()}
    used = conn.execute(
        "SELECT DISTINCT carrier FROM fin_shipping_labels WHERE (ordered_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %s AND %s", (start, end)
    ).fetchall()
    return sorted({LABEL_CARRIER.get(r[0], r[0]) for r in used} - have - {"Elle yüklenen", "Yurt içi"})


def day_text(d: date) -> str:
    return d.strftime("%d.%m")


def kargo_alerts(conn: psycopg.Connection) -> dict[str, Any]:
    """Son ALERT_RECENT_DAYS gün ile önceki ALERT_BASE_DAYS gün (etiket dökümünün son gününe göre):
    zararına etiket, etiket başı maliyet artışı, marj düşüşü. Her uyarıda en kötü üç sipariş."""
    conn.execute(ORDER_SQL)
    last = conn.execute("SELECT max((ordered_at AT TIME ZONE 'Europe/Istanbul')::date) FROM fin_shipping_labels").fetchone()
    if not last or not last[0]:
        return {"until": None, "alerts": []}
    b = last[0]
    a = b - timedelta(days=ALERT_RECENT_DAYS - 1)
    base_a = a - timedelta(days=ALERT_BASE_DAYS)
    stats = conn.execute(
        _MATCHED
        + """
        SELECT l.carrier, l.d >= %(a)s AS yeni, count(*), sum(o.gelir), sum(l.cost),
               count(*) FILTER (WHERE l.cost > o.gelir), coalesce(sum(l.cost - o.gelir) FILTER (WHERE l.cost > o.gelir), 0)
        FROM l JOIN o USING (order_id)
        WHERE o.gelir > 0 AND l.d BETWEEN %(base_a)s AND %(b)s GROUP BY 1, 2
        """,
        {"a": a, "b": b, "base_a": base_a, "tl": list(LABEL_CURRENCY)},
    ).fetchall()
    by: dict[str, dict[bool, tuple[int, Decimal, Decimal, int, Decimal]]] = defaultdict(dict)
    for carrier, yeni, n, gelir, cost, loss_n, loss in stats:
        by[carrier][bool(yeni)] = (int(n), Decimal(gelir), Decimal(cost), int(loss_n), Decimal(loss))
    alerts = []
    for carrier, s in by.items():
        name = LABEL_CARRIER.get(carrier, carrier)
        new, old = s.get(True), s.get(False)
        if not new:
            continue
        n, gelir, cost, loss_n, loss = new
        if loss >= LOSS_MIN_USD or (loss_n >= LOSS_MIN_ORDERS and Decimal(loss_n) / n >= LOSS_MIN_SHARE):
            alerts.append({"carrier": name, "kind": "zarar", "carrier_key": carrier,
                           "text": f"{loss_n} siparişte etiket, satıcıdan kesilen kargodan pahalı (toplam {loss:.0f} $ zarar)"})
        if old and n >= MIN_ORDERS and old[0] >= MIN_ORDERS:
            per_new, per_old = cost / n, old[2] / old[0]
            ch_new, ch_old = gelir / n, old[1] / old[0]
            if per_old and ch_old and per_new / per_old - 1 >= PRICE_JUMP and (per_new / per_old) - (ch_new / ch_old) >= PRICE_GAP:
                alerts.append({"carrier": name, "kind": "fiyat", "carrier_key": carrier,
                               "text": f"Etiket başı maliyet {per_old:.2f} $ → {per_new:.2f} $ (%{(per_new / per_old - 1) * 100:.0f} artış); "
                                       f"satıcıdan kesilen {ch_old:.2f} $ → {ch_new:.2f} $ (%{(ch_new / ch_old - 1) * 100:.0f})"})
            m_new = (gelir - cost) / gelir * 100 if gelir else Decimal("0")
            m_old = (old[1] - old[2]) / old[1] * 100 if old[1] else Decimal("0")
            if m_old - m_new >= MARGIN_DROP:
                alerts.append({"carrier": name, "kind": "marj", "carrier_key": carrier,
                               "text": f"Kargo marjı %{m_old:.1f} → %{m_new:.1f} ({m_old - m_new:.1f} puan düşüş)"})
    # Firma faturası tüm kapsamıyla: Rexven sipariş gününü, firma etiket gününü yazar; kısa
    # pencerede gönderiler sınırdan kayar ve fark büyük görünür
    for bc in bill_check(conn, date(2000, 1, 1), b):
        if bc["uyari"]:
            alerts.append({"carrier": bc["carrier"], "kind": "fatura", "carrier_key": None,
                           "text": f"Firma {day_text(bc['from'])}–{day_text(bc['until'])} arasında {bc['fatura_adet']} etiket / {bc['fatura']:.0f} $ kesmiş, "
                                   f"Rexven'de {bc['rexven_adet']} etiket / {bc['rexven']:.0f} $ var: {bc['fark']:.0f} $ fazla"})
    for al in alerts:
        if al["carrier_key"] is None:
            al.pop("carrier_key")
            al["orders"] = []
            continue
        al["orders"] = [
            {"day": r[0], "order_id": r[1], "kesilen": round(Decimal(r[2]), 2), "etiket": round(Decimal(r[3]), 2)}
            for r in conn.execute(
                _MATCHED
                + """
                SELECT l.d, l.order_id, o.gelir, l.cost FROM l JOIN o USING (order_id)
                WHERE o.gelir > 0 AND l.carrier = %(c)s AND l.d BETWEEN %(a)s AND %(b)s
                ORDER BY o.gelir - l.cost LIMIT 3
                """,
                {"a": a, "b": b, "c": al.pop("carrier_key"), "tl": list(LABEL_CURRENCY)},
            ).fetchall()
        ]
    return {"from": a, "until": b, "alerts": alerts}



# --- kargo firmasının kendi faturası (ör. Parknes gönderi dökümü) ↔ Rexven etiket kaydı ---------

BILL_SQL = """
CREATE TABLE IF NOT EXISTS fin_carrier_bills (
    carrier  text NOT NULL,
    day      date NOT NULL,
    labels   integer NOT NULL,
    amount   numeric(14, 2) NOT NULL,
    source   text NOT NULL DEFAULT '',
    PRIMARY KEY (carrier, day)
);
ALTER TABLE fin_carrier_bills ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_carrier_bills ADD COLUMN IF NOT EXISTS account text NOT NULL DEFAULT '';
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid
                   WHERE c.relname = 'fin_carrier_bills' AND i.indisprimary AND array_length(i.indkey, 1) = 3) THEN
        ALTER TABLE fin_carrier_bills DROP CONSTRAINT IF EXISTS fin_carrier_bills_pkey;
        ALTER TABLE fin_carrier_bills ADD PRIMARY KEY (carrier, account, day);
    END IF;
END $$;

-- Firma dökümünden etiket başı net kesinti (etiket − iade + ek ücret); ref = Rexven etiket numarası
CREATE TABLE IF NOT EXISTS fin_carrier_labels (
    carrier  text NOT NULL,
    ref      text NOT NULL,
    day      date NOT NULL,
    amount   numeric(12, 2) NOT NULL,
    PRIMARY KEY (carrier, ref)
);
CREATE INDEX IF NOT EXISTS fin_carrier_labels_ref ON fin_carrier_labels (ref);

-- Firmanın hangi hesabı hangi üreticinin gönderisini taşır (Nestshipper Atölye = Atölye'nin ürettikleri).
-- Eşlemesi olmayan hesap kalan üreticilerin gönderilerini taşır.
CREATE TABLE IF NOT EXISTS fin_carrier_account_suppliers (
    carrier     text NOT NULL,
    account     text NOT NULL,
    supplier_id bigint NOT NULL,
    PRIMARY KEY (carrier, account, supplier_id)
);
ALTER TABLE fin_carrier_account_suppliers ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_carrier_labels ENABLE ROW LEVEL SECURITY;
"""
# Firma faturası hangi Rexven etiket satırıyla karşılaştırılır (etiket dökümündeki sold_platform)
BILL_LABELS = {
    "Parknes (DHL)": ("parkbey",), "ShipHunt": ("shiphunt",), "Nestshipper": ("nestshipper",),
    "InkTeo": ("inkteo",), "Mysys Shipping": ("mysys",), "FedEx": ("fedex",),
}
# Rexven'in tek etiket satırı firmada birden çok hesaba bölünür: hepsi yüklenmeden karşılaştırılmaz
BILL_ACCOUNTS = {"Nestshipper": ("Aspol", "Atolye")}
BILL_GAP_SHARE = Decimal("0.01")
# Rexven sipariş gününü yazar, firma etiketin kesildiği günü: firma günü ortalama 1 gün sonra
# (Parknes ve ShipHunt günlük kıyasında sapma 1 gün kaydırınca en düşük)
LABEL_LAG = timedelta(days=1)
BILL_GAP_USD = Decimal("500")
# Firma faturası ABD saatine göre (Parknes Teksas): gün sınırı kaymasın
BILL_TZ = "America/Chicago"


def save_bills(conn: psycopg.Connection, carrier: str, days: Mapping[date, tuple[int, Decimal]], source: str, account: str = "") -> int:
    """Dosyanın kapsadığı günler silinip yeniden yazılır (aynı döküm tekrar yüklenebilir)."""
    conn.execute(BILL_SQL)
    if not days:
        return 0
    conn.execute("DELETE FROM fin_carrier_bills WHERE carrier = %s AND account = %s AND day BETWEEN %s AND %s", (carrier, account, min(days), max(days)))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fin_carrier_bills (carrier, account, day, labels, amount, source) VALUES (%s, %s, %s, %s, %s, %s)",
            [(carrier, account, d, n, round(v, 2), source) for d, (n, v) in sorted(days.items())],
        )
    return len(days)


def bill_check(conn: psycopg.Connection, start: date, end: date) -> list[dict[str, Any]]:
    """Firma başına, faturanın kapsadığı günlerde: firmanın kestiği ↔ Rexven'in kaydettiği etiket."""
    conn.execute(BILL_SQL)
    # Rexven dökümünün son günü yarım olabilir (döküm gün içinde alınır): bir gün öncesine kadar
    last = conn.execute(f"SELECT max((ordered_at AT TIME ZONE '{BILL_TZ}')::date) FROM fin_shipping_labels").fetchone()
    if not last or not last[0]:
        return []
    end = min(end, last[0] - timedelta(days=1))
    out = []
    mapping: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for c, acc, sid in conn.execute("SELECT carrier, account, supplier_id FROM fin_carrier_account_suppliers").fetchall():
        mapping[c][acc].append(int(sid))
    detail = conn.execute("SELECT max(day) FROM fin_platform_order_products").fetchone()
    detail_until = detail[0] if detail and detail[0] else None
    for carrier, keys in BILL_LABELS.items():
        spans = {
            acc: (lo, hi)
            for acc, lo, hi in conn.execute(
                "SELECT account, min(day), max(day) FROM fin_carrier_bills WHERE carrier = %s AND day BETWEEN %s AND %s GROUP BY account",
                (carrier, start, end),
            ).fetchall()
        }
        if not spans:
            continue
        missing = [acc for acc in BILL_ACCOUNTS.get(carrier, ()) if acc not in spans]
        if missing and mapping.get(carrier) and detail_until:
            # Hesabı eksik ama hangi hesabın hangi üreticiyi taşıdığı biliniyor: yüklenen hesap kendi
            # payıyla karşılaştırılır (sipariş üreticisi cüzdan taramasından; ORDER_DETAIL_FROM sonrası)
            mapped = mapping[carrier]
            others = sorted({sid for ids in mapped.values() for sid in ids})
            for acc, (lo, hi) in sorted(spans.items()):
                a, b = max(lo, ORDER_DETAIL_FROM), min(hi, detail_until, end)
                if a > b:
                    continue
                sup = (mapped[acc], True) if acc in mapped else (others, False)
                n, billed = conn.execute(
                    "SELECT coalesce(sum(labels), 0), coalesce(sum(amount), 0) FROM fin_carrier_bills"
                    " WHERE carrier = %s AND account = %s AND day BETWEEN %s AND %s",
                    (carrier, acc, a, b),
                ).fetchone()
                n_r, rex, _sat = _label_side(conn, keys, a, b, BILL_TZ, sup)
                billed = Decimal(billed)
                out.append({
                    "carrier": f"{carrier} · {acc}", "from": a, "until": b,
                    "fatura_adet": int(n), "fatura": round(billed, 2), "rexven_adet": n_r, "rexven": round(rex, 2),
                    "fark": round(billed - rex, 2), "eksik": [],
                    "uyari": billed - rex >= BILL_GAP_USD and rex > 0 and (billed - rex) / rex >= BILL_GAP_SHARE,
                    "_firma": carrier, "_keys": list(keys), "_hesap": acc, "_sup": [sup[0], sup[1]],
                })
            continue
        # Birden çok hesap: yalnız hepsinin kapsadığı günler
        a, b = max(v[0] for v in spans.values()), min(v[1] for v in spans.values())
        if a > b:
            continue
        n, billed = conn.execute(
            "SELECT coalesce(sum(labels), 0), coalesce(sum(amount), 0) FROM fin_carrier_bills WHERE carrier = %s AND day BETWEEN %s AND %s",
            (carrier, a, b),
        ).fetchone()
        used = conn.execute(
            f"""
            SELECT count(*), coalesce(sum(cost), 0) FROM fin_shipping_labels
            WHERE carrier = ANY(%s) AND (ordered_at AT TIME ZONE '{BILL_TZ}')::date BETWEEN %s AND %s
            """,
            (list(keys), a, b),
        ).fetchone()
        billed, rex = Decimal(billed), Decimal(used[1])
        out.append(
            {
                "carrier": carrier, "from": a, "until": b,
                "fatura_adet": int(n), "fatura": round(billed, 2),
                "rexven_adet": int(used[0]), "rexven": round(rex, 2),
                "fark": round(billed - rex, 2),
                "eksik": missing,
                "uyari": not missing and billed - rex >= BILL_GAP_USD and rex > 0 and (billed - rex) / rex >= BILL_GAP_SHARE,
                "_firma": carrier, "_keys": list(keys), "_hesap": None, "_sup": None,
            }
        )
    return out


def save_account_suppliers(conn: psycopg.Connection, carrier: str, account: str, supplier_ids: Sequence[int]) -> None:
    conn.execute(BILL_SQL)
    conn.execute("DELETE FROM fin_carrier_account_suppliers WHERE carrier = %s AND account = %s", (carrier, account))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fin_carrier_account_suppliers (carrier, account, supplier_id) VALUES (%s, %s, %s)",
            [(carrier, account, sid) for sid in supplier_ids],
        )


# --- firma panel dökümleri: cüzdan hareketleri → gün başına net kesinti, etiket başı kesinti, bakiye ---

# Kargo maliyeti sayılan hareketler (yükleme, transfer, tazminat sayılmaz)
NEST_COST = frozenset({"Label purchase", "Label refund", "Carrier adjustment", "Carrier adjustment (manual)"})
SHIPHUNT_COST = frozenset({"charge", "refund", "adjustment_charge", "adjustment_refund"})


@dataclass
class Ledger:
    """Firma cüzdan dökümünün özeti: gün başına (etiket adedi, net kesinti), etiket başı net kesinti
    (Rexven etiket numarasıyla; yalnız döküm veriyorsa) ve son bakiye."""

    days: dict[date, list[Any]] = field(default_factory=lambda: defaultdict(lambda: [0, Decimal("0")]))
    labels: dict[str, list[Any]] = field(default_factory=dict)
    balance: tuple[datetime, Decimal] | None = None

    def add(self, at: datetime, kind: str, amount: Decimal, ref: str = "") -> None:
        d = self.days[at.date()]
        d[1] -= amount  # dökümde kesinti eksi: maliyet artı yazılır
        if kind in ("Label purchase", "charge"):
            d[0] += 1
        elif kind in ("Label refund", "refund"):  # iptal edilen etiket sayılmaz
            d[0] -= 1
        if ref:
            lab = self.labels.setdefault(ref, [at.date(), Decimal("0")])
            lab[1] -= amount

    def seen(self, at: datetime, balance: Decimal) -> None:
        if self.balance is None or at >= self.balance[0]:
            self.balance = (at, balance)


def parse_nestshipper(rows: Iterable[Sequence[Any]], ledger: Ledger | None = None) -> Ledger:
    """Nestshipper wallet-transactions (Date, Type, Description, Order, Tracking, Amount, Balance after, Status).
    Tarih ABD saatiyle yazılı (saat dilimi yok); dosyalar üst üste eklenebilir."""
    led = ledger or Ledger()
    for r in rows:
        if len(r) < 7 or not r[0] or r[0] == "Date" or r[5] in (None, ""):
            continue
        at = r[0] if isinstance(r[0], datetime) else datetime.fromisoformat(str(r[0]).strip())
        amount = Decimal(str(r[5]))
        if str(r[1]) in NEST_COST:
            led.add(at, str(r[1]), amount)
        if r[6] not in (None, ""):
            led.seen(at, Decimal(str(r[6])))
    return led


def parse_shiphunt(rows: Iterable[Mapping[str, str]]) -> Ledger:
    """ShipHunt işlem dökümü (CSV): Date (UTC), Type, Order Ref (= Rexven etiket numarası),
    Signed Amount (USD), Balance After (USD). Gün ABD (Chicago) saatine göre."""
    from zoneinfo import ZoneInfo

    chicago = ZoneInfo(BILL_TZ)
    led = Ledger()
    for r in rows:
        raw = (r.get("Signed Amount (USD)") or "").strip()
        if not raw or not r.get("Date"):
            continue
        at = datetime.fromisoformat(r["Date"].replace("Z", "+00:00")).astimezone(chicago).replace(tzinfo=None)
        if r.get("Type") in SHIPHUNT_COST:
            led.add(at, str(r["Type"]), Decimal(raw), (r.get("Order Ref") or "").strip())
        if (r.get("Balance After (USD)") or "").strip():
            led.seen(at, Decimal(r["Balance After (USD)"]))
    return led


def _istanbul_to_chicago(at: datetime) -> datetime:
    """Türkiye saatiyle yazılmış dökümün zamanı → firma günü için ABD (Chicago) saati."""
    from zoneinfo import ZoneInfo

    return at.replace(tzinfo=TZ).astimezone(ZoneInfo(BILL_TZ)).replace(tzinfo=None)


def parse_inkteo(rows: Iterable[Sequence[Any]]) -> Ledger:
    """InkTeo fatura dökümü (#, Order #, Product, Style, Shipping, Total, Payment, Date (UTC+3),
    Tracking number): "Shipping label" kesinti, "Shipping label refund" iade (eksi tutar)."""
    led = Ledger()
    for r in rows:
        if len(r) < 8 or not isinstance(r[7], datetime) or r[5] in (None, ""):
            continue
        product = str(r[2] or "").strip().lower()
        if not product.startswith("shipping label"):
            continue
        kind = "Label refund" if "refund" in product else "Label purchase"
        led.add(_istanbul_to_chicago(r[7]), kind, -Decimal(str(r[5])))
    return led


def parse_mysys(rows: Iterable[Sequence[Any]]) -> Ledger:
    """Mysys cüzdan dökümü (WhBoughtDepositList): Tutar (eksi: kesinti), Bakiye, Açıklama, ADD_DATE
    (Türkiye saati). Yalnız etiket ödemesi ve iadesi maliyettir; yükleme bakiyeyi değiştirir."""
    led = Ledger()
    for r in rows:
        if len(r) < 13 or not isinstance(r[12], datetime) or r[5] in (None, ""):
            continue
        at = _istanbul_to_chicago(r[12])
        text = str(r[9] or "")
        if text.startswith("Cargo Label Payment"):
            led.add(at, "Label purchase", Decimal(str(r[5])))
        elif text.startswith("Cargo Label Refund"):
            led.add(at, "Label refund", Decimal(str(r[5])))
        if r[6] not in (None, ""):
            led.seen(at, Decimal(str(r[6])))
    return led


# FedEx TR hesabından depolarımıza giden toplu gönderiler (depo ikmali): satıcıya yansıtılmaz,
# etiket karşılaştırmasına girmez (ayrıca toplanır)
FEDEX_BULK_RECIPIENTS = ("ASPOL PRINT", "REXVEN GMBH")


def parse_fedex(rows: Iterable[Sequence[Any]]) -> tuple[dict[date, list[Any]], dict[date, Decimal]]:
    """FedEx TR fatura dökümü (Türkçe sütun adlarıyla, gönderi başına satır, TL). Gönderi tutarı
    "Havayolu Konşimentosu Toplam Tutar" (Orijinal Ödenecek Tutar fatura toplamıdır, satırlarda
    tekrarlanır). Taşıma ve gümrük vergisi ayrı satırdır; ikisi de gönderinin maliyetidir.
    (gün → [taşıma gönderisi adedi, TL]) tek tek müşteriye; (gün → TL) depolara toplu gönderim."""
    it = iter(rows)
    header = next(it, None)
    if not header:
        return {}, {}
    idx: dict[str, int] = {}
    for i, h in enumerate(header):
        idx.setdefault(str(h or "").strip(), i)
    need = ("Fatura Türü", "Havayolu Konşimentosu Toplam Tutar", "Gönderi Tarihi", "Fatura Tarihi", "Alıcı Şirket Adı")
    if any(k not in idx for k in need):
        raise ValueError("FedEx dökümünde beklenen sütunlar yok: " + ", ".join(k for k in need if k not in idx))
    days: dict[date, list[Any]] = defaultdict(lambda: [0, Decimal("0")])
    bulk: dict[date, Decimal] = defaultdict(Decimal)
    for r in it:
        raw = str(r[idx["Havayolu Konşimentosu Toplam Tutar"]] or "").replace(",", "").strip()
        if not raw:
            continue
        sd = str(r[idx["Gönderi Tarihi"]] or "").strip()
        d = datetime.strptime(sd, "%Y%m%d").date() if len(sd) == 8 else datetime.strptime(str(r[idx["Fatura Tarihi"]]), "%d-%b-%Y").date()
        amount = Decimal(raw)
        who = str(r[idx["Alıcı Şirket Adı"]] or "").upper()
        if any(b in who for b in FEDEX_BULK_RECIPIENTS):
            bulk[d] += amount
            continue
        if str(r[idx["Fatura Türü"]]).strip() == "Taşıma":
            days[d][0] += 1
        days[d][1] += amount
    return dict(days), dict(bulk)


def parse_shipstation_report(rows: Iterable[Sequence[Any]]) -> dict[str, tuple[date, Decimal]]:
    """ShipStation "Shipping Cost Report": sipariş no → (gönderi günü, kargo + sigorta). Başlık
    hücreleri birleşik olduğundan sütunlar başlık satırındaki adlardan değil, veri dizilişinden okunur
    (Ship Date, Recipient, Order #, Provider, …, Shipping Cost [16], Insurance Cost [18])."""
    out: dict[str, tuple[date, Decimal]] = {}
    for r in rows:
        if len(r) < 19 or not isinstance(r[0], datetime) or not r[2]:
            continue
        order = str(r[2]).strip()
        cost = Decimal(str(r[16] or 0)) + Decimal(str(r[18] or 0))
        prev = out.get(order)
        out[order] = (r[0].date(), cost + (prev[1] if prev else Decimal("0")))
    return out


def save_order_costs(conn: psycopg.Connection, carrier: str, keys: Sequence[str], costs: Mapping[str, tuple[date, Decimal]]) -> tuple[int, int, Decimal]:
    """Sipariş numaralı firma dökümü → Rexven etiket numarasıyla fin_carrier_labels. Yalnız Rexven'in
    aynı firmadan kestiği siparişler; kalanı (firmanın hesabını Rexven dışında kullanan müşteriler)
    sayılır ama yazılmaz. (eşleşen, eşleşmeyen, eşleşmeyenin tutarı)"""
    conn.execute(ORDER_SQL)
    conn.execute(BILL_SQL)
    found = dict(
        conn.execute(
            "SELECT order_id, label_id FROM fin_shipping_labels WHERE order_id = ANY(%s) AND carrier = ANY(%s) AND label_id IS NOT NULL",
            (list(costs), list(keys)),
        ).fetchall()
    )
    labels = {found[o]: [d, c] for o, (d, c) in costs.items() if o in found}
    save_carrier_labels(conn, carrier, labels)
    rest = [c for o, (_d, c) in costs.items() if o not in found]
    return len(labels), len(rest), sum(rest, Decimal("0"))


def save_carrier_labels(conn: psycopg.Connection, carrier: str, labels: Mapping[str, Sequence[Any]]) -> int:
    conn.execute(BILL_SQL)
    if not labels:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fin_carrier_labels (carrier, ref, day, amount) VALUES (%s, %s, %s, %s)"
            " ON CONFLICT (carrier, ref) DO UPDATE SET day = EXCLUDED.day, amount = EXCLUDED.amount",
            [(carrier, ref, v[0], round(v[1], 2)) for ref, v in labels.items()],
        )
    return len(labels)


ADMIN_NOTE = "Rexven admin"
# Firmanın ayrı hesapları (kaydın notunda); adsız ShipStation kaydı ABD hesabıdır
CARRIER_ACCOUNTS = ("aspol", "atolye", "us", "uk", "de")


def balance_account(carrier: str, note: str) -> str:
    words = set(re.findall(r"\w+", str(note or "").lower()))
    found = next((a for a in CARRIER_ACCOUNTS if a in words), "")
    return found or ("us" if carrier.startswith("ShipStation") else "")


def current_balances(manual: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    """Firma başına güncel bakiye kayıtları: her kaynağın (not) en son kaydı. Firmanın hesapları ayrı
    kaynaktır (ShipStation ABD/DE/UK, Nestshipper Aspol/Atölye) ve farklı günde bitebilir; toplanır.
    Rexven admin ekranı ile firmanın kendi paneli (döküm, ekran görüntüsü) aynı hesabı gösterir:
    hesapta ikisi de varsa yalnız en yeni gün sayılır, aynı günse firmanın paneli."""
    latest: dict[tuple[str, str], Mapping[str, Any]] = {}
    for m in manual:
        if m["kind"] != "bakiye":
            continue
        key = (m["carrier"], m["note"])
        if key not in latest or (m["day"], m["id"]) > (latest[key]["day"], latest[key]["id"]):
            latest[key] = m
    groups: dict[tuple[str, str], dict[bool, list[Mapping[str, Any]]]] = defaultdict(lambda: {True: [], False: []})
    for (carrier, note), m in latest.items():
        groups[(carrier, balance_account(carrier, note))][str(note or "").startswith(ADMIN_NOTE)].append(m)
    out: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for (carrier, _account), sides in groups.items():
        admin, other = sides[True], sides[False]
        if admin and other:
            out[carrier] += admin if max(m["day"] for m in admin) > max(m["day"] for m in other) else other
        else:
            out[carrier] += admin or other
    return dict(out)


def manual_balances(manual: Sequence[Mapping[str, Any]]) -> list[KargoBalance]:
    """Firmanın güncel bakiye kayıtları → avans (artı) / borç (eksi) satırları. Saf."""
    out = []
    for carrier, entries in current_balances(manual).items():
        for m in entries:
            amount = Decimal(m["amount"])
            if amount:
                out.append(KargoBalance(carrier, "avans" if amount > 0 else "borc", m["currency"], abs(amount)))
    return out


def save_panel_balance(conn: psycopg.Connection, carrier: str, day: date, amount: Decimal, note: str, currency: str = "USD") -> None:
    """Firma panelinden ya da Rexven admin ekranından gelen bakiye; geçmiş kayıtlar kalır (iki tarihli
    bakiye kargo marjında kullanılır). Sonradan yüklenen eski döküm daha yeni bakiyeyi ezmez."""
    conn.execute(MANUAL_SQL)
    newer = conn.execute(
        "SELECT 1 FROM fin_kargo_manual WHERE carrier = %s AND kind = 'bakiye' AND note = %s AND day > %s",
        (carrier, note, day),
    ).fetchone()
    if newer:
        return
    # Aynı kaynağın o günkü kaydı yenilenir; admin ile panel arasındaki seçim current_balances'ta
    conn.execute("DELETE FROM fin_kargo_manual WHERE carrier = %s AND kind = 'bakiye' AND note = %s AND day = %s", (carrier, note, day))
    add_manual(conn, carrier, "bakiye", day, amount, currency, note)


def parse_parknes(sheets: Iterable[tuple[str, Iterable[Sequence[Any]]]]) -> tuple[dict[date, tuple[int, Decimal]], tuple[date, Decimal] | None]:
    """Parknes "Shipping Credit Ledger" dosyası: gönderi sayfaları (Date, Client, Carrier, Service,
    Tracking Number, From ZIP, To ZIP, Cost) → gün başına adet ve tutar; Credit_Ledger sayfasının
    son satırındaki yürüyen bakiye (eksi: Parknes'e borç)."""
    days: dict[date, list[Any]] = defaultdict(lambda: [0, Decimal("0")])
    balance: tuple[date, Decimal] | None = None
    for title, rows in sheets:
        if title.strip().lower().startswith("credit"):
            for r in rows:
                if len(r) > 5 and isinstance(r[1], datetime) and isinstance(r[5], (int, float)):
                    balance = (r[1].date(), Decimal(str(r[5])).quantize(Decimal("0.01")))
            continue
        for r in rows:
            if len(r) < 8 or r[7] is None or not isinstance(r[7], (int, float)):
                continue
            raw = r[0]
            d = raw.date() if isinstance(raw, datetime) else _date_or_none(str(raw)[:10])
            if d is None:
                continue
            days[d][0] += 1
            days[d][1] += Decimal(str(r[7]))
    return {d: (v[0], v[1]) for d, v in days.items()}, balance


def _date_or_none(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


# --- kargo uyarıları Cliq'e (finans uyarılarıyla aynı alıcılar, her uyarı bir kez) ----------------

ALERT_LOG_SQL = """
CREATE TABLE IF NOT EXISTS fin_kargo_alert_log (
    key     text PRIMARY KEY,
    sent_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE fin_kargo_alert_log ENABLE ROW LEVEL SECURITY;
"""
ALERT_KIND_LABEL = {"zarar": "Zararına etiket", "fiyat": "Fiyat artışı", "marj": "Marj düşüşü", "fatura": "Firma faturası fazla",
                    "gercek": "Gerçek marj düşük"}


def alert_key(a: Mapping[str, Any], until: date) -> str:
    """Aynı firma ve türdeki uyarı aynı döküm gününde bir kez gider."""
    return f"{a['carrier']}|{a['kind']}|{until.isoformat()}"


def kargo_notify(conn: psycopg.Connection, now: datetime, send: Any) -> int:
    from pusula.finance import alerts as fin_alerts

    users = fin_alerts.recipients()
    if not users:
        return 0
    data = kargo_alerts(conn)
    data["alerts"] += real_alerts(conn)
    if not data["alerts"] or not data["until"]:
        return 0
    conn.execute(ALERT_LOG_SQL)
    sent = {r[0] for r in conn.execute("SELECT key FROM fin_kargo_alert_log").fetchall()}
    fresh = [a for a in data["alerts"] if alert_key(a, data["until"]) not in sent]
    if not fresh:
        return 0
    rows = [{"Firma": a["carrier"], "Tür": ALERT_KIND_LABEL.get(a["kind"], a["kind"]), "Ne oldu": a["text"]} for a in fresh]
    slides = [{"type": "table", "title": f"Kargo uyarıları · {len(fresh)}", "data": {"headers": ["Firma", "Tür", "Ne oldu"], "rows": rows}}]
    text = f"*{len(fresh)} kargo uyarısı* · etiket dökümü {data['from']:%d.%m}–{data['until']:%d.%m}"
    panel = panel_url()
    if panel:
        text += f" · [Kârlılık › Kargo]({panel.rstrip('/')}/#/finans/karlilik)"
    send(text, users, card={"title": f"Kargo uyarıları · {now:%d.%m.%Y}", "theme": "modern-inline"}, slides=slides)
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO fin_kargo_alert_log (key) VALUES (%s) ON CONFLICT DO NOTHING", [(alert_key(a, data["until"]),) for a in fresh])
    return len(fresh)


# --- günlük yönetici kartı: kargo durumu tek bakışta ---------------------------------------------

STALE_DUMP_DAYS = 7


def kargo_status(conn: psycopg.Connection, fx: FxTable, today: date) -> dict[str, Any]:
    """Uyarılar, eksi bakiyeli firmalar (Parknes'e borç gibi), fatura karşılaştırması ve etiket
    dökümünün tarihi. Hiçbiri yoksa kart "her şey normal" der."""
    data = kargo_alerts(conn)
    until = data["until"]
    alerts = [{"firma": a["carrier"], "tur": ALERT_KIND_LABEL.get(a["kind"], a["kind"]), "metin": a["text"]} for a in data["alerts"]]
    manual = manual_entries(conn)
    borc = []
    for name, entries in sorted(current_balances(manual).items()):
        d = max(m["day"] for m in entries)
        total = sum(
            (fx.to_usd(Decimal(m["amount"]), m["currency"], m["day"]) if m["currency"] != "USD" else Decimal(m["amount"]) for m in entries),
            Decimal("0"),
        )
        if total < 0:
            borc.append({"firma": name, "usd": float(round(total, 2)), "tarih": d.isoformat()})
    bills = [
        {"firma": b["carrier"], "fark": float(b["fark"]), "uyari": bool(b["uyari"]), "until": b["until"].isoformat()}
        for b in bill_check(conn, date(2000, 1, 1), until or today)
    ]
    stale = until is None or (today - until).days > STALE_DUMP_DAYS
    real = real_margin(conn, fx)["rows"]
    for r in real:
        if r["uyari"]:
            alerts.append({"firma": r["carrier"], "tur": ALERT_KIND_LABEL["gercek"],
                           "metin": f"firmanın kestiğine göre marj %{r['gercek_marj']:.1f}, Rexven kaydına göre %{r['kayit_marj']:.1f}"})
    return {
        "gercek": [{"firma": r["carrier"], "gercek": r["gercek_marj"], "kayit": r["kayit_marj"], "kaynak": r["kaynak"]} for r in real],
        "dokum": until.isoformat() if until else None,
        "dokum_eski": stale,
        "uyarilar": alerts,
        "borc": borc,
        "fatura": bills,
        "normal": not alerts and not borc and not stale,
    }


# --- Lexware (GmbH muhasebesi): kargo firmasına ödenen faturalar → mutabakatta ödeme ------------

# Fişteki karşı taraf adının başı → kargo firması. Deutsche Post da DHL Almanya faturası keser.
LEXWARE_CARRIERS = (("dhl", "DHL Almanya (GmbH)"), ("deutsche post", "DHL Almanya (GmbH)"))
LEXWARE_NOTE = "Lexware "


def lexware_carrier(contact: str) -> str | None:
    name = contact.strip().lower()
    return next((carrier for prefix, carrier in LEXWARE_CARRIERS if name.startswith(prefix)), None)


def save_lexware(conn: psycopg.Connection, vouchers: Iterable[Any]) -> int:
    """Ödenmiş kargo faturaları elle kayıt tablosuna 'odeme' olarak; her senkronda Lexware
    kayıtları silinip yeniden yazılır (fiş no notta, elle girilenlere dokunulmaz)."""
    from pusula.finance.providers.lexware import PAID

    rows = [(c, v) for v in vouchers if v.status in PAID and (c := lexware_carrier(v.contact))]
    conn.execute(MANUAL_SQL)
    conn.execute("DELETE FROM fin_kargo_manual WHERE kind = 'odeme' AND note LIKE %s", (LEXWARE_NOTE + "%",))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fin_kargo_manual (carrier, kind, day, amount, currency, note) VALUES (%s, 'odeme', %s, %s, %s, %s)",
            [(c, v.day, v.amount, v.currency, f"{LEXWARE_NOTE}{v.number} · {v.contact}"[:200]) for c, v in rows],
        )
    return len(rows)


# --- günlük otomatik rastgele kontrol: her gün yeni örnekler, sorun varsa Cliq'e ----------------

SPOT_DAYS = 30


def spot_notify(conn: psycopg.Connection, now: datetime, send: Any) -> int:
    """Etiket dökümünün son SPOT_DAYS gününden günün tohumuyla örnekler; zararına çıkan sipariş
    ve 7 günden eski döküm (haftada bir) finans uyarı alıcılarına bir kez gider."""
    from pusula.finance import alerts as fin_alerts

    users = fin_alerts.recipients()
    if not users:
        return 0
    conn.execute(ORDER_SQL)
    last = conn.execute("SELECT max((ordered_at AT TIME ZONE 'Europe/Istanbul')::date) FROM fin_shipping_labels").fetchone()
    if not last or not last[0]:
        return 0
    until, today = last[0], now.date()
    conn.execute(ALERT_LOG_SQL)
    sent = {r[0] for r in conn.execute("SELECT key FROM fin_kargo_alert_log").fetchall()}
    keys: list[str] = []
    rows = []
    for s in spot_checks(conn, until - timedelta(days=SPOT_DAYS - 1), until, today.isoformat()):
        key = f"spot|{s['order_id']}"
        if s["durum"] == "zarar" and key not in sent:
            keys.append(key)
            rows.append({"Firma": s["carrier"], "Tarih": day_text(s["day"]), "Sipariş": s["order_id"],
                         "Kesilen": f"{s['kesilen']:.2f} $", "Firmanın kestiği": f"{s['firma']:.2f} $", "Rexven kaydı": f"{s['etiket']:.2f} $",
                         "Marj": f"%{s['marj']:.0f}"})
    stale_key = f"dokum|{until.isoformat()}|{today.isocalendar()[1]}"
    stale = (today - until).days > STALE_DUMP_DAYS and stale_key not in sent
    if not rows and not stale:
        return 0
    panel = panel_url()
    link = f" · [Kârlılık › Kargo]({panel.rstrip('/')}/#/finans/karlilik)" if panel else ""
    if rows:
        slides = [{"type": "table", "title": f"Zararına sipariş · {len(rows)}",
                   "data": {"headers": list(rows[0]), "rows": rows}}]
        send(f"*Rastgele kargo kontrolü:* {len(rows)} siparişte kargo firmasının kestiği, satıcıdan kesilen kargodan fazla{link}", users,
             card={"title": f"Kargo kontrolü · {now:%d.%m.%Y}", "theme": "modern-inline"}, slides=slides)
    if stale:
        keys.append(stale_key)
        send(f"*Kargo etiket dökümü {day_text(until)} tarihli* ({(today - until).days} gün): rastgele kontroller ve kargo uyarıları "
             f"güncel değil. Rexven'den yeni rexven-shipping.csv alınıp yüklenmeli.{link}", users)
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO fin_kargo_alert_log (key) VALUES (%s) ON CONFLICT DO NOTHING", [(k,) for k in keys])
    return len(rows) + int(stale)


# --- gerçek kargo marjı: kargo firmasının kendi kaydına göre (Rexven'den bağımsız) ----------------
#
# Rexven'in etiket kaydı ile satıcıdan kesilen ikisi de Rexven'in kaydı. Firmanın gerçekte ne
# kestiği üç bağımsız kaynaktan biriyle bulunur: (1) firmanın gönderi dökümü (Parknes defteri),
# (2) firmanın faturaları (DHL Almanya, Lexware), (3) firma panelindeki iki tarihli avans bakiyesi
# ve bankadan giden yüklemeler: kullanım = açılış + yükleme − kapanış.

# Lexware faturası hangi etiket satırına ait; fatura gönderiden sonra kesilir (ayda ~2 kez)
INVOICE_LABELS = {"DHL Almanya (GmbH)": ("dhl",)}
INVOICE_LAG = timedelta(days=5)
REAL_GAP_POINTS = Decimal("2")  # gerçek marj kayıttakinden bu kadar puan düşükse uyarı


def _label_side(
    conn: psycopg.Connection, keys: Sequence[str], a: date, b: date, tz: str = "Europe/Istanbul", sup: Sequence[Any] | None = None
) -> tuple[int, Decimal, Decimal]:
    """Etiket adedi, Rexven etiket maliyeti, bu etiketlerin siparişlerinde satıcıdan kesilen kargo.
    sup = (üretici numaraları, dahil mi): firmanın tek hesabına düşen siparişler (üreticisine göre)."""
    supplier = ""
    args: list[Any] = [list(keys), a, b]
    if sup is not None:
        supplier = "AND (coalesce(p.sid, 0) = ANY(%s)) = %s"
        args += [list(sup[0]), bool(sup[1])]
    row = conn.execute(
        f"""
        WITH o AS (SELECT order_id, sum(kargo_gelir) AS g FROM fin_platform_orders GROUP BY order_id),
        p AS (SELECT order_id, max(supplier_id) AS sid FROM fin_platform_order_products GROUP BY order_id)
        SELECT count(*), coalesce(sum(l.cost), 0), coalesce(sum(o.g), 0)
        FROM fin_shipping_labels l LEFT JOIN o USING (order_id) LEFT JOIN p USING (order_id)
        WHERE l.carrier = ANY(%s) AND (l.ordered_at AT TIME ZONE '{tz}')::date BETWEEN %s AND %s {supplier}
        """,
        args,
    ).fetchone()
    return int(row[0]), Decimal(row[1]), Decimal(row[2])


def _real_row(carrier: str, kaynak: str, a: date, b: date, firma: Decimal, n: int, rexven: Decimal, satici: Decimal) -> dict[str, Any]:
    kayit = (satici - rexven) / satici * 100 if satici else None
    gercek = (satici - firma) / satici * 100 if satici else None
    return {
        "carrier": carrier, "kaynak": kaynak, "from": a, "until": b, "etiket": n,
        "firma": round(firma, 2), "rexven": round(rexven, 2), "satici": round(satici, 2), "fark": round(firma - rexven, 2),
        "kayit_marj": float(round(kayit, 1)) if kayit is not None else None,
        "gercek_marj": float(round(gercek, 1)) if gercek is not None else None,
        "uyari": kayit is not None and gercek is not None and kayit - gercek >= REAL_GAP_POINTS,
    }


def real_margin(conn: psycopg.Connection, fx: FxTable) -> dict[str, Any]:
    conn.execute(ORDER_SQL)
    conn.execute(BILL_SQL)
    conn.execute(MANUAL_SQL)
    rows: list[dict[str, Any]] = []

    def usd(amount: Decimal, cur: str, d: date) -> Decimal:
        return fx.to_usd(amount, cur, d) if cur != "USD" else amount

    # (1) Firmanın gönderi dökümü: bill_check ile aynı kapsam (Rexven'in yarım son günü hariç)
    eksik = []
    for bc in bill_check(conn, date(2000, 1, 1), date(2100, 1, 1)):
        if bc["eksik"]:  # firmanın bir hesabı yüklenmedi: kıyas yanıltır
            eksik.append({"carrier": bc["carrier"], "hesap": bc["eksik"]})
            continue
        n, rex, sat = _label_side(conn, bc["_keys"], bc["from"], bc["until"], BILL_TZ, bc["_sup"])
        rows.append(_real_row(bc["carrier"], "firma dökümü", bc["from"], bc["until"], Decimal(bc["fatura"]), n, rex, sat))

    # (1b) Yalnız sipariş eşleşmesi olan firma (ShipStation: hesap Rexven dışı müşterilerle ortak,
    # gün toplamı karşılaştırılamaz): yalnız eşleşen siparişler
    covered_now = {r["carrier"] for r in rows} | {bc["_firma"] for bc in bill_check(conn, date(2000, 1, 1), date(2100, 1, 1))}
    names_keys: dict[str, list[str]] = defaultdict(list)
    for k, name in LABEL_CARRIER.items():
        names_keys[name].append(k)
    for (carrier,) in conn.execute("SELECT DISTINCT carrier FROM fin_carrier_labels").fetchall():
        if carrier in covered_now or carrier not in names_keys:
            continue
        row = conn.execute(
            """
            WITH o AS (SELECT order_id, sum(kargo_gelir) AS g FROM fin_platform_orders GROUP BY order_id)
            SELECT count(*), coalesce(sum(fl.amount), 0), coalesce(sum(l.cost), 0), coalesce(sum(o.g), 0),
                   min((l.ordered_at AT TIME ZONE 'Europe/Istanbul')::date), max((l.ordered_at AT TIME ZONE 'Europe/Istanbul')::date)
            FROM fin_carrier_labels fl JOIN fin_shipping_labels l ON l.label_id = fl.ref AND l.carrier = ANY(%s)
            LEFT JOIN o ON o.order_id = l.order_id
            WHERE fl.carrier = %s
            """,
            (names_keys[carrier], carrier),
        ).fetchone()
        if row and row[0]:
            rows.append(_real_row(carrier, "sipariş eşleşmesi", row[4], row[5], Decimal(row[1]), int(row[0]), Decimal(row[2]), Decimal(row[3])))

    # (2) Firmanın faturaları (Lexware): tam aylar; fatura INVOICE_LAG kadar sonra
    for carrier, keys in INVOICE_LABELS.items():
        inv = conn.execute(
            "SELECT day, amount, currency FROM fin_kargo_manual WHERE kind = 'odeme' AND carrier = %s AND note LIKE %s",
            (carrier, LEXWARE_NOTE + "%"),
        ).fetchall()
        if not inv:
            continue
        a = ORDER_DETAIL_FROM
        b = max(r[0] for r in inv).replace(day=1) - timedelta(days=1)
        if b <= a:
            continue
        firma = sum((usd(Decimal(r[1]), r[2], r[0]) for r in inv if a + INVOICE_LAG <= r[0] <= b + INVOICE_LAG), Decimal("0"))
        n, rex, sat = _label_side(conn, keys, a, b)
        rows.append(_real_row(carrier, "firma faturası", a, b, firma, n, rex, sat))

    # (3) Avans bakiyesi: firma panelinden en az iki günlük bakiye girilmiş firmalar
    covered = {r["carrier"] for r in rows}
    days: dict[str, list[date]] = defaultdict(list)
    for m in manual_entries(conn):
        if m["kind"] == "bakiye" and m["day"] not in days[m["carrier"]]:
            days[m["carrier"]].append(m["day"])
    manual = manual_entries(conn)
    waiting = []
    label_keys: dict[str, list[str]] = defaultdict(list)
    for k, name in LABEL_CARRIER.items():
        label_keys[name].append(k)
    for carrier, ds in sorted(days.items()):
        if carrier in covered or carrier not in label_keys:
            continue
        if len(ds) < 2:
            waiting.append({"carrier": carrier, "day": max(ds)})
            continue
        d1, d2 = min(ds), max(ds)

        def bal(d: date) -> Decimal:
            return sum((usd(Decimal(m["amount"]), m["currency"], d) for m in manual if m["kind"] == "bakiye" and m["carrier"] == carrier and m["day"] == d), Decimal("0"))

        paid = sum((usd(v, cur, d) for d, cur, cp, v in kargo_costs(conn, d1 + timedelta(days=1), d2) if carrier_of(cp) == carrier), Decimal("0"))
        paid += sum(
            (usd(Decimal(m["amount"]), m["currency"], m["day"]) for m in manual if m["kind"] == "odeme" and m["carrier"] == carrier and d1 < m["day"] <= d2),
            Decimal("0"),
        )
        firma = bal(d1) + paid - bal(d2)
        n, rex, sat = _label_side(conn, label_keys[carrier], d1 + timedelta(days=1), d2)
        rows.append(_real_row(carrier, "avans bakiyesi", d1 + timedelta(days=1), d2, firma, n, rex, sat))
    return {"rows": rows, "bekleyen": waiting, "eksik": eksik}


def real_alerts(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Gerçek marjı Rexven kaydındakinden REAL_GAP_POINTS puan düşük firmalar (Cliq uyarısı için)."""
    from pusula.finance.fx import load_fx

    return [
        {"carrier": r["carrier"], "kind": "gercek", "orders": [],
         "text": f"{r['kaynak']} ({day_text(r['from'])}–{day_text(r['until'])}): firmanın kestiğine göre marj "
                 f"%{r['gercek_marj']:.1f}, Rexven kaydına göre %{r['kayit_marj']:.1f}"}
        for r in real_margin(conn, load_fx(conn, ORDER_DETAIL_FROM))["rows"]
        if r["uyari"]
    ]


# --- ürün tarafı bağımsız kontrol: üreticiye giden para (banka) ↔ Rexven'in üreticiye yazdığı -----
#
# Ürün maliyeti dışarıdan (kargo firması gibi) faturalanmaz; tek bağımsız iz bankadan üreticiye
# giden ödemedir. Denge: Rexven'in yazdığı = bankadan ödenen + üretici cüzdan bakiyesindeki artış.
# Dönem uçları bakiye kayıt günlerine hizalanır (bakiye haftalık/günlük kaydedilir).

PRODUCER_BANK_CATEGORIES = ("uretici",)
PRODUCER_GAP_SHARE = Decimal("0.02")  # açıklanmayan fark yazılanın %2'sini aşarsa uyarı
# Bankadan çıkış ile Rexven'deki çekim arasında birkaç gün olur: dönem ucundaki tek büyük ödeme kısa
# dönemi ±%10 oynatır, uzun dönemde birbirini götürür. Uyarı yalnız bu kadar uzun dönemde.
PRODUCER_MIN_DAYS = 60


def producer_balance(conn: psycopg.Connection, start: date, end: date) -> dict[str, Any] | None:
    """LLC (dolar) üreticileri: dönem uçları en yakın bakiye kaydına hizalanır."""
    def snap(d: date) -> tuple[date, Decimal] | None:
        """d gününün sonuna kadarını kapsayan en yakın bakiye: (kapsadığı son gün, bakiye).
        Cüzdan hareketlerinden hesaplanan geçmiş kayıt gün sonudur; senkronun "otomatik" kaydı gün
        içinde alınır, o günün başı (önceki günün sonu) sayılır."""
        row = conn.execute(
            """
            SELECT as_of - CASE WHEN notes LIKE '%%otomatik%%' THEN 1 ELSE 0 END AS kapsar, balance FROM fin_wallets
            WHERE company_id = 'llc' AND kind = 'producer' AND currency = 'USD'
              AND as_of - CASE WHEN notes LIKE '%%otomatik%%' THEN 1 ELSE 0 END <= %s
            ORDER BY 1 DESC, as_of DESC LIMIT 1
            """,
            (d,),
        ).fetchone()
        return (row[0], Decimal(row[1])) if row else None

    s0, s1 = snap(start - timedelta(days=1)), snap(end)
    if not s0 or not s1 or s1[0] <= s0[0]:
        return None
    a, b = s0[0] + timedelta(days=1), s1[0]
    yazilan = Decimal(conn.execute(
        "SELECT coalesce(sum(maliyet), 0) FROM fin_platform_supplier_days WHERE currency = 'USD' AND day BETWEEN %s AND %s", (a, b)
    ).fetchone()[0])
    odenen = Decimal(conn.execute(
        """
        SELECT coalesce(sum(-t.amount), 0) FROM fin_transactions t JOIN fin_accounts ac ON ac.id = t.account_id
        WHERE t.category_id = ANY(%s) AND t.currency = 'USD' AND ac.company_id = 'llc' AND t.booked_at BETWEEN %s AND %s
        """,
        (list(PRODUCER_BANK_CATEGORIES), a, b),
    ).fetchone()[0])
    artis = s1[1] - s0[1]
    fark = yazilan - odenen - artis
    return {
        "from": a, "until": b, "yazilan": round(yazilan, 2), "odenen": round(odenen, 2),
        "bakiye_bas": round(s0[1], 2), "bakiye_son": round(s1[1], 2), "artis": round(artis, 2), "fark": round(fark, 2),
        "kisa": (b - a).days + 1 < PRODUCER_MIN_DAYS,
        "uyari": (b - a).days + 1 >= PRODUCER_MIN_DAYS and yazilan > 0 and abs(fark) / yazilan >= PRODUCER_GAP_SHARE,
    }


def producer_samples(conn: psycopg.Connection, start: date, end: date, seed: str) -> dict[str, Any]:
    """Bankadan üreticiye giden rastgele ödemeler: Rexven'de aynı tutarlı üretici cüzdan çekimi var mı
    (uyarılardaki eşleşmeyle aynı kural). Rexven çekimleri yalnız taranan dönemde bilinir."""
    from pusula.finance import alerts as fin_alerts

    fin_alerts.ensure_schema(conn)
    scanned = conn.execute("SELECT min(paid_at)::date FROM fin_producer_payouts").fetchone()
    first = max(start, scanned[0]) if scanned and scanned[0] else None
    if first is None or first > end:
        return {"from": None, "until": None, "rows": []}
    txs = conn.execute(
        """
        SELECT t.id, t.booked_at, t.amount, t.currency, coalesce(nullif(t.counterparty, ''), left(t.description, 60)), ac.company_id,
               (SELECT status FROM fin_alerts al WHERE al.tx_id = t.id AND al.kind = 'uretici')
        FROM fin_transactions t JOIN fin_accounts ac ON ac.id = t.account_id
        WHERE t.category_id = ANY(%s) AND t.amount < 0 AND t.booked_at BETWEEN %s AND %s
        ORDER BY md5(t.id::text || %s) LIMIT %s
        """,
        (list(PRODUCER_BANK_CATEGORIES), first, end, seed, SPOT_BUCKETS),
    ).fetchall()
    payouts, _ = fin_alerts.load_payouts(conn, first - timedelta(days=fin_alerts.PAYOUT_AFTER))
    names = dict(conn.execute("SELECT wallet_id, producer FROM fin_payout_scans").fetchall())
    from types import SimpleNamespace

    pays = [SimpleNamespace(id=r[0], booked_at=r[1], amount=Decimal(r[2]), currency=r[3]) for r in txs]
    match = fin_alerts.payout_matches(pays, payouts)
    rows = []
    for tid, d, amount, cur, who, company, status in sorted(txs, key=lambda r: r[1]):
        p = match.get(tid)
        rows.append({
            "day": d, "sirket": company, "alici": who, "tutar": round(-Decimal(amount), 2), "currency": cur,
            "rexven_gun": p.paid_at.date() if p else None, "rexven_tutar": round(p.amount, 2) if p else None,
            "uretici": names.get(p.wallet_id, "") if p else "",
            "karar": status or "",
        })
    return {"from": first, "until": end, "rows": rows}
