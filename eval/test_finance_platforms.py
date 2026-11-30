"""Platform kârlılığı: cüzdan hareketlerinden platform, kanal ve üretici kırılımı."""

from datetime import date
from decimal import Decimal

from pusula.finance import platforms

D = Decimal
_ids = iter(range(1, 10_000))


def log(tx, amount, order, user=1, currency="USD", at="2026-11-20T10:00:00Z", store="4579-SHOP", kind="seller", reverses=None, name="A B"):
    desc = f"Kullanıcı: {user} - Satıcı: {store} - Sipariş ID: {order} - siparişi için {amount} $ ödeme yapıldı"
    if reverses:
        desc = f"İptal edilen sipariş için işlem tersine çevrildi. İşlem: {reverses} {desc}"
    first, last = name.split(" ", 1)
    return {
        "id": next(_ids), "createdAt": at, "userId": user, "firstName": first, "lastName": last, "type": kind,
        "currency": currency, "transactionType": tx, "amount": str(amount), "description": desc, "platformOrderId": order,
    }


def order(no, sale, cost, cargo="0", supplier=186, seller=1, **kw):
    out = [log("productPayment", sale, no, seller, **kw), log("productRevenue", cost, no, supplier, kind="supplier", name="Zanaart Taki", **kw)]
    if D(cargo):
        out.append(log("cargoPayment", cargo, no, seller, **kw))
    return out


def test_platform_from_order_number_currency_and_store() -> None:
    assert platforms.platform_of(log("productPayment", 1, "4239280001")) == "etsy"
    assert platforms.platform_of(log("productPayment", 1, "111-1234567-1234567")) == "amazon"
    assert platforms.platform_of(log("productPayment", 1, "11848744322-738", currency="TRY")) == "trendyol"
    assert platforms.platform_of(log("productPayment", 1, "MRG1795", store="3917-Manuel-188147")) == "manuel"
    assert platforms.platform_of(log("productPayment", 1, "514634559")) == "diger"


def test_istanbul_day_boundary() -> None:
    assert platforms.local_day("2026-11-20T21:30:00Z") == date(2026, 11, 21)
    assert platforms.local_day("2026-11-20T20:59:00Z") == date(2026, 11, 20)


def test_margin_cargo_and_supplier_split() -> None:
    agg = platforms.aggregate(order("4239280001", "20.00", "16.00", cargo="7.50") + order("4239280002", "10.00", "9.00"))
    day = date(2026, 11, 20)
    assert agg.days[(day, "etsy", "girisimci", "USD", "urun_satis")] == D("30.00")
    assert agg.days[(day, "etsy", "girisimci", "USD", "urun_maliyet")] == D("25.00")
    assert agg.days[(day, "etsy", "girisimci", "USD", "kargo_gelir")] == D("7.50")
    assert agg.suppliers[(day, "etsy", "girisimci", "USD", 186)] == [D("30.00"), D("25.00"), 2]
    assert agg.names[186] == "Zanaart Taki"


def test_cancellation_reverses_sale_cost_and_order_count() -> None:
    logs = order("4239280001", "20.00", "16.00", cargo="7.50")
    logs += [
        log("adminCredit", "20.00", "4239280001", reverses="productPayment"),
        log("adminCredit", "7.50", "4239280001", reverses="cargoPayment"),
        log("adminDebit", "16.00", "4239280001", 186, kind="supplier", reverses="productRevenue"),
        log("adminCredit", "50.00", "", reverses=None),  # elle yükleme: sayılmaz
    ]
    agg = platforms.aggregate(logs)
    day = date(2026, 11, 20)
    assert all(v == 0 for k, v in agg.days.items() if k[0] == day)
    assert agg.suppliers[(day, "etsy", "girisimci", "USD", 186)][2] == 0


def test_own_store_sale_is_internal_cost_stays() -> None:
    agg = platforms.aggregate(order("11848744322-738", "1000", "800", seller=19, currency="TRY"), own=frozenset({19}))
    day = date(2026, 11, 20)
    assert agg.days[(day, "trendyol", "magaza", "TRY", "ic_transfer")] == D("1000")
    assert agg.days[(day, "trendyol", "magaza", "TRY", "urun_maliyet")] == D("800")
    assert (day, "trendyol", "magaza", "TRY", "urun_satis") not in agg.days
    assert agg.suppliers[(day, "trendyol", "magaza", "TRY", 186)][0] == 0


def test_duplicate_log_ids_counted_once() -> None:
    logs = order("4239280001", "20.00", "16.00")
    agg = platforms.aggregate(logs + logs)
    assert agg.days[(date(2026, 11, 20), "etsy", "girisimci", "USD", "urun_satis")] == D("20.00")


def test_fetch_window_shifts_to_utc_and_pages() -> None:
    calls = []

    def fetch(a, b, page):
        calls.append((a, b, page))
        return {"logs": [{"id": page}] * (1000 if page < 3 else 5), "pagination": {"total": 2005}}

    logs = platforms.fetch_window(fetch, date(2026, 11, 1), date(2026, 11, 15))
    assert len(logs) == 2005
    assert calls[0] == (date(2026, 10, 31), date(2026, 11, 14), 1)
    assert [c[2] for c in calls] == [1, 2, 3]


def test_incremental_range_needs_first_scan_and_short_gap() -> None:
    today = date(2026, 11, 30)
    assert platforms.incremental_range(None, today) is None
    assert platforms.incremental_range((date(2025, 4, 20), date(2026, 11, 1)), today) is None
    assert platforms.incremental_range((date(2025, 4, 20), date(2026, 11, 29)), today) == (date(2026, 11, 27), date(2026, 12, 1))


