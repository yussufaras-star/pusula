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


def test_own_amazon_store_orders_forced_to_platform_and_cargo_kept_in_store() -> None:
    logs = order("514634559", "10.00", "9.00", cargo="6.00", seller=7) + order("4239280001", "20.00", "16.00", cargo="5.00")
    agg = platforms.aggregate(logs, own=frozenset({7}), store_platform={7: "amazon"})
    day = date(2026, 11, 20)
    assert agg.days[(day, "amazon", "magaza", "USD", "ic_transfer")] == D("10.00")
    assert agg.days[(day, "amazon", "magaza", "USD", "urun_maliyet")] == D("9.00")
    # Kargo ücreti mağazada kalır (banka kargo maliyetinden pay tabanı), girişimci kargosuna ve sipariş eşleşmesine girmez
    assert agg.days[(day, "amazon", "magaza", "USD", "kargo_gelir")] == D("6.00")
    assert agg.days[(day, "etsy", "girisimci", "USD", "kargo_gelir")] == D("5.00")
    assert list(agg.orders) == [(day, "4239280001", "etsy")]
    assert (day, "514634559") not in agg.seller_of


def test_own_platforms_from_env(monkeypatch) -> None:
    monkeypatch.setenv("PLATFORM_OWN_SELLERS", "19,145584, 7=amazon,8=bogus")
    assert platforms.own_sellers() == frozenset({19, 145584, 7, 8})
    assert platforms.own_platforms() == {7: "amazon"}


def test_own_store_fee_only_marketplace_charge() -> None:
    assert platforms.is_own_store_fee("gmbh", D("-77.29"), "Amazon *Mktplce EU-DE, LUXEMBOURG LU", "Amazon *Mktplce EU-DE, LUXEMBOURG")
    # Kartla Amazon alışverişi ve hakediş mağaza ücreti değildir
    assert not platforms.is_own_store_fee("gmbh", D("-611.62"), "AMAZON* ZG0WU92J4, LUXEMBOURG LU", "AMAZON* ZG0WU92J4, LUXEMBOURG LU")
    assert not platforms.is_own_store_fee("gmbh", D("73.19"), "AMAZON PAYMENTS EUROPE S.C.A.", "AMAZON PAYMENTS EUROPE S.C.A.")
    assert not platforms.is_own_store_fee("llc", D("-77.29"), "Amazon *Mktplce EU-DE", None)


def test_own_store_payout_only_payment_entities() -> None:
    assert platforms.is_own_store_payout("gmbh", D("823.50"), "HSBC BANK PLC AMAZON PMTS US", "Amazon Services LLC")
    assert platforms.is_own_store_payout("gmbh", D("2246.11"), "JPMorgan Chase Bank AMAZON PAYMENTS, INC/US", "AMAZON PAYMENTS, INC")
    # Almanya mağazasının euro hakedişi de mağazanın
    assert platforms.is_own_store_payout("gmbh", D("73.19"), "AMAZON PAYMENTS EUROPE S.C.A.", "AMAZON PAYMENTS EUROPE S.C.A.")
    assert platforms.is_own_store_payout("tr", D("5000"), "TRENDYOL Marketplace hakediş", None)
    # Kartla alışverişin iadesi, giden ödeme ve başka şirket hakediş değildir
    assert not platforms.is_own_store_payout("gmbh", D("611.62"), "Karte AMAZON. ZG0WU92J4", "Commerzbank AG")
    assert not platforms.is_own_store_payout("gmbh", D("-46.41"), "Amazon *Mktplce EU-DE", "Amazon *Mktplce EU-DE")
    assert not platforms.is_own_store_payout("llc", D("100"), "", "Amazon Services LLC")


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
    order_id, carrier, cost, at, _label = got[0]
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


