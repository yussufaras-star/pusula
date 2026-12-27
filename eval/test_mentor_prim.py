"""Mentor primi: şirket kademesi, havuz, tahmin, Cliq metinleri (saf)."""

from datetime import date, datetime

from pusula.mentor_prim import (
    COMPANY_TARGET,
    complete_until,
    final_text,
    mentor_progress,
    next_tier,
    owner_on,
    rate_for,
    steps,
    team_progress,
    weekly_text,
)
from pusula.metrics import TZ


def test_steps_are_order_counts() -> None:
    # Kasım 2027: hedef 143.000; alt eşik %80 (114.400 → 114.500), üst eşik İyi senaryo %123 (175.890 → 176.000).
    tiers = steps(COMPANY_TARGET["2027-11"])
    assert tiers == [(0, 0.02), (114500, 0.03), (143000, 0.04), (176000, 0.05)]
    assert [rate_for(n, tiers) for n in (0, 114499, 114500, 142999, 143000, 175999, 176000)] == [0.02, 0.02, 0.03, 0.03, 0.04, 0.04, 0.05]
    assert next_tier(120000, tiers) == (143000, 0.04)
    assert next_tier(180000, tiers) is None
    # Ocak'ın eşikleri (ekibe duyurulan tablo).
    assert steps(COMPANY_TARGET["2027-01"])[1:] == [(49500, 0.03), (62000, 0.04), (76500, 0.05)]


def test_targets_cover_2027() -> None:
    assert sorted(COMPANY_TARGET) == [f"2027-{m:02d}" for m in range(1, 13)]


def test_closed_month_example() -> None:
    # Kasım 2027: Rexven 145.000 (hedef 143.000) → 0,04 $; mentorlar 75.000 → havuz 3.000 $, 23.000 siparişli mentor 920 $.
    team = team_progress(orders=145000, mentor_orders=75000, target=143000, elapsed=30, days=30)
    assert team["oran"] == 0.04 and team["havuz"] == 3000.0 and team["tahmin_siparis"] == 145000
    top = mentor_progress(orders=23000, team=team, elapsed=30, days=30)
    assert top["prim"] == 920.0 and top["pay"] == 30.7
    # Bir üst kademe 176.000: kalan sipariş, ay bittiği için günlük yok.
    assert team["sonraki"] == {"esik": 176000, "oran": 0.05, "kalan": 31000, "gunluk_gereken": None}
    assert top["sonraki_prim"] == 1150.0


def test_forecast_uses_pace() -> None:
    # 15 günde Rexven 66.000: ay sonu 132.000 → 0,03 $; 143.000 için kalan 77.000, 15 günde günde ~5.133.
    team = team_progress(orders=66000, mentor_orders=34000, target=143000, elapsed=15, days=30)
    assert team["oran"] == 0.02 and team["tahmin_siparis"] == 132000
    assert team["tahmin_oran"] == 0.03 and team["tahmin_havuz"] == 2040.0
    assert team["sonraki"] == {"esik": 143000, "oran": 0.04, "kalan": 77000, "gunluk_gereken": 5133}
    m = mentor_progress(orders=10500, team=team, elapsed=15, days=30)
    assert m["tahmin_siparis"] == 21000 and m["tahmin_prim"] == 630.0 and m["sonraki_prim"] == 840.0


def test_no_target_month_has_no_prim() -> None:
    team = team_progress(orders=90000, mentor_orders=50000, target=None, elapsed=20, days=31)
    assert team["oran"] is None and team["havuz"] is None and team["sonraki"] is None and team["esikler"] == []
    m = mentor_progress(orders=1000, team=team, elapsed=20, days=31)
    assert m["prim"] is None and m["tahmin_prim"] is None


def test_complete_until_drops_scan_day() -> None:
    # 23 Aralık 17:41'de taranan veri 22 Aralık sonuna kadar tamdır.
    assert complete_until(datetime(2026, 12, 23, 17, 41, tzinfo=TZ), date(2026, 12, 24)) == date(2026, 12, 22)
    assert complete_until(None, None) is None


def test_order_goes_to_owner_of_that_day() -> None:
    # Ay ortası devir o günden sonrasını taşır; kayıtsız gün önceki son kayda, kayıtlardan önceki gün ilk kayda.
    snaps = [date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 12)]
    assert owner_on(snaps, date(2026, 12, 10)) == date(2026, 12, 10)
    assert owner_on(snaps, date(2026, 12, 11)) == date(2026, 12, 10)
    assert owner_on(snaps, date(2026, 12, 20)) == date(2026, 12, 12)
    assert owner_on(snaps, date(2026, 11, 3)) == date(2026, 12, 9)


def _payload(team: dict, closed: bool) -> dict:
    return {"month": "2027-11-01", "veri_sonu": "2027-11-15", "kapandi": closed, "team": team}


def test_texts() -> None:
    team = team_progress(orders=66000, mentor_orders=34000, target=143000, elapsed=15, days=30)
    m = {**mentor_progress(orders=10500, team=team, elapsed=15, days=30), "dusen": [{"satici": "Ayşe", "bu_ay": 40, "gecen_ay": 120}]}
    text = weekly_text(_payload(team, False), m)
    assert "Kasım 2027" in text and "114.500 → 0,03 $ · 143.000 → 0,04 $ · 176.000 → 0,05 $ (altı 0,02 $)" in text
    assert "Rexven şu an 66.000 sipariş" in text and "630 $" in text
    assert "Rexven 143.000 siparişe çıkarsa (0,04 $): 840 $" in text and "günde ~5.133" in text and "Ayşe: 120 → 40" in text
    done = team_progress(orders=145000, mentor_orders=75000, target=143000, elapsed=30, days=30)
    m = mentor_progress(orders=23000, team=done, elapsed=30, days=30)
    assert "23.000 sipariş × 0,04 $ = **920 $**" in final_text(_payload(done, True), m)