def test_wallet_names_add_email_prefix_for_suppliers_only() -> None:
    names = platforms.wallet_names([
        {"userId": 127868, "type": "supplier", "firstName": "Yusuf", "lastName": "A", "email": "aspolapparel@gmail.com"},
        {"userId": 5, "type": "seller", "firstName": "X", "lastName": "Y", "email": "x@y.com"},
        {"userId": 186, "type": "supplier", "firstName": "Zanaart", "lastName": "", "email": ""},
    ])
    assert names == {127868: "Yusuf A · aspolapparel", 186: "Zanaart"}


def test_carrier_grouping() -> None:
    assert platforms.carrier_of("STAMPS.COM") == "ShipStation / Stamps.com"
    assert platforms.carrier_of("Shipstation Almanya") == "ShipStation / Stamps.com"
    assert platforms.carrier_of("Aspol Nestshipper Komisyon") == "Nestshipper"
    assert platforms.carrier_of("UNA TX LLC") == "Nestshipper"
    assert platforms.carrier_of("Yelmer Ltd") == "Mysys Shipping"
    assert platforms.carrier_of("Lorenda Highs LLC") == platforms.carrier_of("Primeway LLC") == "ShipHunt"
    assert platforms.carrier_of("MURA") == platforms.carrier_of("Mura LLC") == "InkTeo"
    assert platforms.carrier_of("murat çelik") is None
    assert platforms.carrier_of("Amazon Shipping") == platforms.carrier_of("PARKNES INC") == "Parknes (DHL)"
    assert platforms.carrier_of("InkTeo") == "InkTeo"
    assert platforms.carrier_of("Company Formation (Clemta&Sky)") is None
    assert platforms.carrier_of("Supplies") is None


def test_kargo_balances_only_cargo_blocks_and_carriers() -> None:
    from pusula.finance.sheet import SheetLine

    lines = [
        SheetLine("llc", "current_assets", "x", "Shipstation ABD", D("100"), "USD", "KARGO BAKİYELERİ (ALACAK)"),
        SheetLine("llc", "current_assets", "x", "Clemta Affiliate", D("50"), "USD", "KARGO BAKİYELERİ (ALACAK)"),
        SheetLine("tr", "current_liabilities", "x", "FedEx", D("2000"), "TRY", "KARGO-ARA DEPO (BORÇ)"),
        SheetLine("llc", "current_assets", "x", "Shipstation", D("5"), "USD", "BANKA HESAPLARIMIZ"),
    ]
    got = platforms.kargo_balances(lines)
    assert [(b.label, b.kind) for b in got] == [("Shipstation ABD", "avans"), ("FedEx", "borc")]


def test_carrier_rows_used_is_paid_minus_prepaid_plus_debt() -> None:
    from pusula.finance.fx import FxTable

    now = [platforms.KargoBalance("Shipstation ABD", "avans", "USD", D("3000")), platforms.KargoBalance("FedEx", "borc", "USD", D("500"))]
    opening = [platforms.KargoBalance("Shipstation ABD", "avans", "USD", D("1000"))]
    rows = platforms.carrier_rows({"ShipStation / Stamps.com": D("10000")}, now, FxTable([]), date(2026, 11, 30), date(2026, 11, 1), opening)
    by = {r["name"]: r for r in rows}
    assert by["ShipStation / Stamps.com"]["kullanilan"] == D("8000")  # 2.000 avans artışı harcanmadı
    assert by["FedEx"]["kullanilan"] == D("500")  # kullanıldı, ödenmedi


def test_order_level_cargo_kept_for_label_matching() -> None:
    logs = order("4239280001", "20.00", "16.00", cargo="7.50") + [log("adminCredit", "7.50", "4239280001", reverses="cargoPayment")]
    logs += order("4239280002", "10.00", "9.00", cargo="5.00")
    agg = platforms.aggregate(logs)
    day = date(2026, 11, 20)
    assert agg.orders[(day, "4239280001", "etsy")] == 0
    assert agg.orders[(day, "4239280002", "etsy")] == D("5.00")


def test_parse_labels_reads_offset_and_skips_empty() -> None:
    rows = [
        {"platform_order_id": "4239280001", "sold_platform": "Mysys", "purchased_shipping_cost": "5.39", "order_date": "2026-11-20 01:00:08.4+01"},
        {"platform_order_id": "", "sold_platform": "dhl", "purchased_shipping_cost": "3", "order_date": "2026-11-20 01:00:00+01"},
        {"platform_order_id": "x", "sold_platform": "dhl", "purchased_shipping_cost": "", "order_date": "2026-11-20 01:00:00+01"},
    ]
    got = platforms.parse_labels(rows)
    assert len(got) == 1
    order_id, carrier, cost, at = got[0]
    assert (order_id, carrier, cost) == ("4239280001", "mysys", D("5.39"))
    assert at.utcoffset().total_seconds() == 3600


def test_reconcile_opening_balance_flags_missing_payment() -> None:
    rows = platforms.reconcile(
        used={"Nestshipper": D("1000"), "InkTeo": D("500"), "17track": D("0")},
        paid={"Nestshipper": D("980"), "17track": D("50")},
        balance={"Nestshipper": (D("20"), "elle", date(2026, 11, 30)), "InkTeo": (D("200"), "elle", date(2026, 11, 30))},
    )
    by = {r["carrier"]: r for r in rows}
    assert "17track" not in by  # takip servisi, kargo değil
    assert by["Nestshipper"]["acilis"] == D("40")  # 20 − 980 + 1000: tutarlı
    assert by["InkTeo"]["acilis"] == D("700")  # ödeme bulunamadı