def test_parse_parknes_daily_totals_and_last_balance() -> None:
    from datetime import datetime

    ledger = [
        ("SHIPPING CREDIT LEDGER", None, None, None, None, None, None),
        ("#", "Date", "Type", "Description", "Amount (USD)", "Balance (USD)", "Shipped Qty (Pcs)"),
        (1, datetime(2026, 9, 9), "CREDIT IN", "Credit Top-Up", 100, 100.0, None),
        (2, "21/08/2026 - 04/09/2026", "SHIPMENT", "Toplu", 30, 70.0, 5),
        (3, datetime(2026, 11, 30), "SHIPMENT", "Daily Shipment", 90, -20.004, 9),
    ]
    sheet = [
        ("Date", "Client", "Carrier", "Service", "Tracking Number", "From ZIP", "To ZIP", "Cost"),
        ("2026-11-29 08:00:00", "RV", "DHL", "EXP", "1", "x", "y", 5.25),
        ("2026-11-29 09:00:00", "RV", "DHL", "EXP", "2", "x", "y", 4.75),
        ("2026-11-30 09:00:00", "RV", "DHL", "GND", "3", "x", "y", 6),
        ("TOPLAM", None, None, None, None, None, None, 16),
    ]
    days, balance = platforms.parse_parknes([("Credit_Ledger", ledger), ("29-30 Kasım", sheet)])
    assert days == {date(2026, 11, 29): (2, D("10.00")), date(2026, 11, 30): (1, D("6"))}
    assert balance == (date(2026, 11, 30), D("-20.00"))


def test_kargo_notify_sends_each_alert_once(monkeypatch) -> None:
    from datetime import datetime

    alert = {"carrier": "Nestshipper", "kind": "fiyat", "text": "Etiket başı maliyet arttı", "orders": []}
    monkeypatch.setattr(platforms, "kargo_alerts", lambda conn: {"from": date(2026, 11, 24), "until": date(2026, 11, 30), "alerts": [alert]})
    monkeypatch.setattr(platforms, "real_alerts", lambda conn: [])
    monkeypatch.setenv("FIN_ALERT_CLIQ_USERS", "u1")
    log: set[str] = set()

    class Conn:
        def execute(self, sql, args=None):
            class R:
                def fetchall(self_inner):
                    return [(k,) for k in log]

            return R()

        def cursor(self):
            class C:
                def __enter__(self_inner):
                    return self_inner

                def __exit__(self_inner, *a):
                    return False

                def executemany(self_inner, sql, rows):
                    log.update(r[0] for r in rows)

            return C()

    sent = []
    send = lambda text, users, **kw: sent.append((text, users, kw))  # noqa: E731
    now = datetime(2026, 12, 1, 9)
    assert platforms.kargo_notify(Conn(), now, send) == 1
    assert platforms.kargo_notify(Conn(), now, send) == 0  # aynı uyarı ikinci kez gitmez
    assert sent[0][1] == "u1" and sent[0][2]["slides"][0]["data"]["rows"][0]["Firma"] == "Nestshipper"


def test_dhl_label_is_gmbh_account_not_parknes() -> None:
    assert platforms.LABEL_CARRIER["dhl"] == platforms.carrier_of("DHL Express Germany") == "DHL Almanya (GmbH)"
    assert platforms.LABEL_CARRIER["parkbey"] == "Parknes (DHL)"


def test_lexware_carrier_and_voucher_parse() -> None:
    from pusula.finance.providers import lexware

    assert platforms.lexware_carrier("Dhl Paket GmbH") == platforms.lexware_carrier("Deutsche Post AG,") == "DHL Almanya (GmbH)"
    assert platforms.lexware_carrier("Bmw Bank GmbH") is None
    v = lexware.parse({"voucherType": "purchasecreditnote", "voucherNumber": "A1", "voucherDate": "2026-11-20T00:00:00.000+01:00",
                       "contactName": "Dhl Paket GmbH", "totalAmount": 12.5, "currency": "EUR", "voucherStatus": "paid"})
    assert v.day.isoformat() == "2026-11-20" and v.amount == -12.5 and v.status in lexware.PAID


