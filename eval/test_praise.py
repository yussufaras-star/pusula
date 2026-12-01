"""Haftanın tebrikleri: her iş günü giren tebrik alır, maddeler önceki haftalara göre belirgin gelişim (saf)."""

from datetime import date, timedelta

from pusula.praise import build, improvements, workdays

WEEK = date(2026, 11, 23)  # pazartesi
SUNDAY = WEEK + timedelta(days=6)


def stats(puan: float, adim: float = 50.0, crm: float = 50.0, **dims: float) -> dict:
    return {"puan_ort": puan, "sonraki_adim_orani": adim, "tarihli_adim_orani": 10.0, "crm": {"oran": crm}, "puanlar": dims}


def test_workdays_monday_to_saturday_without_leave_and_future() -> None:
    assert len(workdays(WEEK, SUNDAY, set())) == 6
    assert len(workdays(WEEK, SUNDAY, {WEEK + timedelta(days=2)})) == 5
    assert workdays(WEEK, WEEK + timedelta(days=1), set()) == [WEEK, WEEK + timedelta(days=1)]


def test_improvements_only_clear_gains_largest_first() -> None:
    previous = [stats(2.3, adim=50, crm=40), stats(2.4, adim=56, crm=46)]
    lines = improvements(stats(2.62, adim=58, crm=72), previous)
    assert lines[0] == "CRM notu girme oranın %43 → %72"  # +29 puan = 2,9 eşik
    assert lines[1] == "SONAR-41 ortalaman 2,35 → 2,62 (şimdiye kadarki en yüksek)"
    assert len(lines) == 2  # sonraki adım +5 puan: belirgin değil


def test_improvements_need_a_previous_week() -> None:
    assert improvements(stats(3.0), []) == []


def test_only_every_workday_gets_praise() -> None:
    reps = [
        {"rep_id": "a", "name": "Ada Yıl", "email": "ada@x"},
        {"rep_id": "b", "name": "Bora Kar", "email": "bora@x"},
        {"rep_id": "c", "name": "Cem Su", "email": "cem@x"},
    ]
    every = {WEEK + timedelta(days=i): 5 for i in range(6)}
    usage = {
        "ada@x": every,
        "bora@x": {d: m for d, m in every.items() if d != WEEK},  # pazartesi girmedi
        "cem@x": {d: 0 for d in list(every)[1:]},  # pazartesi izinli, kalan günler girdi
    }
    leaves = {"c": {WEEK}}
    st = {"a": {WEEK - timedelta(weeks=1): stats(2.0), WEEK: stats(2.5)}}
    out = build(WEEK, SUNDAY, reps, usage, leaves, st)
    rows = {r["rep_id"]: r for r in out["temsilciler"]}
    assert rows["a"]["tebrik"] and rows["a"]["analiz_dk"] == 30 and rows["a"]["maddeler"]
    assert not rows["b"]["tebrik"] and rows["b"]["girdigi_gun"] == 5 and rows["b"]["maddeler"] == []
    assert rows["c"]["tebrik"] and rows["c"]["is_gunu"] == 5 and rows["c"]["maddeler"] == []
    assert out["tebrik_sayisi"] == 2
    assert [r["rep_id"] for r in out["temsilciler"]][-1] == "b"
