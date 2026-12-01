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
