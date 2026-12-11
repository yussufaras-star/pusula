"""Aylık sonuç: ay sınırları ve ay listesi (veritabanısız)."""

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
        "affiliate": 300, "diger_gelir": 0, "gelir": 3950, "gider": 1200,
        "giderler": [{"ad": "Maaş", "usd": 1200}], "kategorisiz": [], "kar": 2750, "ortak": 0, "kar_sonrasi": 2750,
    }
    html = monthly_card.render_html(r)
    assert monthly_card.title(r) == "Aylık sonuç · Aralık 2026 (devam ediyor)"
    assert "Premium" in html and "Maaş" in html and "Affiliate gelirleri" in html and "$300" in html and "%70" in html
