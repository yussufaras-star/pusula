"""Gelir tablosu: ay sınırları, çok adımlı satırlar, şirket bölüşümü ve Cliq kartı (veritabanısız)."""

from datetime import date
from decimal import Decimal

from pusula.finance import monthly


def test_month_bounds_ongoing_and_closed() -> None:
    assert monthly.month_bounds(date(2026, 12, 1), date(2026, 12, 2)) == (date(2026, 12, 1), date(2026, 12, 2), True)
    assert monthly.month_bounds(date(2026, 11, 15), date(2026, 12, 2)) == (date(2026, 11, 1), date(2026, 11, 30), False)
    assert monthly.month_bounds(date(2026, 2, 1), date(2026, 12, 2))[1] == date(2026, 2, 28)


def test_months_list_goes_back_from_current() -> None:
    assert monthly.months_list(date(2026, 1, 20), 3) == ["2026-01", "2025-12", "2025-11"]


def test_package_groups_cover_subscriptions() -> None:
    assert monthly.PACKAGE_GROUP["Re-Co-Premium"] == "Re-Co (yenileme)"
    assert monthly.PACKAGE_GROUP["Rexven-Premium-Kamp"] == "Premium"


def test_staff_advance_is_not_expense() -> None:
    assert "personel_avans" in monthly.NOT_EXPENSE


def _statement() -> tuple[dict, list]:
    """İki şirketli küçük örnek: TR hizmet + KDV, LLC platform + kargo + gider."""
    from collections import defaultdict
    from decimal import Decimal as D

    p: dict = defaultdict(lambda: defaultdict(D))
    p["hizmet"]["tr"] = D("2500")
    p["urun_satis"]["llc"] = D("1500")
    p["uretici_maliyet"]["llc"] = D("500")
    p["kargo_gelir"]["llc"] = D("900")
    p["kargo_maliyet"]["llc"] = D("700")
    p["indirim"]["tr"] = D("950")
    p["faaliyet"]["llc"] = D("1200")
    p["vergi"]["llc"] = D("0")
    deductions = {"KDV1 (aylık KDV)": {"tr": D("950")}}
    groups = [{"ad": "Personel", "sirket": {"llc": D("1200")},
               "satirlar": [{"ad": "Maaş", "id": "maas", "sirket": {"llc": D("1200")}, "not": "tahmini"}]}]
    services = [{"ad": "Premium", "adet": 4, "tl": D("80000"), "usd": D("2500"), "tl_txt": "80.000 TL"}]
    lines = monthly.statement(p, ["llc", "tr"], services, deductions, groups, {"vergi": "kâr yok"})
    return p, lines


def test_statement_multi_step_by_company() -> None:
    p, lines = _statement()
    by = {line["ad"]: line for line in lines}
    # hasılat → net hasılat → brüt kâr → faaliyet kârı → net kâr; konsolide = şirketlerin toplamı
    # ürün de kargo gibi brüt: satıcıdan alınan hasılatta, üretici cüzdanına yazılan satışların maliyetinde
    assert by["Brüt hasılat"]["sirket"] == {"llc": 2400.0, "tr": 2500.0} and by["Brüt hasılat"]["toplam"] == 4900.0
    assert by["Net hasılat"]["toplam"] == 3950.0
    assert by["Kargo etiket maliyeti"]["sirket"]["llc"] == -700.0 and by["Üretici maliyeti"]["sirket"]["llc"] == -500.0
    assert by["Brüt kâr"]["toplam"] == 2750.0 and by["Brüt kâr"]["not"] == "marj %69,6"
    assert by["Faaliyet kârı"]["sirket"] == {"llc": 0.0, "tr": 1550.0}
    assert by["Net kâr"]["tur"] == "son" and by["Net kâr"]["toplam"] == 1550.0
    assert by["Premium"]["seviye"] == 1 and by["Premium"]["sirket"] == {"llc": 0.0, "tr": 2500.0}
    # tutarı olmayan satır yazılmaz; bölüm başlıkları tutarsız
    assert "Rexven mağazaları satışları" not in by and by["Hasılat"]["tur"] == "baslik"
    names = [line["ad"] for line in lines]
    assert names.index("Brüt kâr") < names.index("Personel") < names.index("Faaliyet kârı") < names.index("Net kâr") < names.index("FAVÖK")


