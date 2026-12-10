from datetime import date

from pusula import seyir, tatiller
from pusula.seyir import Task


def test_us_fed_2026():
    days = tatiller.us_bank(2026)
    assert sorted(days) == [
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 5, 25), date(2026, 6, 19),
        date(2026, 9, 7), date(2026, 10, 12), date(2026, 11, 11), date(2026, 11, 26), date(2026, 12, 25),
    ]  # 4 Temmuz Cumartesi: Fed Cuma açık, gözlenen gün yok
    assert days[date(2026, 11, 26)] == "Şükran Günü"
    assert date(2026, 7, 3) not in days and date(2026, 7, 4) not in days
    assert tatiller.us_bank(2027)[date(2027, 7, 5)] == "Bağımsızlık Günü"  # Pazar → Pazartesi


def test_tr_2026_bayram_and_eve():
    days, eves = tatiller.tr_official(2026)
    assert days[date(2026, 3, 20)] == "Ramazan Bayramı" and date(2026, 3, 22) in days
    assert [d.day for d in days if d.month == 5 and days[d] == "Kurban Bayramı"] == [27, 28, 29, 30]
    assert eves[date(2026, 10, 28)] == "Cumhuriyet Bayramı arifesi"
    assert tatiller.covered(2026) and not tatiller.covered(2031)


def test_monthly_due_on_tr_holiday_moves_back():
    kdv = Task(1, "KDV", "aylik", 29)
    (s,) = seyir.stops(kdv, date(2026, 10, 1), date(2026, 10, 31))
    # 29 Ekim Perşembe tatil → 28 Ekim arife (iş günü, yarım gün)
    assert s.due == date(2026, 10, 29) and s.shown == date(2026, 10, 28)
    assert "Cumhuriyet Bayramı" in s.reason and "öğlene kadar" in s.reason


def test_us_calendar_warns_transfer():
    wire = Task(2, "Mercury transferi", "aylik", 26, calendar="us")
    (s,) = seyir.stops(wire, date(2026, 11, 1), date(2026, 11, 30))
    assert s.shown == date(2026, 11, 25)
    assert s.reason.startswith("ABD banka tatili (Şükran Günü)")
    # aynı gün Türkiye takviminde iş günü
    (tr,) = seyir.stops(Task(3, "x", "aylik", 26), date(2026, 11, 1), date(2026, 11, 30))
    assert tr.shown == tr.due and tr.reason is None


def test_bayram_spanning_weekend_and_daily_skip():
    # Kurban 27–30 Mayıs 2026 (Çar–Cmt): 28'i vadeli iş 26 Mayıs arifeye düşer
    (s,) = seyir.stops(Task(4, "Kira", "aylik", 28), date(2026, 5, 1), date(2026, 5, 31))
    assert s.shown == date(2026, 5, 26) and "Kurban Bayramı" in s.reason and "arifesi" in s.reason
    daily = seyir.stops(Task(5, "Fatura onayı", "gunluk"), date(2026, 5, 25), date(2026, 5, 29))
    assert [d.due.day for d in daily] == [25, 26]


def test_weekend_only_shift_has_no_reason():
    (s,) = seyir.stops(Task(6, "Kira", "aylik", 15), date(2026, 11, 1), date(2026, 11, 30))
    assert s.shown == date(2026, 11, 13) and s.reason is None