def test_spot_notify_sends_loss_and_stale_dump_once(monkeypatch) -> None:
    from datetime import datetime

    sample = {"carrier": "ShipHunt", "day": date(2026, 11, 2), "order_id": "123", "platform": "etsy",
              "kesilen": 4.0, "etiket": 5.0, "firma": 5.0, "fark": -1.0, "marj": -25.0, "durum": "zarar"}
    ok = {**sample, "order_id": "456", "etiket": 3.0, "fark": 1.0, "marj": 25.0, "durum": "ok"}
    monkeypatch.setattr(platforms, "spot_checks", lambda conn, a, b, seed: [sample, ok])
    monkeypatch.setenv("FIN_ALERT_CLIQ_USERS", "u1")
    log: set[str] = set()

    class Conn:
        def execute(self, sql, args=None):
            class R:
                def fetchone(self_inner):
                    return (date(2026, 11, 20),)

                def fetchall(self_inner):
                    return [(k,) for k in log]

            return R()

        def cursor(self):
            class C:
                def __enter__(self_inner):
                    return self_inner

                def __exit__(self_inner, *a):
                    return False

                def executemany(self_inner, sql, rows):
                    log.update(r[0] for r in rows)

            return C()

    sent = []
    send = lambda text, users, **kw: sent.append((text, users, kw))  # noqa: E731
    now = datetime(2026, 12, 1, 9)
    assert platforms.spot_notify(Conn(), now, send) == 2  # firmanın kestiği satıcıdan kesilenden fazla + 11 günlük döküm
    row = sent[0][2]["slides"][0]["data"]["rows"][0]
    assert row["Sipariş"] == "123" and row["Firmanın kestiği"] == "5.00 $" and "20.11 tarihli" in sent[1][0]
    assert platforms.spot_notify(Conn(), now, send) == 0  # aynısı ikinci kez gitmez


def test_order_products_kept_for_spot_checks() -> None:
    logs = order("4239280002", "10.00", "9.00", cargo="5.00")
    agg = platforms.aggregate(logs)
    (key, (sale, cost, _sid)), = agg.products.items()
    assert key[1:] == ("4239280002", "etsy", "USD") and sale == D("10.00") and cost == D("9.00")
    agg = platforms.aggregate(order("4239280003", "10.00", "9.00"), own=frozenset({1}))
    assert not agg.products  # kendi mağaza siparişi iç transfer: ürün kontrolüne girmez


def test_parse_nestshipper_net_cost_and_balance() -> None:
    rows = [
        ("Date", "Type", "Description", "Order", "Tracking", "Amount", "Balance after", "Status"),
        ("2026-11-16 02:52", "Label purchase", "Label purchase", "", "", -4.33, 100.0, ""),
        ("2026-11-16 03:10", "Label refund", "Label refund (voided label)", "", "", 4.33, 104.33, ""),
        ("2026-11-16 04:00", "Carrier adjustment", "Carrier adjustment charge", "", "", -1.5, 102.83, ""),
        ("2026-11-17 09:00", "Transfer request", "Transfer request (Payoneer / Wise / Zelle / wire)", "", "", 500.0, 602.83, ""),
        ("2026-11-17 10:00", "Label purchase", "Label purchase", "", "", -5.0, 597.83, ""),
    ]
    led = platforms.parse_nestshipper(rows)
    assert led.days[date(2026, 11, 16)] == [0, D("1.50")]  # iptal edilen etiket sayılmaz; ek ücret eklenir
    assert led.days[date(2026, 11, 17)] == [1, D("5.0")]  # yükleme maliyet değil
    assert led.balance[1] == D("597.83")


def test_parse_shiphunt_keys_by_rexven_label_and_chicago_day() -> None:
    rows = [
        {"Date": "2026-11-30T03:00:00.000Z", "Type": "charge", "Order Ref": "1143464", "Signed Amount (USD)": "-4.92", "Balance After (USD)": "100"},
        {"Date": "2026-11-30T10:00:00.000Z", "Type": "refund", "Order Ref": "1143464", "Signed Amount (USD)": "4.92", "Balance After (USD)": "104.92"},
        {"Date": "2026-11-30T11:00:00.000Z", "Type": "credit", "Order Ref": "", "Signed Amount (USD)": "1000", "Balance After (USD)": "1104.92"},
    ]
    led = platforms.parse_shiphunt(rows)
    assert led.days[date(2026, 11, 29)] == [1, D("4.92")]  # 03:00 UTC = Chicago'da önceki gün
    assert led.labels["1143464"] == [date(2026, 11, 29), D("0.00")]  # iptal: net sıfır
    assert led.balance[1] == D("1104.92")