def test_intercompany_service_by_company_eliminated_in_consolidated() -> None:
    """Şirket sütununda kardeş şirket faturası gelir / gider; konsolidede elenir, kâr değişmez."""
    from decimal import Decimal as D

    p, _ = _statement()
    p["ic_gelir"]["tr"] = D("600")
    p["ic_gider"]["llc"] = D("600")
    lines = monthly.statement(p, ["llc", "tr"], [], {"KDV1 (aylık KDV)": {"tr": D("950")}}, [], {"vergi": "kâr yok"})
    by = {line["ad"]: line for line in lines}
    assert by["Şirketler arası hizmet geliri"]["sirket"]["tr"] == 600.0 and by["Şirketler arası hizmet geliri"]["toplam"] == 0.0
    assert by["Şirketler arası hizmet alımı"]["sirket"]["llc"] == -600.0 and by["Şirketler arası hizmet alımı"]["toplam"] == 0.0
    assert by["Brüt hasılat"]["sirket"]["tr"] == 3100.0 and by["Brüt hasılat"]["toplam"] == 4900.0
    assert by["Brüt kâr"]["toplam"] == 2750.0 and by["Brüt kâr"]["not"] == "marj %69,6"
    assert by["Faaliyet kârı"]["sirket"] == {"llc": -600.0, "tr": 2150.0}
    assert by["Net kâr"]["toplam"] == 1550.0


def test_service_flows_only_llc_to_sisters() -> None:
    from pusula.db.models import FinTransaction
    from pusula.finance import analytics

    def tx(company: str, amount: str, cp: str) -> FinTransaction:
        return FinTransaction(account_id=1, company_id=company, booked_at=date(2026, 5, 1), amount=Decimal(amount),
                              currency="USD", external_id=company + amount, source="api", counterparty_company_id=cp)

    assert analytics.is_intercompany_service(tx("gmbh", "30000", "llc"))
    assert analytics.is_intercompany_service(tx("llc", "-30000", "tr"))
    assert not analytics.is_intercompany_service(tx("llc", "4000", "tr"))
    assert not analytics.is_intercompany_service(tx("tr", "-4000", "llc"))


def test_outline_sections_collapse() -> None:
    _, lines = _statement()
    rows = monthly.outline(lines)
    by = {r["ad"]: r for r in rows}
    head = {r["ad"]: i for i, r in enumerate(rows) if r["tur"] == "baslik"}
    # Bölüm ilk ara toplama kadar; sonrası (KDV, vergi) hep görünür
    assert by["Hizmet satışları"]["bolum"] == head["Hasılat"] and by["KDV1 (aylık KDV)"]["bolum"] is None
    assert by["Maaş"]["ust"] == rows.index(by["Personel"]) and by["Personel"]["alt"] is True
    # Hasılat toplamı Brüt hasılatla aynı: başlıkta yazılmaz; giderlerin toplamı yazılır
    assert rows[head["Hasılat"]]["ozet"] is None
    assert rows[head["Satışların maliyeti"]]["ozet"]["toplam"] == -1200.0
    assert rows[head["Faaliyet giderleri"]]["ozet"]["toplam"] == -1200.0


def test_split_by_weights_and_merge_groups() -> None:
    from decimal import Decimal as D

    assert monthly._split(D("100"), {"llc": D("3"), "gmbh": D("1")}) == {"llc": D("75"), "gmbh": D("25")}
    assert monthly._split(D("100"), {}) == {"llc": D("100")}
    merged = monthly._merge_groups({
        "llc": [{"ad": "Personel", "usd": D("10"), "satirlar": [{"ad": "Maaş", "id": "maas", "usd": D("10"), "tahmini": D("0")}]}],
        "tr": [{"ad": "Personel", "usd": D("5"), "satirlar": [{"ad": "Maaş", "id": "maas", "usd": D("5"), "tahmini": D("5")}]},
               {"ad": "Genel yönetim", "usd": D("2"), "satirlar": [{"ad": "Seyahat", "id": "seyahat", "usd": D("2"), "tahmini": D("0")}]}],
    })
    assert [g["ad"] for g in merged] == ["Personel", "Genel yönetim"]
    row = merged[0]["satirlar"][0]
    assert dict(row["sirket"]) == {"llc": D("10"), "tr": D("5")} and row["not"] == "$5 tahmini"


def test_monthly_card_renders_rows_and_title() -> None:
    from pusula import monthly_card

    _, lines = _statement()
    r = {
        "month": "2026-12", "from": date(2026, 12, 1), "until": date(2026, 12, 3), "devam": True,
        "sirketler": [{"id": "llc", "ad": "LLC", "ulke": "US"}, {"id": "tr", "ad": "TR", "ulke": "TR"}], "tablo": lines,
        "net_hasilat": 3450, "brut_kar": 2750, "favok": 1550, "kar": 1550, "tahakkuk": 400, "kategorisiz": [],
    }
    r["tablo"] = monthly.outline(r["tablo"])
    html = monthly_card.render_html(r)
    assert monthly_card.title(r) == "Gelir tablosu · Aralık 2026 (devam ediyor)"
    assert "Konsolide" in html and "Brüt kâr" in html and "Satışların maliyeti" in html and "$2,5 bin" in html
    # kapalı özet: bölüm satırları ve alt kırılımlar yalnız panelde, mesajda panel bağlantısı
    assert "Premium" not in html and "Maaş" not in html and "Kargo etiket maliyeti" not in html
    assert monthly_card.comment(r).endswith("https://pusula.rexven.com/#/finans/gelir?ay=2026-12")
    assert "%80" in html and "%45" in html and "tahmini" in html


