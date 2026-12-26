"""Mentor primi: ekip kademesi, havuz, tahmin, Cliq metinleri (saf)."""

from datetime import date, datetime

from pusula.mentor_prim import (
    TEAM_TARGET,
    complete_until,
    final_text,
    mentor_progress,
    next_tier,
    owner_on,
    rate_for,
    team_progress,
    weekly_text,
)
from pusula.metrics import TZ


def test_tiers_follow_manager_rule() -> None:
    # Hedefin %80 altı 0,02 $ · %80–100 0,03 $ · %100+ 0,04 $ · %123+ (İyi senaryo) 0,05 $
    assert [rate_for(r) for r in (0.0, 0.79, 0.8, 0.99, 1.0, 1.22, 1.23, 2.0)] == [0.02, 0.02, 0.03, 0.03, 0.04, 0.04, 0.05, 0.05]
    assert next_tier(0.5) == (0.8, 0.03)
    assert next_tier(0.97) == (1.0, 0.04)
    assert next_tier(1.3) is None


def test_targets_cover_2027() -> None:
    assert sorted(TEAM_TARGET) == [f"2027-{m:02d}" for m in range(1, 13)]
    assert TEAM_TARGET["2027-11"] == 72500


def test_closed_month_example() -> None:
    # Kasım 2027 örneği: ekip 75.000 / 72.500 → 0,04 $; havuz 3.000 $, 23.000 siparişli mentor → 920 $.
    team = team_progress(orders=75000, target=72500, elapsed=30, days=30)
    assert team["oran"] == 0.04 and team["havuz"] == 3000.0 and team["oran_hedef"] == 103.4
    assert team["tahmin_siparis"] == 75000
    top = mentor_progress(orders=23000, team=team, elapsed=30, days=30)
    assert top["prim"] == 920.0 and top["pay"] == 30.7
    # Bir üst kademe %123: ekibe kalan sipariş, ay bittiği için günlük yok.
    assert team["sonraki"] == {"esik": 123, "oran": 0.05, "kalan": 89175 - 75000, "gunluk_gereken": None}
    assert top["sonraki_prim"] == 1150.0


def test_forecast_uses_pace() -> None:
    # 15 günde 34.000: ay sonu 68.000 (%93,8) → 0,03 $; %100 için kalan 38.500, 15 günde günde ~2.567.
    team = team_progress(orders=34000, target=72500, elapsed=15, days=30)
    assert team["oran"] == 0.02 and team["tahmin_siparis"] == 68000
    assert team["tahmin_oran"] == 0.03 and team["tahmin_havuz"] == 2040.0
    assert team["sonraki"] == {"esik": 100, "oran": 0.04, "kalan": 38500, "gunluk_gereken": 2567}
    m = mentor_progress(orders=10500, team=team, elapsed=15, days=30)
    assert m["tahmin_siparis"] == 21000 and m["tahmin_prim"] == 630.0 and m["sonraki_prim"] == 840.0


def test_no_target_month_has_no_prim() -> None:
    team = team_progress(orders=50000, target=None, elapsed=20, days=31)
    assert team["oran"] is None and team["havuz"] is None and team["sonraki"] is None
    m = mentor_progress(orders=1000, team=team, elapsed=20, days=31)
    assert m["prim"] is None and m["tahmin_prim"] is None


def test_complete_until_drops_scan_day() -> None:
    # 23 Aralık 17:41'de taranan veri 22 Aralık sonuna kadar tamdır.
    assert complete_until(datetime(2026, 12, 23, 17, 41, tzinfo=TZ), date(2026, 12, 24)) == date(2026, 12, 22)
    assert complete_until(None, None) is None


def _payload(team: dict, closed: bool) -> dict:
    return {"month": "2027-11-01", "veri_sonu": "2027-11-15", "kapandi": closed, "team": team}


def test_texts() -> None:
    team = team_progress(orders=34000, target=72500, elapsed=15, days=30)
    m = {**mentor_progress(orders=10500, team=team, elapsed=15, days=30), "dusen": [{"satici": "Ayşe", "bu_ay": 40, "gecen_ay": 120}]}
    text = weekly_text(_payload(team, False), m)
    assert "Kasım 2027" in text and "34.000 / 72.500" in text and "630 $" in text
    assert "%100 kademesine" in text and "günde ~2.567" in text and "Ayşe: 120 → 40" in text
    done = team_progress(orders=75000, target=72500, elapsed=30, days=30)
    m = mentor_progress(orders=23000, team=done, elapsed=30, days=30)
    assert "23.000 sipariş × 0,04 $ = **920 $**" in final_text(_payload(done, True), m)


def test_order_goes_to_owner_of_that_day() -> None:
    # Ay ortası devir o günden sonrasını taşır; kayıtsız gün önceki son kayda, kayıtlardan önceki gün ilk kayda.
    snaps = [date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 12)]
    assert owner_on(snaps, date(2026, 12, 10)) == date(2026, 12, 10)
    assert owner_on(snaps, date(2026, 12, 11)) == date(2026, 12, 10)
    assert owner_on(snaps, date(2026, 12, 20)) == date(2026, 12, 12)
    assert owner_on(snaps, date(2026, 11, 3)) == date(2026, 12, 9)