def test_current_balances_sums_latest_entry_per_account() -> None:
    manual = [
        {"id": 1, "carrier": "Nestshipper", "kind": "bakiye", "day": date(2026, 11, 30), "amount": D("900"), "currency": "USD", "note": "Nestshipper Aspol panel dökümü"},
        {"id": 2, "carrier": "Nestshipper", "kind": "bakiye", "day": date(2026, 12, 1), "amount": D("300"), "currency": "USD", "note": "Nestshipper Aspol panel dökümü"},
        {"id": 3, "carrier": "Nestshipper", "kind": "bakiye", "day": date(2026, 11, 30), "amount": D("500"), "currency": "USD", "note": "Nestshipper Atolye panel dökümü"},
        {"id": 4, "carrier": "Nestshipper", "kind": "odeme", "day": date(2026, 12, 1), "amount": D("50"), "currency": "USD", "note": "x"},
    ]
    got = platforms.current_balances(manual)["Nestshipper"]
    assert sorted(m["amount"] for m in got) == [D("300"), D("500")]  # hesap başına son kayıt, farklı günler toplanır



def test_current_balances_newest_source_wins_per_account() -> None:
    """Rexven admin ekranı ile firmanın paneli aynı hesabı gösterir: hesap başına en yeni gün, aynı günse panel."""
    def bal(i, carrier, day, amount, note):
        return {"id": i, "carrier": carrier, "kind": "bakiye", "day": day, "amount": D(amount), "currency": "USD", "note": note}

    admin = "Rexven admin · Kargo Wallet Bakiyeleri"
    rows = [
        bal(1, "Nestshipper", date(2026, 11, 30), "900", "Nestshipper Aspol panel dökümü"),
        bal(2, "Nestshipper", date(2026, 11, 30), "500", "Nestshipper Atolye panel dökümü"),
        bal(3, "Nestshipper", date(2026, 12, 23), "111", admin + " (Aspol)"),
        bal(4, "Nestshipper", date(2026, 12, 23), "222", admin + " (Atolye)"),
    ]
    assert sorted(m["amount"] for m in platforms.current_balances(rows)["Nestshipper"]) == [D("111"), D("222")]
    # Aspol'ün sonraki dökümü yalnız Aspol'ü değiştirir
    rows.append(bal(5, "Nestshipper", date(2026, 12, 30), "1000", "Nestshipper Aspol panel dökümü"))
    assert sorted(m["amount"] for m in platforms.current_balances(rows)["Nestshipper"]) == [D("222"), D("1000")]
    # ShipStation: adsız admin satırı ABD; aynı gün ABD paneli admin satırının yerine geçer, DE / UK admin kalır
    ss = "ShipStation / Stamps.com"
    rows = [
        bal(6, ss, date(2026, 12, 23), "50", admin), bal(7, ss, date(2026, 12, 23), "30", admin + " (DE)"),
        bal(8, ss, date(2026, 12, 23), "20", admin + " (UK)"), bal(9, ss, date(2026, 12, 23), "45", ss + " US panel ekranı"),
    ]
    assert sorted(m["amount"] for m in platforms.current_balances(rows)[ss]) == [D("20"), D("30"), D("45")]
    # aynı hesabın eski dökümü yeni ekran görüntüsüyle toplanmaz
    rows = [bal(10, "ShipHunt", date(2026, 11, 30), "900", "ShipHunt panel dökümü"), bal(11, "ShipHunt", date(2026, 12, 23), "700", "ShipHunt panel ekranı")]
    assert [m["amount"] for m in platforms.current_balances(rows)["ShipHunt"]] == [D("700")]

def test_parse_inkteo_labels_and_refunds_on_chicago_day() -> None:
    from datetime import datetime

    rows = [
        ("#", "Order #", "Product", "Style", "Shipping", "Total", "Payment", "Date (UTC+3)", "Tracking number"),
        (1.0, "-", "Shipping label", "std", 4.0, 4.0, "Wallet", datetime(2026, 10, 2, 12, 0), "T1"),
        (2.0, "-", "Shipping label", "std", 5.0, 5.0, "Wallet", datetime(2026, 10, 2, 5, 0), "T2"),  # Chicago'da 1 Ekim
        (3.0, "-", "Shipping label refund", "std", -4.0, -4.0, "Wallet", datetime(2026, 10, 2, 13, 0), "T1"),
        (None, None, None, None, None, 5.0),  # toplam satırı
    ]
    led = platforms.parse_inkteo(rows)
    assert led.days[date(2026, 10, 2)] == [0, D("0.0")] and led.days[date(2026, 10, 1)] == [1, D("5.0")]