def test_tax_categories_placed() -> None:
    from pusula.finance import tax

    # KDV hasılattan, kurumlar tahmini vergide, SGK ve stopaj personelde
    assert monthly.VAT_CATEGORIES == {"kdv1", "kdv2"} and tax.TAX_CATEGORY == "kurumlar"
    assert {"maas", "sgk", "stopaj"} <= set(monthly.PERSONNEL_KEYS)


def test_expense_groups_accrual_rows() -> None:
    from decimal import Decimal as D

    paid = {"maas": D("100"), "kira": D("50"), "banka": D("5"), "demirbas": D("9"), "seyahat": D("20"), monthly.UNCATEGORIZED: D("7")}
    groups = monthly.expense_groups(paid, {monthly.PERSONNEL: D("30"), "kira": D("10")}, {"maas": "Maaş", "kira": "Kira", "seyahat": "Seyahat"})
    by = {g["ad"]: g for g in groups}
    assert by["Personel"]["usd"] == D("130") and any(r["tahmini"] == D("30") for r in by["Personel"]["satirlar"])
    assert by["Ofis ve işletme"]["usd"] == D("60")
    # banka finansmanda, demirbaş amortismanda: faaliyet giderine girmez
    assert by["Genel yönetim"]["usd"] == D("27")
    assert sum(g["usd"] for g in groups) == D("217")


def test_tax_rate_zero_without_profit() -> None:
    from decimal import Decimal as D

    from pusula.db.models import FinTaxSettings

    s = FinTaxSettings(company_id="llc", structure="ccorp")
    assert monthly.tax_rate(s, D("-5")) == 0
    assert monthly.tax_rate(s, D("1200000")) == D("0.21")


def test_months_between_spans_year_boundary() -> None:
    assert monthly.months_between(date(2025, 11, 1), date(2026, 2, 1)) == [
        date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1)
    ]
    assert monthly.months_between(date(2026, 3, 15), date(2026, 3, 1)) == [date(2026, 3, 1)]


def test_period_months_counts_ongoing_month_by_elapsed_days() -> None:
    from decimal import Decimal

    months = monthly.months_between(date(2026, 10, 1), date(2026, 12, 1))
    assert monthly.period_months(months, date(2026, 12, 31)) == Decimal(3)
    # 22 Aralık: 2 tam ay + 22/31
    assert monthly.period_months(months, date(2026, 12, 22)) == Decimal(2) + Decimal(22) / Decimal(31)


def test_company_tax_annualizes_llc_profit_over_period(monkeypatch) -> None:
    from decimal import Decimal

    seen: list[Decimal] = []
    monkeypatch.setattr(monthly.store, "load_tax_settings", lambda conn, c: None)
    monkeypatch.setattr(monthly, "tax_rate", lambda settings, yearly: seen.append(yearly) or Decimal("0.2"))
    tax, rate = monthly.company_tax(None, "llc", Decimal("300"), Decimal(3))
    assert seen == [Decimal("1200")] and tax == Decimal("60") and rate == Decimal("0.2")
    # TR/GmbH yasal oran, dönem uzunluğundan bağımsız
    assert monthly.company_tax(None, "tr", Decimal("100"), Decimal(12))[1] == Decimal("0.25")


def test_kargo_cost_uses_bank_before_label_dump() -> None:
    """Etiket dökümü başlamadan önceki günlerde kargo maliyeti bankadaki kargo ödemesi, ödeyen şirkette."""
    from decimal import Decimal

    from pusula.finance.fx import FxTable

    class Rows:
        def __init__(self, rows: list[tuple]) -> None:
            self.rows = rows

        def fetchone(self) -> tuple:
            return self.rows[0]

        def fetchall(self) -> list[tuple]:
            return self.rows

    class Conn:
        def execute(self, sql: str, params: tuple = ()) -> Rows:
            if "min((ordered_at" in sql:
                return Rows([(date(2026, 7, 1), date(2026, 11, 30))])
            if "FROM fin_transactions" in sql:
                assert params[2] == date(2026, 7, 1)
                return Rows([("llc", date(2026, 6, 5), "USD", Decimal("1000")), ("gmbh", date(2026, 6, 9), "USD", Decimal("50"))])
            if "FROM fin_shipping_labels" in sql:
                return Rows([("nestshipper", date(2026, 7, 2), Decimal("700"))])
            return Rows([])

    cost, dump_end, ratio, bank = monthly.kargo_cost(Conn(), FxTable([]), date(2026, 6, 1), date(2026, 7, 31))
    assert bank == Decimal("1050")
    assert cost == {"llc": Decimal("1700"), "gmbh": Decimal("50")}
    assert dump_end == date(2026, 11, 30) and ratio is None
