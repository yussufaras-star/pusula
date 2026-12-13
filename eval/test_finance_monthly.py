"""Gelir tablosu: ay sınırları ve ay listesi (veritabanısız)."""

from datetime import date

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


def test_monthly_card_renders_rows_and_title() -> None:
    from pusula import monthly_card

    r = {
        "month": "2026-12", "from": date(2026, 12, 1), "until": date(2026, 12, 3), "devam": True,
        "hizmet": {"satirlar": [{"ad": "Premium", "adet": 4, "tl": 80000, "usd": 2000}], "yurtdisi": 500, "toplam": 2500, "tr_tahsilat": 0},
        "platform": {"urun": 1000, "magaza": -50, "kargo": 200, "toplam": 1150, "kargo_gelir": 900, "kargo_maliyet": 700,
                     "kargo_tahmin": 100, "dokum_son": date(2026, 12, 2), "taranan": None},
        "affiliate": 300, "diger_gelir": 0, "gelir": 3950,
        "indirimler": [{"ad": "KDV (devlete aktarılan)", "usd": 950}], "net_hasilat": 3000,
        "gruplar": [{"ad": "Personel", "usd": 1200, "satirlar": [{"ad": "Maaş", "id": "maas", "usd": 1200, "tahmini": 400}]}],
        "faaliyet_gider": 1200, "tahakkuk": 400, "favok": 1800, "amortisman": 0, "faaliyet_kari": 1800, "finansman": 0,
        "vergi_oncesi": 1800, "vergi_orani": 0.21, "vergi_yapisi": "C-Corp", "vergi": 378, "odenen_vergi": 0,
        "gider": 2528, "kategorisiz": [], "kar": 1422,
    }
    html = monthly_card.render_html(r)
    assert monthly_card.title(r) == "Gelir tablosu · Aralık 2026 (devam ediyor)"
    assert "Premium" in html and "Maaş" in html and "Affiliate gelirleri" in html and "$300" in html
    assert "FAVÖK" in html and "Net kâr (tahmini)" in html and "%60" in html and "%47" in html


def test_tax_payments_split_by_kind() -> None:
    k = monthly.tax_kind
    assert k("0015/KDV GERÇEK Tahsilatı Dönem :10/2026", None) == "kdv"
    assert k("4017/KDV TEVKİFAT Tahsilatı", None) == "kdv"
    assert k("0033/KUR.GEÇ.V Tahsilatı Dönem :07/2026/09/2026", None) == "gelir"
    assert k("0003/G.STOPAJ Tahsilatı Dönem :10/2026", None) == "personel"
    assert k(None, "LOK Baden-Wuerttemberg") == "diger"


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
