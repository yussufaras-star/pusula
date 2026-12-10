from datetime import date

import pytest

from pusula import panel_perms, seyir
from pusula.seyir import Stop, Task


def test_monthly_clamps_and_shifts_weekend_to_friday():
    rent = Task(1, "Kira", "aylik", 15)
    # Kasım 2026'da 15'i Pazar → Cuma 13'te görünür, anahtar 15.
    (s,) = seyir.stops(rent, date(2026, 11, 1), date(2026, 11, 30))
    assert s.due == date(2026, 11, 15) and s.shown == date(2026, 11, 13) and s.until == s.due
    salary = Task(2, "Maaş", "aylik", 30)
    (feb,) = seyir.stops(salary, date(2027, 2, 1), date(2027, 2, 28))
    assert feb.due == date(2027, 2, 28)  # 30 Şubat yok → ayın son günü (Pazar)
    assert feb.shown == date(2027, 2, 26)


def test_monthly_range_keeps_window():
    pay = Task(3, "Tedarikçi ödemeleri", "aylik", 10, 15)
    (s,) = seyir.stops(pay, date(2026, 12, 1), date(2026, 12, 31))
    assert (s.due, s.shown, s.until) == (date(2026, 12, 10), date(2026, 12, 10), date(2026, 12, 15))
    assert seyir.status(s, False, date(2026, 12, 12)) == "bugun"
    assert seyir.status(s, False, date(2026, 12, 16)) == "gecikti"
    assert seyir.status(s, False, date(2026, 12, 9)) == "yaklasiyor"
    assert seyir.status(s, True, date(2026, 12, 16)) == "done"


def test_daily_skips_weekend_and_weekly_hits_weekday():
    daily = seyir.stops(Task(4, "Fatura onayı", "gunluk"), date(2026, 12, 5), date(2026, 12, 9))
    assert [s.due.day for s in daily] == [7, 8, 9]  # 5–6 hafta sonu
    weekly = seyir.stops(Task(5, "Finans exceli", "haftalik", 3), date(2026, 12, 1), date(2026, 12, 31))
    assert [s.due.day for s in weekly] == [2, 9, 16, 23, 30]  # Çarşambalar


def test_validate():
    assert seyir.validate("gunluk", 5, 9) == (None, None)
    assert seyir.validate("aylik", 10, 15) == (10, 15)
    for args in (("aylik", None, None), ("aylik", 0, None), ("aylik", 15, 10), ("haftalik", 8, None), ("yillik", 1, None)):
        with pytest.raises(ValueError):
            seyir.validate(*args)


def test_view_today_list(monkeypatch):
    rows = [
        {"id": 1, "title": "Multinet", "note": None, "cadence": "aylik", "day_from": 1, "day_to": None, "owner": None, "active": True},
        {"id": 2, "title": "Tedarikçi", "note": None, "cadence": "aylik", "day_from": 10, "day_to": 15, "owner": None, "active": True},
        {"id": 3, "title": "KDV", "note": None, "cadence": "aylik", "day_from": 28, "day_to": None, "owner": None, "active": True},
        {"id": 4, "title": "Fatura onayı", "note": None, "cadence": "gunluk", "day_from": None, "day_to": None, "owner": None, "active": True},
    ]
    monkeypatch.setattr(seyir, "load_tasks", lambda: rows)
    monkeypatch.setattr(seyir, "load_done", lambda ids, lo, hi: {(2, date(2026, 12, 10)): {
        "done_by": "b@rexven.com", "done_name": "Burcu", "note": None, "done_at": None}})
    out = seyir.view(date(2026, 12, 1), date(2026, 12, 11))
    todays = [(t["task_id"], t["status"]) for t in out["todays"]]
    # 1 gecikti, tedarikçi aralığı sürüyor ve yapıldı, günlük iş bugün; KDV (28) henüz yok.
    assert todays == [(1, "gecikti"), (4, "bugun"), (2, "done")]
    assert [s["task_id"] for s in out["stops"]] == [1, 2, 3]  # günlük iş aylık listede yok


def test_seyir_tab_guards_api():
    assert "finans/seyir" in panel_perms.FINANCE
    assert panel_perms.finance_tab_for("/api/finance/seyir/tasks/3/done") == "finans/seyir"


def test_stop_is_hashable_value():
    assert Stop(1, date(2026, 1, 1), date(2026, 1, 1), date(2026, 1, 1)) == Stop(1, date(2026, 1, 1), date(2026, 1, 1), date(2026, 1, 1))