def test_parse_mysys_costs_and_balance() -> None:
    from datetime import datetime

    def row(amount, balance, text, at):
        return (1, 33, 130, 0, 0, amount, balance, "USD", None, text, "API_GENERATED_LABELS", 9, at)

    rows = [
        row(-5.0, 95.0, "Cargo Label Payment. TransactionId: x", datetime(2026, 11, 29, 20, 0)),
        row(5.0, 100.0, "Cargo Label Refund. TransactionId: x", datetime(2026, 11, 29, 21, 0)),
        row(500.0, 600.0, "29 November 2026", datetime(2026, 11, 29, 22, 0)),
    ]
    led = platforms.parse_mysys(rows)
    assert led.days[date(2026, 11, 29)] == [0, D("0.0")]  # yükleme maliyet değil
    assert led.balance[1] == D("600.0")


def test_parse_shipstation_report_reads_shifted_columns() -> None:
    from datetime import datetime

    r = [datetime(2026, 9, 2), "Ad", "4161914416", "UPS", None, None, "UPS GS", None, "Pkg", None, 1, None, 5, 0, None, None, 5.88, None, 0.5, None, 7.05]
    got = platforms.parse_shipstation_report([("Ship Date", "Recipient", "Order #"), tuple(r), tuple(r)])
    assert got["4161914416"] == (date(2026, 9, 2), D("12.76"))  # iki paket toplanır, sigorta dahil


def test_parse_fedex_splits_customer_and_bulk_and_uses_awb_total() -> None:
    header = ("Fatura Türü", "Fatura Tarihi", "Orijinal Ödenecek Tutar", "Gönderi Tarihi", "Alıcı Şirket Adı", "Havayolu Konşimentosu Toplam Tutar")
    rows = [
        header,
        ("Taşıma", "01-Sep-2026", "9,999.00", "20260821", "", "71.86"),
        ("Gümrük Vergisi/Vergi", "01-Sep-2026", "9,999.00", "20260821", "", "20.00"),
        ("Taşıma", "01-Sep-2026", "9,999.00", "20260821", "REXVEN GMBH", "654.02"),
        ("Taşıma", "01-Sep-2026", "9,999.00", "", "", "1,000.00"),  # gönderi tarihi yoksa fatura tarihi
    ]
    days, bulk = platforms.parse_fedex(rows)
    assert days[date(2026, 8, 21)] == [1, D("91.86")]  # taşıma + gümrük, fatura toplamı değil
    assert days[date(2026, 9, 1)] == [1, D("1000.00")]
    assert bulk == {date(2026, 8, 21): D("654.02")}


def test_manual_balances_sign_to_avans_borc() -> None:
    """Firma panelinden girilen son bakiye: artı avans, eksi borç; sıfır atlanır, kaynak başına en son kayıt."""
    rows = [
        {"id": 1, "carrier": "Nestshipper", "kind": "bakiye", "day": date(2026, 11, 1), "amount": D("900"), "currency": "USD", "note": "Aspol"},
        {"id": 2, "carrier": "Nestshipper", "kind": "bakiye", "day": date(2026, 11, 20), "amount": D("400"), "currency": "USD", "note": "Aspol"},
        {"id": 3, "carrier": "Mysys", "kind": "bakiye", "day": date(2026, 11, 20), "amount": D("-250"), "currency": "USD", "note": ""},
        {"id": 4, "carrier": "ShipHunt", "kind": "bakiye", "day": date(2026, 11, 20), "amount": D("0"), "currency": "USD", "note": ""},
        {"id": 5, "carrier": "Mysys", "kind": "odeme", "day": date(2026, 11, 21), "amount": D("100"), "currency": "USD", "note": ""},
    ]
    got = sorted((b.label, b.kind, b.amount) for b in platforms.manual_balances(rows))
    assert got == [("Mysys", "borc", D("250")), ("Nestshipper", "avans", D("400"))]
